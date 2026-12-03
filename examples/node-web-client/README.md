# Node.js Web 客户端：连接真实 AnyAuth

本示例采用 [AGPL-3.0-or-later](../../LICENSE)，版权与第三方声明见 [NOTICE](../../NOTICE)。页面底部提供源码与许可证入口；部署修改版时，构建前设置 `VITE_SOURCE_URL` 为对应版本的完整源码地址，详见 [许可说明](../../docs/licensing.md)。

支持三级认证：页面按应用策略自动设置最低等级，可选择确认、系统密码或强生物识别。推荐 action 为 `note.delete`，兼容原 `notes.delete`。详情见 [三级操作认证](../../docs/authentication-levels.md)。

这是一个独立的业务 Web 程序，用 Express 提供页面与接口，用 SQLite 保存真实笔记、会话和授权执行记录。它直接访问配置的 AnyAuth 服务，没有模拟批准按钮、内置设备私钥或替代服务端。正式 Android App 负责签名审批。

可以在电脑上运行此程序，连接远程 AnyAuth；手机只需要能访问那个 AnyAuth 服务，不需要访问电脑上的 Node 程序。

## 最简启动：服务地址 + ID + Token

先确保服务端已更新到支持 `GET /api/v1/client` 的版本，在 AnyAuth Web 中创建接入应用，选择获准审批的用户，允许 **`note.delete`**。这些用户需已绑定自己的 Android。

需要 Node.js 24.14+。在本目录执行：

```bash
npm ci
ANYAUTH_URL='https://anyauth-api.example.com' \
ANYAUTH_CLIENT_ID='你的应用ID' \
ANYAUTH_CLIENT_TOKEN='你的应用Token' \
npm start
```

浏览器打开 **http://localhost:3000** 即可使用。服务地址填写 AnyAuth 后端 API 域名，不能填写前端管理平台域名。实际替换服务地址、ID 和 Token；不需要 `.env`、公钥文件、用户 UUID 或额外页面密码。

程序自动从已认证的 AnyAuth 应用接口取得 issuer、公钥及获准用户。一个用户时自动选中；多个用户时在页面的“审批用户”中选择。ID 与 Token 必须属于同一个应用。Token 保留在 Node 后端，不会交给浏览器。

第一次加载公钥使用配置地址的 HTTPS 证书验证建立信任；后续请求仍验证签名、固定 kid、有效期及业务参数。Node 启动期间不会接受普通业务响应临时提供的新公钥。更新配置或轮换公钥后重启 Node。

手机只连接 AnyAuth 服务，不需要访问此 Node 程序。Node 默认监听本机 127.0.0.1:3000，打开页面自动建立会话。

<details>
<summary>可选配置：端口、页面密码、反代与旧版文件配置</summary>

| 配置 | 用途 |
| --- | --- |
| `PORT` | 默认 3000；不设置 PUBLIC_ORIGIN 时自动采用 http://localhost:PORT |
| `HOST` | 默认 127.0.0.1；需要被其他机器访问时可改为 0.0.0.0 |
| `PUBLIC_ORIGIN` | 浏览器实际访问此 Node 的 origin，用于 Host/Origin/CSRF 和 Cookie 属性 |
| `WEB_PASSWORD` / `WEB_PASSWORD_FILE` | 可选的页面访问密码，15–128 字符；需要保护公开页面时设置 |
| `DATA_DIR` | 默认当前目录 var/，保存 SQLite 笔记、会话及回执 |
| `ANYAUTH_SUBJECT_ID` | 可选，固定使用某个获准用户；通常直接在页面选择 |
| `ANYAUTH_CLIENT_FILE` | 可选，用含 client_id/client_token（或 Web 的 id）的 JSON 文件代替环境变量 |
| `ANYAUTH_TRUSTED_KEYS_FILE` | 可选，指定运维提供的公钥清单；通常自动加载 |

高级模式保留兼容性：同时指定公钥文件和主体 UUID 时，可以连接未提供自动配置接口的旧版 AnyAuth。导出公钥使用 `docker exec altasci-anyauth anyauth keys-export`；业务应用可通过 Web 创建，或 CLI `client-create --name node-notes --subject 实际用户名 --action notes.delete` 创建。

反代到 Node 可以使用 HTTP，保留浏览器请求的 Host；PUBLIC_ORIGIN 填外部访问地址。外部用 HTTPS 时 Cookie 自动启用 Secure。

AnyAuth 地址默认使用 HTTPS。仅临时本机联调可以通过 `ANYAUTH_ALLOW_INSECURE=true` 使用回环 HTTP，正常远程服务不需要该开关，不跳过证书验证。

</details>

## 测试完整流程

1. 在页面创建一条笔记，输入标题和内容。数据实际写入 SQLite。
2. 点击该笔记的「请求删除」，Node 后端用应用 Token 请求真实 AnyAuth，并验签后持久化原始请求。
3. 页面显示匹配码。打开目标用户自己的 Android，核对应用、操作、笔记标题、匹配码和上下文。
4. 在 Android 批准并确认提交。页面每 5 秒查询一次状态，变为「已批准，等待执行」。
5. 点击「验证授权并删除」。Node 后端重新查状态，消费一次性授权，验证 ES256、固定 kid、issuer、aud/sub、nonce、请求摘要、action、认证策略及有效期。
6. 验签通过后，在同一 SQLite 事务中写入唯一授权账本、删除原笔记、保存执行回执。页面显示真实删除时间与授权记录 ID。

也可以测试拒绝或取消：拒绝在 Android 完成，取消在本页面完成；两种情况下笔记都保留。没有有效设备、用户/应用禁用、应用 action 不匹配、令牌过期、断网或签名错误时不会执行删除。

重复点击执行不会再次删除；完成的操作返回已有回执，执行中的并发请求被拒绝。若进程在消费期间退出或响应丢失，操作标为「执行未确认」，不会自动重试，需要核查本地记录后重新审批。此程序只删除自己的笔记，不会执行 SSH、系统命令或修改 AnyAuth 用户数据。

## 状态和数据

本程序适合检查真实服务接入流程，页面可选择当前应用获准使用的审批用户。浏览器使用独立随机会话，操作按会话隔离，应用 Token 不会发送给浏览器。默认会话 8 小时；选择页面密码模式时需要先登录。

SQLite 文件位于 `DATA_DIR/business.sqlite3`，保存笔记、原始签名请求、会话摘要和执行记录。重启会保留数据及有效会话；更换访问密码后撤销原会话。目录绑定 AnyAuth origin 和应用，更换实例或应用时使用新的 DATA_DIR。旧单用户数据目录会在用户仍获授权时自动兼容。使用同一个数据目录时只运行一个 Node 实例。

密钥或应用 Token 轮换后更新文件并重启 Node。公钥轮换仍按主项目的可信清单分发流程完成。Node 的 SQLite 数据与 AnyAuth PostgreSQL 是两个独立数据库。

## 验证与代码入口

```bash
npm test
```

Node 测试使用真实 ES256 验签，覆盖主体/受众/nonce/请求摘要等绑定篡改、未知公钥、过期授权、重复请求、会话归属和本地事务回滚。

从项目根目录可运行连接真实 Python 服务和 PostgreSQL 的浏览器联调（先在此目录完成 npm ci，并安装项目 Python 开发依赖及 Playwright Chromium）：

```bash
uv run pytest -q tests/integration/test_node_web_client.py
```

测试启动隔离的生产配置 AnyAuth 和 Node 进程，通过真实 HTTP 与真实签名检查批准、拒绝、取消、并发执行、CSRF、会话隔离及重启持久化；不会连接或修改你的生产服务。自动化测试中的设备证明由测试密钥签署；人工使用时由实际 Android App 签署。

| 文件 | 作用 |
| --- | --- |
| src/config.js | 读取地址、ID/Token，自动发现公钥及获准用户 |
| src/anyauth.js | HTTP 客户端、请求验签、消费和 Grant 验证 |
| src/app.js | 会话、CSRF、业务接口和执行流程 |
| src/store.js | SQLite 持久化、原子删除、唯一授权账本 |
| public/ | 浏览器页面，不含应用凭据或设备私钥 |

通用接入步骤见 [业务接入指南](../../docs/integration.md)，消息字段见 [协议文档](../../docs/protocol.md)。实现参考 [JOSE 官方验证接口](https://github.com/panva/jose/blob/main/docs/jwt/verify/functions/jwtVerify.md)、[Express 5 API](https://expressjs.com/en/5x/api/express/) 和 [Node SQLite API](https://nodejs.org/download/release/latest-v24.x/docs/api/sqlite.html)。
