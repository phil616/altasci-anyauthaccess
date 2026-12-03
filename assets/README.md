# 品牌资源

原始设计保留在 `AltasCI_Authenticator.svg`（透明底）与 `AltasCI_Authenticator_App.svg`（白色圆角底）。应用名称仍为 AnyAuth，衍生资源保留原有盾牌、图形与蓝色渐变。

| 用途 | 实际资源 | 适配方式 |
| --- | --- | --- |
| Web 登录与导航 | `web/console/public/logo.svg` | 透明矢量，组件按场景提供白色底板 |
| 浏览器图标 | `web/console/public/favicon.svg`、`favicon-32.png`、`favicon.ico` | 白色圆角底；ICO 含 16、32、48 像素 |
| Apple 主屏幕图标 | `web/console/public/apple-touch-icon.png` | 180×180 不透明白底，由系统裁切圆角 |
| Android 应用内 | `clients/android/app/src/main/res/drawable/ic_authenticator.xml` | 原路径转 VectorDrawable，渐变转为局部坐标 |
| Android 启动图标 | 同目录 `ic_launcher_foreground.xml`，以及 `mipmap-anydpi-v26/ic_launcher.xml` | 透明前景与纯白背景分离，前景缩放至 66%，为圆形等系统蒙版保留安全区 |
| Android 主题图标 | 同目录 `ic_launcher_monochrome.xml`，以及 `mipmap-anydpi-v33/ic_launcher.xml` | 使用单色轮廓与实心图形，由 Android 13+ 桌面着色 |

修改原始设计后需同步这些衍生资源。Web 的 `public` 资源会在构建时复制到独立前端的 `web/console/dist/` 根目录，不直接修改构建输出；Android 使用矢量资源，不需要按屏幕密度存放多套位图。桌面蒙版、主题图标和图标缓存由设备启动器决定。
