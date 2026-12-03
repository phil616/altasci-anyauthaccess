# Android 调试工程验证记录

## 环境

- 完整 JDK 21、Android SDK Platform 37、Gradle Wrapper 9.8.0、AGP 9.4.1。
- 在独立临时 AVD `threea_auth_debug` 上验证，系统为 Android 17（现有 API 37.1 x86_64 系统镜像）。没有使用或修改用户已有的 AVD 数据。
- APK 包名：`com.altasci.aaa.authenticator.debug`。

## 已完成验证

| 检查 | 结果 |
|---|---|
| Debug APK 编译 | `:app:assembleDebug` 成功，产物 `app/build/outputs/apk/debug/app-debug.apk` |
| JVM 模拟状态测试 | 6 项通过，0 失败、0 跳过 |
| Android 模拟器 Compose 测试 | 3 项通过，0 失败、0 跳过 |
| Android Lint | 0 错误；7 条依赖新版本提示，保留已固定官方模板版本，没有关闭检查 |
| 模拟认证成功 | 界面更新为本地批准，并禁用后续决定 |
| 模拟失败后重试/拒绝 | 失败保持 pending，可再次交互；拒绝后终止 |
| 本地模拟设备 | 生成 mock ID，明确显示「未注册至服务器」 |
| 实际网络健康检查 | 通过 Android 系统对话框授予局域网权限后，模拟器访问 `http://10.0.2.2:8000/healthz` 得到 `HTTP 200` 与 `status:ok` |
| UI 人工检查 | 已检查请求列表及连接页截图；配置深色系统栏样式，并修复反馈提示遮挡操作的问题 |

本次验证修复了模板传递依赖中的旧 Espresso 对 Android 17 已移除 InputManager 反射接口的使用，显式采用稳定 Espresso 3.7.0，并使用 Compose 测试 v2 API。该兼容性调整只影响测试依赖，不赋予应用真实认证能力。

## 运行与截图

模拟器中已实际安装并启动 APK。测试截图位于本机被忽略的 `test-results/requests.png` 与 `test-results/connection.png`，未包含服务器凭据或私钥。

应用的注册、请求、成功和拒绝均为本地模拟；真实 HTTP 仅用于 `/healthz`。没有调用后端 enrollment、proof 或 consume 接口，没有通过模拟操作获得业务权限。
