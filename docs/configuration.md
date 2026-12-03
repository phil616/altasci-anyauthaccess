# 配置

AnyAuth 后端只读取进程环境变量。API、CLI、自动迁移使用同一个 Settings 模型和同一套变量；后端不自动读取 `.env`、指定环境文件或秘密目录，也不支持数据库连接文件。构造参数仅供测试和程序化集成使用。独立前端遵循 Vite 的 `.env` 规则，与后端配置分开。

## 最小配置

| 环境变量 | 含义 |
| --- | --- |
| `DATABASE_URL` | 完整 PostgreSQL URL，使用 `postgresql+psycopg://用户:密码@主机:5432/数据库` |
| `PUBLIC_URL` | 后端公开 HTTPS origin：`https://anyauth-api.example.com`，不包含路径 |
| `ALLOWED_HOSTS` | 后端接受的 Host，例如 `["anyauth-api.example.com"]`，不填写前端域名 |
| `WEB_ORIGINS` | 允许访问浏览器管理 API 的前端 origin 列表，例如 `["https://anyauth.example.com"]`；默认空列表，不接受浏览器写操作 |
| `APP_ENV` | 默认 `production`；本机开发设为 `development` |
| `SERVER_ISSUER` | 默认 `anyauth`，部署后保持稳定 |
| `SERVER_PRIVATE_KEY` | 私钥路径，默认 `var/keys/server-private.pem` |
| `SERVER_PUBLIC_KEY` | 公钥路径，默认 `var/keys/server-public.pem` |

数据库密码在生产模式下至少 24 个字符；URL 中的密码包含保留字符时先进行 URL 编码。容器里的数据库主机名不能误填为宿主机的 `localhost`。密钥文件是持久化服务身份，路径由环境变量指定，不是另一套配置源；升级时保留原密钥。

## 注入方式

直接运行时先 `export` 所需变量，再执行 `anyauth` 或 Uvicorn。Docker 使用 `-e DATABASE_URL` 继承调用进程的变量；Compose 使用 `environment`。同一容器内执行 CLI 会复用其环境，无需再传第二套连接配置。

`.env.example` 仅作为可选的启动器输入模板。开发者可以明确使用 `uv run --env-file .env ...`；Compose 也可把文件转换为容器环境。AnyAuth 不自行加载这些文件，不存在环境文件与连接文件之间的优先级规则。生产可由 CI/CD 或容器平台直接注入，完全不需要 `.env`。

停用的 CNB 部署模板 `.cnb.yml.disable` 通过 Docker 的 `--env-file /opt/altasci-aaa/backend.env` 注入数据库环境变量，文件由服务器管理员维护；后端仍不自行读取此文件。域名和 `WEB_ORIGINS` 在流水线中显式传入，见 [发布说明](release.md)。

## 独立前端

复制 `web/console/.env.example` 为 `web/console/.env`，设置：

```dotenv
VITE_API_BASE_URL=https://anyauth-api.example.com
```

该值是后端 origin，不包含 `/web/api`；前端统一追加 API 路径。它属于公开配置，不允许放入 Token、密码或私钥。Vite 在构建时将变量写入浏览器资源，修改后需要重新构建前端。未设置时，生产构建默认使用上述 API 地址，开发模式默认使用 `http://127.0.0.1:8000`；进程环境变量优先于 `.env`。

前端发布到 `https://anyauth.example.com`，后端 `PUBLIC_URL`、Android 绑定文档中的 `server_url`、SDK URL 和 `ANYAUTH_URL` 都填写 `https://anyauth-api.example.com`。本机开发在后端设置 `WEB_ORIGINS='["http://127.0.0.1:5173"]'`，前端 `.env` 中设置 `VITE_API_BASE_URL=http://127.0.0.1:8000`。

生产来源必须是明确的 HTTPS origin，禁止通配符、路径、凭据、查询参数或片段。前后端使用同一站点下的 HTTPS 子域名；`SameSite=Strict` 的 Cookie 只属于 API 主机，浏览器通过 `credentials: include` 携带它，不共享给前端域名。跨站点的两个无关域名不属于此部署方式。

## 可选调优

一般部署保留默认值，仅在实际需要时设置：

| 环境变量 | 默认值与用途 |
| --- | --- |
| `AUTO_MIGRATE` | `true`，启动前补齐数据库迁移 |
| `MIGRATION_TIMEOUT_SECONDS` | `300`，迁移锁及每条 SQL 的等待上限 |
| `FORWARDED_ALLOW_IPS` | 由 Uvicorn 解释，只填写可信代理来源 IP |
| `SERVER_PRIVATE_KEY_PASSWORD` | 可选，加密 PEM 的密码，不回显到配置对象 |
| `VERIFICATION_KEYS_DIR` | 可选，轮换期间保留的公钥目录 |
| `ANDROID_REQUIRE_KEY_ATTESTATION` | `false`，默认不依赖 Google；可显式开启离线证明校验 |
| `LOG_LEVEL` | `INFO` |

请求期限、限流、数据库连接池和 Web 会话的全部变量及默认值，以 [Settings 源码](../src/anyauth/server/config.py) 为准。不要为了部署一次就复制所有默认配置。

## 首次配置

先准备 PostgreSQL 数据库、登录账户和持久化服务端签名密钥，再注入上述环境变量启动后端。数据库表结构由启动流程自动幂等初始化到 `initial`，不需要导入旧数据或依赖历史迁移。API、CLI 和自动更新始终使用同一个 `DATABASE_URL`。直接运行时显式使用启动器的 `--env-file`，后端不会自行查找配置文件。

配置组织参考 [Gitea 环境变量说明](https://docs.gitea.com/administration/environment-variables/) 和 [Paperless-ngx 配置参考](https://docs.paperless-ngx.com/configuration/)，本项目采用上面明确说明的环境变量规则。
