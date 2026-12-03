# 数据库自动初始化与更新

本项目以全新项目的方式维护数据库，当前只有一份完整初始化基线：`migrations/versions/initial.py`，revision 为 **initial**，没有历史部署兼容链。它一次创建当前全部业务表、字段、索引、外键、唯一约束、检查约束和默认值，不插入默认用户、应用、密码或设备凭据。

## 启动行为

默认 `AUTO_MIGRATE=true`。FastAPI 启动时验证服务端签名密钥，然后初始化或更新 PostgreSQL schema，事务提交并确认达到仓库目标版本后才提供 HTTP 服务。直接启动 Uvicorn、Docker 和 Compose 都走相同流程，无需额外 shell 入口。

| 数据库状态 | 自动处理 |
| --- | --- |
| 空 schema | 执行 `initial`，创建全部表及版本记录 |
| 已达到仓库目标 | 直接跳过，不重建表，不刷新凭据期限或覆盖业务策略 |
| 仓库增加了后续更新脚本 | 按依赖顺序应用尚未执行的更新，自动达到唯一 head |
| 无法识别的版本或多个版本分支 | 拒绝启动，不猜测版本、不自动降级 |
| 无版本记录但已有冲突表 | 回滚并停止，不删除原表，不强行标记为当前版本 |

`initial.py` 是固定的结构快照，不导入运行时 ORM 模型来动态建表。幂等性由 `alembic_version` 记录和事务保证，SQL 不会在每次启动时重复执行。普通数据和认证策略不会在重复初始化时被重写。

自动初始化的范围是配置数据库中的表结构。PostgreSQL 数据库、登录账户和服务端签名密钥需先准备好；程序不创建数据库账号、不清空数据库，也不自动生成服务身份。

## 并发与失败

所有 worker、容器和 `anyauth migrate` 共用 PostgreSQL 事务级 advisory lock。获得锁后重新读取版本，已经完成初始化的等待者直接跳过。进程内锁同时保护 Alembic 的全局执行上下文。

建表、后续结构更新和版本记录在同一个 PostgreSQL 事务中提交。任一步失败会完整回滚，服务不会进入就绪状态；修复原因后重新启动即可重试。连接断开时事务锁自动释放。后续更新脚本也必须保持事务兼容，不使用会破坏原子性的 DDL。

默认锁等待和每条迁移 SQL 的超时为 300 秒，可通过 `MIGRATION_TIMEOUT_SECONDS` 调整到 1～3600 秒。这不是整批更新的总执行时限，平台启动等待时间应覆盖实际初始化耗时。

## 手动入口和独立权限

启动自动初始化是默认方式。需要提前初始化或使用独立 DDL 账户时，可执行：

```bash
uv run --env-file .env anyauth migrate
uv run --env-file .env anyauth check
```

当前返回的 schema 为 `initial`；后续增加更新时返回仓库的实际目标版本。手动命令与启动共用同一实现，重复执行会跳过。

显式设置 `AUTO_MIGRATE=false` 时，服务只检查版本；空 schema 或尚未更新的数据库会拒绝启动。此模式可用于迁移账户与运行账户分离：先用具备 DDL 权限的账户执行 `anyauth migrate`，再以受限账户启动。已经达到目标的数据库无需运行账户具有建表权限。

## 后续开发

当前只有 `initial`。正式开始使用此基线后，新的结构变更应提交为以当前 head 为父版本的更新脚本；不要反复改写 `initial`，否则已经初始化的数据库不会自动识别被改写的内容。

修改 ORM 模型后，可以用开发数据库生成待审查的更新文件：

```bash
uv run --env-file .env python -c 'from alembic import command; from anyauth.server.schema import migration_config; command.revision(migration_config(), message="describe schema change", autogenerate=True)'
```

检查生成的字段、约束、默认值和数据处理逻辑，随代码提交。服务下次启动会自动执行更新，无需用户手工运行升级命令。`create_all(checkfirst=True)` 只能补表，不能承担已有字段和约束的升级，因此不以它替代更新脚本。

回归测试使用隔离 PostgreSQL schema，覆盖初始化结果与 ORM 一致、重复启动保留数据和策略、后续仓库更新、失败回滚、锁超时和四进程并发启动。
