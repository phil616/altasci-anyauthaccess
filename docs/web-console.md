# Web 认证控制台

Web 管理平台是独立静态前端，部署在 `https://anyauth.example.com`，通过 `https://anyauth-api.example.com` 调用后端。页面、JavaScript、CSS 和 SVG 图标独立构建，不进入 Python wheel 或服务端 Docker 镜像，不依赖外部 CDN。源码位于 `web/console`，采用 React、MUI、React Query 和 React Router。应用权限支持为每个 action 配置三级最低认证要求，见 [三级操作认证](authentication-levels.md)。

## 首次启动

首次启动会自动创建包含 Web 账户和会话表的完整 `initial` schema。初始化连接需有建表权限；如使用受限运行角色，可先执行 `anyauth migrate`，再通过 `db-provision-runtime` 授权。应用已不再检查数据库账户的权限级别，owner 或超级用户也可以使用。

本机开发：

```bash
npm --prefix web/console ci --ignore-scripts
uv sync --locked
uv run --env-file .env anyauth migrate
# 如果已有合适的 Subject，直接使用其用户名开通 Web 账户。
uv run --env-file .env anyauth subject-create --username owner --display-name 管理员
uv run --env-file .env anyauth web-account-create --subject owner --role admin
uv run --env-file .env python scripts/dev.py
```

`web-account-create` 在终端隐藏输入并确认密码，密码须为 15–128 个字符。非交互环境使用 `--password-file`，秘密文件仅限操作者读取。没有默认管理员、初始共享密码或启动时自动开户。重复开户会失败，不会覆盖现有身份或密钥。

另一个终端运行 `npm --prefix web/console run dev`，本机打开 `http://127.0.0.1:5173`。后端运行在 `http://127.0.0.1:8000`，设置 `WEB_ORIGINS='["http://127.0.0.1:5173"]'`。正式前端为 `https://anyauth.example.com`，通过 `.env` 的 `VITE_API_BASE_URL=https://anyauth-api.example.com` 连接后端；独立发布方法见 [部署指南](deployment.md)。

Docker 与 Compose 开户命令见 [部署指南](deployment.md)。容器 CLI 复用 API 环境变量，首次开户通过终端隐藏输入密码。后台只有 Web 管理员能够创建普通用户，Web 页面不提供管理员提权接口。

## 页面和角色

| 页面 | 普通用户 | 管理员 |
| --- | --- | --- |
| 工作概览 | 自己的设备、审批及授权统计 | 全平台统计与最近审批 |
| 认证设备 | 生成自己的绑定信息、查看和撤销自己的设备 | 查看、绑定和撤销平台用户设备 |
| 审批记录 | 查看自己的记录、状态、匹配码与业务参数 | 查看平台审批记录 |
| 账户安全 | 修改自己的密码、查看会话、退出其他浏览器 | 相同的个人账户安全功能 |
| 用户管理 | 无权访问 | 开户、为原有用户开通 Web、启停普通用户、重置初始密码 |
| 接入应用 | 无权访问 | 创建应用、选择授权用户与 action、修改范围、轮换凭据、停用应用 |
| 审计日志 | 无权访问 | 分页读取真实审计事件与关联对象 |

管理员角色代表明确的平台管理权限，可以查看所有用户记录。Web 管理员角色与 PostgreSQL 账户相互独立；实际数据库权限由部署配置决定，应用不再检查或强制审计表只能追加。用户禁用会撤销浏览器会话，并由原协议检查阻止其 Android 继续操作；重新启用不会恢复已撤销会话。管理员账户的角色及恢复由主机运维工具维护，网页不能停用或重置管理员，避免误锁整个控制台。

## 用户开户与设备绑定

1. 管理员在“用户管理”创建用户名、显示名称和初始密码，安全交付给对应用户。
2. 用户首次登录必须先修改初始密码。完成前不能读取设备、审批或生成绑定令牌。
3. 用户在“认证设备”选择绑定，重新输入自己的账户密码，取得短期一次性注册二维码。
4. 在新版 Android 点击“扫描 Web 注册二维码”，允许相机权限，核对账户及服务地址后确认注册。也可以下载完整绑定 JSON，在 Android 选择文件导入或粘贴完整内容，无需拆分字段。Android 按原协议生成 Keystore 密钥并完成真实注册。
5. 设备列表刷新后出现真实登记设备；业务系统发起的请求由对应 Android 人工审批。

本机 HTTP 页面提供“本机 Android 模拟器”选项，生成 `http://10.0.2.2:端口` 与匹配的公钥清单 origin，避免模拟器把 127.0.0.1 解释为手机自身。该选项在生产被服务端拒绝。真机需能够访问配置的服务地址，正式使用受信任 HTTPS。

绑定令牌、公钥配置和新应用 Token 只在生成结果窗口显示，刷新、关闭窗口或退出不会恢复原值。公钥本身是公开信息，但绑定令牌和应用 Token 必须作为秘密交付。下载绑定 JSON 会在用户选择的位置保存短期秘密，应在绑定完成后按组织要求清理。页面不保存认证秘密到 localStorage 或 sessionStorage。

二维码由服务端本地生成 PNG，内容与下载的绑定 JSON 一致，包含服务地址、issuer、可信公钥、用户主体、注册 ID、一次性令牌与过期时间；不经过第三方图片或短链接服务。关闭窗口移除二维码，过期后隐藏图片并提示重新生成。若轮换公钥过多超过单码容量，页面提示改用 JSON 文件导入；文件保留全部公钥。旧 Android 不包含扫码/导入入口，需要安装新版 APK。

网页没有批准或拒绝业务请求的按钮。浏览器会话不能代替 Android 设备签名；审批详情提供可核对的只读参数和状态。

## 会话与密码保护

WebAccount 独立关联一个既有 Subject，设备身份不会因开通 Web 而改变。WebSession 为可撤销的数据库会话，只存随机 session token 的 SHA-256 摘要。

生产 cookie 使用 `__Host-anyauth_session`、Secure、HttpOnly、SameSite=Strict、Path=/，不设置 Domain，只属于 API 主机 `anyauth-api.example.com`。前端请求使用 `credentials: include` 携带 Cookie，前端 JavaScript 无法读取它。默认最长 8 小时，空闲 30 分钟后失效。修改或重置密码会撤销旧会话；自己改密后为当前浏览器签发新会话，CSRF token 同时轮换。登录与重置通过账户锁串行，防止旧密码验证在重置后创建仍有效的会话。

密码采用带独立随机盐的 scrypt（N=32768、r=8、p=3），单 worker 最多两个并行 KDF，限制内存占用。登录按来源和用户名共享限流；敏感操作重验密码，另按账户限制尝试次数。不存在用户、错误密码和禁用账户返回相同登录错误。

所有写操作检查 `WEB_ORIGINS` 白名单、自定义请求头和会话绑定 CSRF token；登录也必须来自受信任前端并使用 JSON。CORS 仅对这些精确来源开放凭据请求，不代替 CSRF 校验。独立静态托管提供前端 CSP，禁止内联脚本、eval、第三方脚本与嵌入，允许 MUI/Emotion 生成的内联样式；显示名称和业务参数进行 HTML 转义。用户隔离与管理员权限均由后端检查，隐藏菜单不是授权依据。

Web 账户是设备注册的信任入口之一：知道账户密码可以登记自己的新设备，因此需要保护密码及初始密码交付渠道。当前未提供组织 SSO、邮箱自助找回、密码泄漏库检查或 Web 多因素登录；需要这些能力时应接入组织身份系统，而不能把现有密码登录描述为多因素认证。

## 恢复与运维

管理员丢失网页登录密码时，运维人员使用既有账户恢复命令：

```bash
uv run --env-file .env anyauth web-password-reset --subject owner
```

此命令撤销该账户全部浏览器会话，并要求下次登录修改初始密码。它不会自动吊销 Android 或业务客户端凭据；设备丢失需单独撤销。Web 用户临时密码过期与邮件交付不由系统自动处理，管理员应及时交付并监督首次改密。

可配置 `WEB_SESSION_HOURS`、`WEB_IDLE_MINUTES` 和 `WEB_LOGIN_PER_MINUTE`。若通过 Compose 修改，需显式加入 api environment。维护任务清理绝对过期的浏览器会话；审计及审批历史保持原保留策略。备份必须包含新增的账户和会话表，恢复环境应隔离网络，按事故情况撤销恢复出的旧会话。

主要依据：[OWASP 密码存储](https://cheatsheetseries.owasp.org/cheatsheets/Password_Storage_Cheat_Sheet.html)、[会话管理](https://cheatsheetseries.owasp.org/cheatsheets/Session_Management_Cheat_Sheet.html)、[CSRF 防护](https://cheatsheetseries.owasp.org/cheatsheets/Cross-Site_Request_Forgery_Prevention_Cheat_Sheet.html)。
