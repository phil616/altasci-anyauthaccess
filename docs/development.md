# 开发与质量检查

Python 3.12+、uv、Node.js 24.14+、Docker Compose。Android 使用仓库固定的 Gradle/JDK/SDK，见 [Android 文档](../clients/android/README.md)。

```bash
./scripts/bootstrap.sh
uv run --env-file .env python scripts/dev.py
# 第二个终端：独立前端，默认直连 http://127.0.0.1:8000
npm --prefix web/console run dev
```

bootstrap 安装前后端锁定依赖、准备开发启动器输入、启动本地 PostgreSQL、初始化服务密钥和 schema，不创建账户。`.env` 仅由明确的 `uv run --env-file .env` 命令注入，应用自身不读取文件。scripts 保留 bootstrap、prepare-development、dev 和 check-release 四个入口，生产部署由各自的运行环境注入配置。前端开发地址为 `http://127.0.0.1:5173`，后端为 `http://127.0.0.1:8000`；`WEB_ORIGINS` 必须包含实际前端 origin。两端开发时统一使用 127.0.0.1 或 localhost，避免混用主机名导致 Cookie 的站点不一致。前端 `.env` 使用 `VITE_API_BASE_URL`，由 Vite 读取；后端仍只读取进程环境。

```bash
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run --env-file .env pytest -q
uv run python scripts/check-release.py
npm --prefix web/console ci --ignore-scripts
npm --prefix web/console run build
npm --prefix examples/node-web-client ci --ignore-scripts
npm --prefix examples/node-web-client test
npm --prefix examples/node-web-client run build:ui
```

测试读取 `TEST_DATABASE_URL`，未设置时使用本机开发 Settings 的连接。账户需能创建隔离 schema 和临时测试角色；测试在唯一命名的 schema 中运行并清理，禁止提供生产数据库。不要将 fixture 账户或测试证书用作生产配置。

- unit：密码学、等级模型、导入格式与健康探针。
- integration：生产协议攻击、用户隔离、Web、权限策略、启动迁移及 Node 接入。
- Android 联调需显式设置 `ANYAUTH_ANDROID_SERIAL=emulator-...`；会清理所选临时模拟器的 debug 登记，不对物理手机执行。
- Docker 全链路需显式设置 `ANYAUTH_VERIFY_DEPLOYMENT=1`；见对应测试的环境说明。
- 浏览器测试需要 `uv run playwright install chromium`、openssl 和已安装的前端依赖。测试自行构建独立前端，并用两个 HTTPS 测试域名验证真实 CORS、Secure Cookie、CSRF、改密与设备绑定；测试证书仅用于隔离环境。

修改路由或模型后执行 `uv run python scripts/check-release.py --write-openapi`，提交更新后的契约。当前数据库只有完整的 `initial` 基线；后续 schema 变更提交新的更新脚本，启动自动应用，不在已使用的基线上直接改表定义。不要为提高测试数量保留旧演示或仅复述实现的测试。

GitHub Checks 在普通分支、PR 和手动触发时执行格式、测试、Web 构建、依赖审计、wheel/Docker 和 Android 调试构建。版本标签使用独立 Android Release 工作流，只构建和发布调试 APK。CNB 负责指定分支的镜像发布与部署，配置要求见 [发布说明](release.md)。
