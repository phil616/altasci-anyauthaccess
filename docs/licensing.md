# 许可证与源码提供

Copyright (C) 2026 @phil616 <omendecat@gmail.com>。

本仓库原创代码、文档、配置、示例和资源采用 GNU Affero General Public License 第 3 版或（由接收者选择）任何后续版本，SPDX 标识为 `AGPL-3.0-or-later`。完整条款见 [LICENSE](../LICENSE)，授权声明、免责与第三方归属见 [NOTICE](../NOTICE)。不附加额外使用限制。

## 第三方材料

Android 官方模板、Gradle Wrapper 和教学改写中的上游原始部分保留 Apache-2.0 与原版权声明；本项目新增和修改部分及应用整体采用 AGPL-3.0-or-later。来源与固定提交见 [Android 上游记录](../clients/android/UPSTREAM.md)，上游许可全文见 [Apache-2.0](../LICENSES/Apache-2.0.txt)。本次许可调整不撤回旧版本已授予的 Apache-2.0 权利。

公共 Android 证明根证书为第三方信任数据，不按本项目原创作品重新授权；来源见 [证书说明](../src/anyauth/server/trust/README.md)。外部依赖和远程引用资源适用其各自许可证。

## 分发与网络部署

分发源码或二进制时保留适用的版权、许可和第三方声明，遵循 LICENSE 中对应的源码提供条款。对应源码应与所分发版本相匹配，包含修改、构建和安装所需的脚本及其他受许可证要求的材料。

AGPL 第 13 条要求：如果修改本程序，修改版必须向通过网络与其交互的用户显著提供免费取得该修改版对应源码的机会。应提供与运行版本相匹配的完整源码下载；仅链接未包含部署修改的上游仓库不足以履行该要求。分发前端 JavaScript、APK、Python 包和容器时，还需遵循许可证中相应的分发条款。

官方源码仓库为 [phil616/altasci-anyauthaccess](https://github.com/phil616/altasci-anyauthaccess)。发布时保留可追溯的标签或提交；部署修改版时，在 Web 控制台和 Node 示例构建环境设置 `VITE_SOURCE_URL`，指向对应版本的公开源码归档或可下载的源码仓库。Android 修改版也应更新“关于 AnyAuth”中的源码地址。

Web 构建产物附带 `LICENSE.txt`、`NOTICE.txt` 和 `Apache-2.0.txt`；Python 分发包与容器附带项目许可文件；APK 的 `assets/legal/` 附带相同的项目与上游许可文本。这些文件不能替代第三方依赖各自要求的声明。

本页是项目的使用说明，具体权利义务以许可证全文为准。联系作者：<omendecat@gmail.com>。
