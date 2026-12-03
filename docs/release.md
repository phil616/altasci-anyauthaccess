# 发布 1.0.0

服务端/Python SDK、Android、控制台和 Node 示例版本统一为 1.0.0；数据库以单一 `initial` 初始化基线开始。Android versionCode 9，后续发布递增。按全新项目部署，启动自动幂等初始化；后续重启保留账户、设备和签名身份，不提供历史数据库基线的兼容升级。

正式版本采用语义化版本号；协议或配置的不兼容变更在发布说明中明确列出，数据库变更新增迁移，不重写已发布的迁移文件。

## GitHub Release：仅 Android 调试 APK

工作流为 [android-release.yml](../.github/workflows/android-release.yml)。GitHub Release 只上传一个 `AnyAuth-v版本号-debug.apk`，不上传 wheel、镜像、前端、未签名 Release APK、校验清单或测试报告。SHA-256 和源提交写入发布说明。GitHub 自动提供的 Source code 归档是平台自带入口，不是工作流上传的附件。

GitHub Actions 仅处理 Android。推送到 `main`、发起 PR 或手动运行 [Checks](../.github/workflows/checks.yml) 时，执行 `assembleDebug`、`testDebugUnitTest` 和 `lintDebug`。发版对标签对应的提交执行同样的检查。两个工作流都在 `ubuntu-24.04` 上使用预装的 Android SDK Platform 37.0 和 Build Tools 37.0.0，并配置 JDK 25。Python、Web、数据库和镜像的检查与构建见下方本地命令及[开发指南](development.md)。

### 手动打标签并发版

1. 将工作流提交到 GitHub 默认分支，按项目版本规则更新并提交 Android 的 `versionName` 与递增的 `versionCode`。
2. 在 Actions 选择 **Android debug release → Run workflow**，选择待发布代码的分支或标签，填写 `tag`，例如 `v1.0.0`。
3. 工作流先构建和检查 APK，成功后为该提交创建 annotated tag，再在同一流程中发布。无需 PAT；只在发布 job 授予内置 `GITHUB_TOKEN` 的 `contents: write`。

标签必须与 Android `versionName` 完全一致（加 `v` 前缀）。支持 `v1.2.3` 及 `v1.2.3-alpha.1`、`v1.2.3-beta.1`、`v1.2.3-rc.1`；预发布标签对应的 `versionName` 也应包含后缀，发布时自动标记为 prerelease。已有标签必须指向本次构建的同一提交，不会移动或覆盖标签。

用内置 Token 创建标签不会自动触发第二次标签工作流，因此手动入口直接在当前流程完成后续发布，不依赖递归事件。

### 本地推送标签

更新版本并提交后，也可推送标签触发同一工作流：

```bash
git tag -a v1.0.0 -m "Release v1.0.0"
git push origin refs/tags/v1.0.0
```

以上命令会写入远端，仅在确定要发布时执行。本地编写或验证工作流不执行这些操作。

### 调试签名与覆盖安装

默认使用 Android 标准调试签名，不需要正式发布 keystore。GitHub 临时 runner 生成的调试密钥可能在不同运行间变化，签名不同时无法覆盖安装；卸载会清除认证器的设备绑定，之后需重新注册。

需要稳定覆盖安装时，可将专门的调试 keystore 以 Base64 保存到仓库 Actions secret **ANDROID_DEBUG_KEYSTORE_BASE64**。它须使用标准调试别名 `androiddebugkey` 和密码 `android`；只配置测试密钥，不配置正式发布密钥。工作流恢复到 runner 的 `~/.android/debug.keystore`，只上传 APK，不上传密钥。

### 草稿和失败恢复

APK 先在只读构建 job 中生成并上传本次 Actions artifact；发布 job 下载后重新检查文件数量、名称和 SHA-256。随后创建草稿、上传唯一 APK、回读附件列表并下载核对字节，最后确认标签仍指向已测试提交，再发布。这样也兼容启用不可变 Release 的仓库。

已有 Release 或草稿时自动停止，不覆盖附件。检查对应 run、标签 SHA 和草稿资产；确认草稿 APK 与构建摘要一致后，可手动完成该草稿。已发布版本需要修复时使用新版本，不移动旧标签。自动发布说明通过 [.github/release.yml](../.github/release.yml) 按 PR 标签分类。

## 其他组件的本地构建

以下是独立组件的本地构建命令，不属于 GitHub Release 流程或附件：

按 [开发指南](development.md) 完成检查和真实环境验收。随后构建：

```bash
npm --prefix web/console run build
uv build --wheel
uv run python scripts/check-release.py
docker build -t anyauth:1.0.0 .
cd clients/android
./gradlew :app:assembleDebug
```

wheel 位于 `dist/`，包含后端、SDK、迁移和可选静态证明根，不包含前端资源、tests、examples 或本机凭据。Docker 只构建后端，无需 Node。前端是单独制品 `web/console/dist/`，通过 `.env` 中的 `VITE_API_BASE_URL` 指定后端域名；应单独发布到静态托管，不部署前端 Docker。

## 正式签名 APK（仅手动构建）

用个人或组织长期保管的发布 keystore，不使用 debug 证书作为正式签名。通过安全环境变量提供：

```text
ANYAUTH_ANDROID_KEYSTORE=/absolute/path/release.jks
ANYAUTH_ANDROID_STORE_PASSWORD=签名库密码
ANYAUTH_ANDROID_KEY_ALIAS=发布密钥别名
ANYAUTH_ANDROID_KEY_PASSWORD=密钥密码
```

设置后 assembleRelease 产生签名 APK。未提供 keystore 时仅产生 unsigned APK，不能作为安装包分发；不自动生成正式身份或使用调试密钥冒充发布签名。也可用 Android Studio 的 Generate Signed Bundle / APK 向导。

用 SDK apksigner verify 检查最终 APK，再生成 SHA-256。密钥和密码不得提交仓库或输出到日志。正式包名与 debug 的 .debug 后缀不同，debug 设备需要在正式版重新绑定。后续更新保持签名身份并提高 versionCode。保留 Android 的 LICENSE 和 UPSTREAM.md；根项目的公开授权条款由维护者另行确定，不自动将上游许可扩大到整个仓库。

## CNB 部署

仓库保留停用的 `.cnb.yml.disable` 部署模板，不会自动触发发布。该模板只构建和部署后端镜像，公开 API 使用 `https://anyauth-api.example.com`，`WEB_ORIGINS` 为 `["https://anyauth.example.com"]`。镜像不构建或发布前端。独立前端按 [部署指南](deployment.md) 发布到静态托管。

远端服务器须事先准备 `/opt/altasci-aaa/backend.env`，其中包含既有数据库的 `DATABASE_URL`，文件权限设为 600，由部署管理员通过秘密管理流程配置。流水线不在源码中保存数据库密码。原有密钥挂载、容器名称与端口继续使用；保留数据库、服务端签名密钥和 issuer。

运行接口包含 `APP_ENV`、`DATABASE_URL`、`PUBLIC_URL`、`WEB_ORIGINS`、`ALLOWED_HOSTS`、`SERVER_ISSUER`、`SERVER_PRIVATE_KEY`、`SERVER_PUBLIC_KEY` 和 `FORWARDED_ALLOW_IPS`；代理信任变量由 Uvicorn 处理。配置回归检查验证该接口和前后端域名约定，不再把流水线锁定为旧部署的文件摘要。

首次部署按独立前端和后端 API 的双域名方式配置，详见 [首次部署验证](deployment.md#首次部署验证)。本地构建和静态检查不代表已部署；不推送或连接生产服务器。
