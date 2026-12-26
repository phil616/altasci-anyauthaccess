# AnyAuth

![AltasCI Production Sync](https://img.shields.io/badge/AltasCI-Production%20Sync-007ec6?style=flat&labelColor=555555) 

AltasCI Production Sync表示这是一个生产开源项目，生产代码和开源代码保存同步，供第三方审计，但受限于CS证书的安全性，项目的部分产物（二进制，Docker镜像和编译产物等）无法提供签名和一致性保障。

AnyAuth 是独立的多用户操作认证服务。业务后端通过 HTTPS 创建请求，用户在自己的 Android 上核对操作并确认，业务后端消费签名授权后执行原操作。支持确认、系统锁屏密码和强生物识别三个等级。

默认不依赖 Google 服务，不查询外部证书吊销状态，不申请远程硬件证明。Android 使用本机 Keystore 和系统认证，服务端验证设备签名与等级绑定；可显式开启离线硬件证明校验。项目提供独立部署的 React/MUI Web 控制台、Python SDK、Node.js 接入示例和 [Go 上游保护器](examples/upstream-protector/README.md)，不提供 OIDC/SAML 即插即用登录。

当前版本 **1.0.0**，数据库初始化基线 **initial**。GitHub Release 仅发布 Android 调试 APK，支持推送 `v*` 标签或 Actions 手动打标签发版；详见 [发布说明](docs/release.md)。

当前项目的生产版本CS证书来源于AltasCI PKI的Generic Signing CA，证书链详见 [AltasCI 文档](https://doc.altasci.com)，非域内设备可能无法安装外部根证书。

## 快速开始

需要 Python 3.12+、uv、Node.js 24.14+ 和 Docker Compose。

```bash
./scripts/bootstrap.sh
uv run --env-file .env anyauth subject-create --username owner --display-name 管理员
uv run --env-file .env anyauth web-account-create --subject owner --role admin
uv run --env-file .env python scripts/dev.py
# 另一个终端启动独立前端
npm --prefix web/console run dev
```

开户命令会在终端提示设置密码；启动后打开 http://127.0.0.1:5173 登录，后端 API 位于 http://127.0.0.1:8000。初始化不会创建默认用户、共享凭据或演示数据。Android Studio 打开 `clients/android`，用户通过 Web 的设备绑定二维码注册。

## 文档

从 [文档索引](docs/README.md) 选择使用场景：

- [项目介绍](docs/introduction.md)：背景意义、需求分析、架构设计与实现概述
- [配置](docs/configuration.md)、[部署与运维](docs/deployment.md)、[自动数据库迁移](docs/database-migrations.md)
- [Web 使用](docs/web-console.md)、[Android 使用与构建](clients/android/README.md)、[认证等级](docs/authentication-levels.md)
- [语言无关的集成指南](docs/integration.md)、[协议](docs/protocol.md)、[OpenAPI](docs/openapi.json)
- [架构](docs/architecture.md)、[安全边界](docs/security.md)、[开发与测试](docs/development.md)、[正式发布](docs/release.md)

## 项目结构

```text
src/anyauth/          Python 协议、服务端和业务 SDK
assets/              LOGO 原始设计与资源说明
web/console/         独立 Web 控制台，构建输出到本目录 dist/
clients/android/     Android Compose 认证客户端
examples/node-web-client/  HTTPS/JWS 业务接入示例
examples/upstream-protector/  Go 反向代理与手机审批登录示例
migrations/          完整初始化基线与后续数据库更新脚本
scripts/             开发环境准备和发布检查
docs/                使用、开发、接口和发布文档
deploy/              部署配置
tests/               当前行为的单元与集成测试
```

`var/`、`dist/`、`test-results/` 是本机状态和构建产物。正式部署不复用开发配置、密钥或数据。前端使用 `https://anyauth.example.com`，后端使用 `https://anyauth-api.example.com`；前端通过 `.env` 的 `VITE_API_BASE_URL` 连接后端，Docker 只打包后端。部署方法见 [部署指南](docs/deployment.md)。

## 本地检查

```bash
uv sync --locked
uv run ruff check src tests scripts
uv run ruff format --check src tests scripts
uv run --env-file .env pytest -q
uv run python scripts/check-release.py
```

测试使用独立 PostgreSQL schema；详见开发文档。镜像构建：`docker build -t anyauth:1.0.0 .`。启动默认自动补齐数据库迁移，生产运行不会生成默认账户。第三方程序只通过 HTTP/JWS 接入，不需要注入 Python 代码或访问 AnyAuth 数据库。

## 许可证与署名

Copyright (C) 2026 [@phil616](https://github.com/phil616) <omendecat@gmail.com>。

除另有声明的第三方材料外，本仓库原创代码、文档、配置、示例和资源采用 **GNU Affero General Public License v3.0 or later**（`AGPL-3.0-or-later`）。完整条款见 [LICENSE](LICENSE)，项目授权声明与第三方归属见 [NOTICE](NOTICE)。本软件不提供任何担保。

源码仓库：[phil616/altasci-anyauthaccess](https://github.com/phil616/altasci-anyauthaccess)。分发、修改和网络部署须遵守许可证；对应源码提供方式与 Android 上游许可见 [许可说明](docs/licensing.md)。
