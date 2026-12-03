# AltasCI AnyAuth Client

Android 客户端名称为 **AnyAuth**，全称 **AltasCI AnyAuth Client**。

独立 Android Studio 工程，基于 Android 官方 architecture-templates/base，并参考 Google Mars Photos 教学仓库的 Repository、ViewModel 与手动依赖注入模式。固定来源与许可证见 [UPSTREAM.md](UPSTREAM.md)。当前代码执行真实设备注册、签名和三级系统认证；仅保留真实认证客户端。

当前版本 **1.0.0**。底部为认证/设置两个入口，跟随系统深浅色。发布签名见 [发布说明](../../docs/release.md)。

应用图标使用自适应矢量前景与白色背景，支持 Android 13+ 单色主题图标；应用内导航使用同一品牌图形。原图和适配关系见 [品牌资源](../../assets/README.md)。

## 打开与运行

Android Studio 打开仓库中的 `clients/android`，等待 Gradle Sync，选择 `app` 和 debug 构建后运行。最低 Android 11/API 30，编译/目标 API 37，Gradle 9.8.0。工程 daemon JVM 配置要求 JDK 25；本机已缓存，Studio 应使用完整 JDK，不使用缺少 javac 的 JRE。Wrapper 已固定发行包 SHA-256。Google Maven 构建依赖默认通过阿里云镜像解析，不从 Google Maven 获取；应用不集成 GMS、Firebase、Play Integrity 或 SafetyNet。

这台机器此前遇到 Wayland/OpenGL 初始化失败并被系统 OOM 终止，可用：

```bash
./scripts/studio-safe.sh
```

脚本按工程路径启动本机 `/snap/bin/android-studio`，限定 IDE 堆内存并使用 X11/软件渲染，不改全局 IDE 配置。可用 `AAA_STUDIO_BIN` 指定其他安装。项目已限制 Gradle worker 与内存；同时开多个模拟器仍可能耗尽内存，建议一次使用一个。

```bash
./gradlew :app:assembleDebug :app:assembleRelease :app:testDebugUnitTest :app:lintDebug :app:lintRelease
adb install -r app/build/outputs/apk/debug/app-debug.apk
```

未配置发布 keystore 时，Release 构建输出未签名 APK。可通过发布说明中的四个环境变量配置正式签名，或使用 Android Studio 的 Generate Signed Bundle/APK 向导。不要提交签名私钥或口令。GitHub Release 按本项目约定只发布 Debug APK，标签触发和手动发版方式见 [发布说明](../../docs/release.md)；正式签名 APK 仅按需手动构建。Release 使用默认系统 TLS 信任且禁止 HTTP；没有信任所有证书或跳过主机名校验的开关。

## 注册与审批

1. 登录 Web 控制台，在“认证设备”点击“绑定新设备”，确认账户密码后显示五分钟有效的一次性二维码。管理员可选择目标用户，普通用户只绑定自己。
2. Android 点击“扫描 Web 注册二维码”并允许相机权限，核对账户、服务地址与主体，填写设备名称后点击“确认注册设备”。也可以“导入绑定 JSON 文件”或“粘贴绑定 JSON”，三种方式共用解析与校验。旧版 Web 下载的完整 JSON 继续兼容；手动公钥输入框也能提取完整绑定 JSON 中的公钥。模拟器绑定时选择 Web 的“本机 Android 模拟器”；仅 debug 允许回环 HTTP，真机正式连接使用后端 HTTPS 地址 `https://anyauth-api.example.com`；前端 `https://anyauth.example.com` 只提供管理页面。
3. Android 37 访问私有网络会请求局域网权限；公共 HTTPS 不需要此权限。企业内部 DNS 可勾选“连接企业内网”。拒绝权限不会发送注册操作。
4. 注册前勾选可用的密码级/生物级能力，系统凭据需已设置，生物识别需已登记。每个高等级密钥登记时也会触发系统认证。注册时生成 Android Keystore 非导出 P-256 密钥，签署登记挑战，保存真实 device/key/subject ID 与设备凭据。应用不接受业务系统的客户端凭据。
5. 业务系统发起请求后，前台每五秒查询。应用用预置公钥检查 ES256 签名、kid、issuer、主体、摘要、有效期和 confirm/password/bio 的等级与密钥策略；只展示验签后的业务操作、上下文与匹配码。
6. 核对后点击批准或拒绝，再确认提交。应用重新读取服务端请求、比对展示摘要，再用登记密钥签署决定，不包含模拟成功入口。

设置页可进行真实健康检查、带签名令牌轮换、管理员提供的新公钥清单更新，以及清理本机注册。清理本机不会撤销服务器记录；丢失设备/重装/轮换响应丢失时，应先由管理员撤销旧设备再登记。当前不做后台推送或常驻轮询，切回前台获取最新状态。

设置页提供默认关闭的“保护认证器”开关，无需先绑定设备。开启前需要通过一次 Android 系统认证；开启后每次冷启动必须先通过系统认证才能进入应用，支持系统允许的生物识别或锁屏 PIN、图案、密码。取消或认证失败会停留在锁定页，可以重试或退出；尚未设置系统认证方式时不能开启。解锁状态只保存在当前应用进程中，从后台返回或旋转屏幕不重复验证；进程被系统回收、强制停止或重启手机后需重新认证。关闭开关后不再验证启动身份。此保护与业务操作的 confirm/password/bio 等级独立，解锁应用不能代替操作要求的系统认证。

设备凭据和配置整体由 Keystore AES-GCM 加密后存入应用私有存储；注册令牌不保存在 saved state；禁止系统备份/跨机迁移。设备解密失败时拒绝使用旧配置，不回退明文存储。密钥不能导出不代表应用被控制后无法被调用；密码/生物级由系统认证授权本次签名，服务端默认验证设备签名与等级绑定，可显式开启离线硬件证明校验；assurance 仍为 device_key，auth_level 表示本次请求绑定的等级。默认模式信任官方客户端执行系统认证，不声称服务端远程验证了手机硬件状态。配置步骤、设备要求及升级见 [三级操作认证](../../docs/authentication-levels.md)。

二维码直接包含完整绑定 JSON，由应用内置 ZXing 在本机识别，不依赖 Google Play 服务、第三方扫码应用或外部二维码服务，不上传相机画面。文件导入限制 32KB；过期、错误来源类型、地址/issuer/公钥指纹不匹配时拒绝导入，注册时还核对 challenge 的用户主体和注册 ID。网络失败会区分 DNS、超时、TLS 证书、HTTP 跳转和 HTML 响应；反代应完整转发 `/api/v1/`，`PUBLIC_URL` 应是设备实际可访问的最终 HTTPS origin。

## 验证

```bash
./gradlew :app:testDebugUnitTest :app:connectedDebugAndroidTest
```

仪器测试会清理测试设备的本应用 debug 注册配置，只在可清空的模拟器执行。`DeviceCryptoTest` 验证真实 Keystore 签名、篡改/错误 pin 拒绝与配置加密落盘；`EnrollmentTransferTest` 检查 JSON 兼容性及错误数据；`ApiClientTransportTest` 检查 UTF-8 传输和反代错误；`EnrollmentUiTest`、`ApprovalUiTest` 的 fake 仅存在 test APK，验证导入后显式确认和批准/拒绝。`NetworkApprovalTest` 与 `SystemAuthenticationTest` 标记为 LargeTest，常规 connected 测试排除它们；分别需要真实联调参数和已配置凭据的临时模拟器。

从仓库根目录运行真实 Python/Android 联调：

```bash
# 先构建 debug 与 androidTest APK，再选择一个可清理注册信息的临时模拟器
ANYAUTH_ANDROID_SERIAL=emulator-5580 uv run pytest -q tests/integration/test_android.py
```

此检查登录真实 Web API，获取绑定 JSON 和二维码 PNG，在 Android 使用 ZXing 实际解码并验证两种内容相同，再以隔离 PostgreSQL schema、真实 HTTP 服务和 Keystore 完成注册、请求验签、签名审批、Grant 消费及凭据轮换；没有替换密码学或网络 Repository。该 PNG 解码检查不等于物理相机扫码验收。调试回环 HTTP 不代表生产 TLS 验收，生产 TLS 由独立容器测试及实际环境验收覆盖。详情见根目录 [开发与测试](../../docs/development.md)。

扫码集成参考 [ZXing Android Embedded 官方说明](https://github.com/journeyapps/zxing-android-embedded)。

三级完整联调（仅临时模拟器，先设置该模拟器的系统 PIN 并登记虚拟指纹）：

```bash
ANYAUTH_ANDROID_SERIAL=emulator-5580 \
ANYAUTH_ANDROID_SYSTEM_PIN=648293 \
ANYAUTH_ANDROID_BIOMETRIC=1 \
uv run pytest -q tests/integration/test_android.py
```

PIN 必须替换为该临时模拟器已有的 PIN；脚本不会修改锁屏设置。联调会在每级注册和批准时驱动真实系统认证，验证对应 Grant 的 method/auth_level。测试遵循默认的设备签名策略；严格硬件证明模式需另行准备支持该模式的设备。系统弹窗专项还验证一次认证不能签署第二份证明，以及取消生物认证不会生成签名。

## 许可证

AnyAuth 原创部分与应用整体采用 [AGPL-3.0-or-later](../../LICENSE)，署名为 Copyright (C) 2026 @phil616 <omendecat@gmail.com>。上游 Apache-2.0 材料保留原许可与署名，见 [来源记录](UPSTREAM.md)、[Apache-2.0 全文](../../LICENSES/Apache-2.0.txt) 和 [NOTICE](../../NOTICE)。APK 附带许可文本，设置页的“关于 AnyAuth”提供许可证和源码入口。
