# 官方来源与修改记录

本项目从 Android 官方模板提取 Gradle Wrapper、Kotlin DSL 工程设置、版本目录与许可证，再围绕 3A 调试需求实现 Compose 界面。没有复制上游 Git 历史、CI、Room 数据库或 Hilt/KSP 配置。

## Android Architecture Starter Templates

- 仓库：https://github.com/android/architecture-templates
- 分支：`base`
- 固定参考提交：`5467a8dcca30a81b4e31fda5863dd6c65836de0d`
- 提交链接：https://github.com/android/architecture-templates/tree/5467a8dcca30a81b4e31fda5863dd6c65836de0d
- 许可证：Apache-2.0，完整文本见 [Apache-2.0](../../LICENSES/Apache-2.0.txt)。
- 直接使用：`gradlew`、`gradlew.bat`、`gradle/wrapper/`、Gradle 属性和版本目录。
- 修改：工程名称、应用包名、模拟界面、构建依赖；移除 Hilt、Room、KSP 和导航依赖，仅保留单模块 Compose/ViewModel 需要的组件。原始构建文件中的 AOSP 署名保留。测试额外显式依赖稳定 Espresso 3.7.0 以兼容 Android 17；Compose 测试使用 v2 API。

## Android Basics with Compose / Mars Photos

- 官方教学仓库：https://github.com/google-developer-training/basic-android-kotlin-compose-training-mars-photos
- 分支：`main`
- 固定参考提交：`8399c839ce5f4be66e0ae1103ed0e04121c97fe4`
- 提交链接：https://github.com/google-developer-training/basic-android-kotlin-compose-training-mars-photos/tree/8399c839ce5f4be66e0ae1103ed0e04121c97fe4
- 许可证：Apache-2.0。
- 参考并改写：`data/AppContainer.kt` 的应用级手动依赖注入，以及 `ui/screens/MarsViewModel.kt` 的 Repository 注入、协程和 ViewModel Factory 模式；对应改写文件保留 AOSP 署名。
- 未引入 Mars 图片、NASA 数据、Coil 或 Retrofit；真实网络 Repository 现已实现设备注册、请求读取、审批证明、凭据轮换和健康检查，遵循教学中的分层模式。

## 对应官方教学

- https://developer.android.com/codelabs/basic-android-kotlin-compose-add-repository
- https://developer.android.com/develop/ui/compose/architecture

本次许可调整后，新增的 AnyAuth 界面、密码学接入、模型、测试及本项目修改按仓库根目录的 [AGPL-3.0-or-later](../../LICENSE) 授权；上游原始部分继续保留 Apache-2.0 及 AOSP 署名。Android 应用作为整体按 AGPL-3.0-or-later 分发，详见 [NOTICE](../../NOTICE)。本次调整不撤回已按 Apache-2.0 发布版本的既有授权。该应用不是 Google 官方产品。

## 二维码扫描依赖

- [ZXing Android Embedded](https://github.com/journeyapps/zxing-android-embedded) 4.3.0，Apache-2.0，通过 Maven Central 引入；使用应用内 CaptureActivity/ScanContract 和本地 ZXing 解码器，不依赖外部扫码服务。
