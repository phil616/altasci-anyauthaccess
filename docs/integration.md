# AnyAuth 集成指南

本文面向希望将业务系统接入 AnyAuth 的开发者，按 HTTP、JSON 和 JWS 协议说明完整流程，不依赖特定编程语言或 SDK。使用现有 AnyAuth Android 客户端即可完成用户侧认证，业务系统负责发起请求、验证授权和执行操作。

AnyAuth 提供面向具体操作的认证与授权：用户在自己的手机上核对操作，经确认、系统锁屏凭据或强生物识别后，由设备签名提交决定。它适合文档发布、数据删除、交易确认等操作，也能作为业务系统自建登录流程的认证环节。当前未提供 OIDC、OAuth2、SAML、PAM 或 SSH 登录插件；只接受这些协议的现成软件需要另行开发适配层。

## 1. 组件与接入边界

| 组件 | 职责 |
| --- | --- |
| 业务页面或业务客户端 | 展示操作、匹配码与等待结果，通过自己的业务后端查询进度 |
| 业务后端 | 校验业务身份和权限，创建认证请求，消费并验签授权，执行绑定的业务操作 |
| AnyAuth 服务端 | 管理用户、应用和设备，签署请求，验证设备证明，签发一次性授权 |
| AnyAuth Android 客户端 | 验证请求签名，展示操作与参数，调用本机系统认证并签署用户决定 |
| AnyAuth Web 控制台 | 开户、设备绑定、应用权限配置和记录查询 |

业务后端仅通过 API 接入，不需要访问 AnyAuth 数据库。业务页面不持有应用 Token；Android 使用自己的设备凭据，不使用业务应用 Token。Web 控制台的登录会话也不能代替 Android 设备签名。

```mermaid
sequenceDiagram
    actor U as 用户
    participant W as 业务页面
    participant B as 业务后端
    participant A as AnyAuth 服务端
    participant D as AnyAuth Android 客户端
    U->>W: 发起业务操作
    W->>B: 提交操作意图
    B->>B: 校验权限，固定主体和操作参数
    B->>A: 创建认证请求
    A-->>B: 签名请求、摘要、匹配码
    B->>B: 验签并保存原始参数和请求
    B-->>W: 显示匹配码，等待手机认证
    D->>A: 前台轮询待处理请求
    A-->>D: 签名请求
    D->>D: 验签并展示操作
    U->>D: 核对并批准或拒绝
    D->>D: 批准时按要求进行认证，签署决定
    D->>A: 提交设备签名证明
    B->>A: 查询请求状态
    A-->>B: approved（用户批准后）
    B->>A: 消费授权
    A-->>B: grant_jws
    B->>B: 验签和绑定检查，记录唯一授权并执行业务
    B-->>W: 返回真实业务结果
```

`approved` 表示手机审批通过，`consumed` 表示 AnyAuth 已签发并消费授权。业务操作是否成功，应以业务系统自己的执行记录为准。

## 2. 接入前准备

### 2.1 确认服务地址

向部署管理员取得以下两个地址：

| 地址 | 示例 | 使用方 |
| --- | --- | --- |
| Web 控制台 | `https://anyauth.example.com` | 管理员和用户通过浏览器访问 |
| 后端 API origin | `https://anyauth-api.example.com` | 业务后端和 Android 客户端 |

API 地址应与部署的 `PUBLIC_URL` 一致，为最终可访问的 HTTPS origin，不带路径、查询参数或片段。反向代理必须完整转发 `/api/v1/`。业务后端和手机均需能够访问该地址，并正常验证 TLS 证书与主机名。

### 2.2 创建用户并绑定 Android 客户端

1. 管理员在 Web「用户管理」为目标用户开户，安全交付初始密码。用户首次登录后先修改初始密码。
2. 用户在 Web「认证设备」选择「绑定新设备」，重新验证账户密码，取得短期一次性绑定二维码，默认有效期五分钟。
3. 在 AnyAuth Android 客户端选择「扫描 Web 注册二维码」，核对账户、服务地址和主体，填写设备名称。也可导入或粘贴 Web 提供的完整绑定 JSON。
4. 如需密码级或生物级认证，先在 Android 系统设置中配置锁屏凭据、登记强生物识别，再在注册页选择对应能力。登记高等级密钥时需完成系统认证。
5. 确认注册后，客户端生成设备密钥并完成登记，Web 设备列表应出现该设备。

绑定信息含一次性注册令牌，应仅交给对应用户。业务系统不需要保存该令牌或自行生成设备签名。客户端操作与设备要求见 [Android 使用说明](../clients/android/README.md)。

### 2.3 创建接入应用

管理员在 Web「接入应用 → 接入新应用」设置应用名称、允许的用户、允许的 `action` 和每个操作的最低认证等级，保存创建时显示的 Client ID、Client Token 和到期时间。

例如，允许应用对指定用户发起 `documents.publish`，最低等级设为 `bio`。`action` 是双方约定的业务操作名称，AnyAuth 不会自行执行文档发布。应用权限和业务系统自身的资源权限都必须满足。

业务后端需要保存或建立以下配置：

| 配置 | 来源与用途 |
| --- | --- |
| API origin | 管理员提供，用于全部业务 API 调用 |
| `client_id` | 应用创建结果，用于检查请求与授权的应用归属 |
| `client_token` | 创建或轮换时一次性显示，作为业务 API 的 Bearer 凭据 |
| `issuer` 与可信公钥清单 | 经下节的可信初始化流程取得，用于验证服务端签名 |
| 业务用户与 `subject_id` 的映射 | 业务后端维护，确定应由哪个 AnyAuth 用户认证 |

`subject_id` 是用户主体 UUID，与用户名、设备 ID、应用 ID、Web 会话 ID 均不同。可以从授权用户发现结果的 `subjects[].id` 取得，再经账户关联流程保存到业务用户记录。对已有业务用户，应从当前业务身份读取映射，避免让浏览器任意指定审批主体。

### 2.4 发现应用配置并建立签名信任

业务后端携带应用 Token 调用：

```http
GET /api/v1/client HTTP/1.1
Host: anyauth-api.example.com
Authorization: Bearer <client_token>
Accept: application/json
```

成功返回 `200`，响应结构如下。尖括号内容为说明占位符，使用时替换为当前实例的真实值。

```json
{
  "client_id": "<应用 UUID>",
  "name": "文档服务",
  "expires_at": "<凭据到期时间，带时区的 ISO 8601>",
  "actions": ["documents.publish"],
  "action_requirements": {"documents.publish": "bio"},
  "authentication_levels": ["confirm", "password", "bio"],
  "subjects": [
    {
      "id": "<用户主体 UUID>",
      "username": "alice",
      "display_name": "Alice"
    }
  ],
  "trusted_keys": {
    "issuer": "<服务端签名 issuer>",
    "public_url": "https://anyauth-api.example.com",
    "keys": [
      {
        "kid": "<公钥指纹>",
        "public_key_pem": "<PEM 格式的 P-256 公钥>"
      }
    ]
  }
}
```

该接口仅返回当前应用获准且启用的用户，不返回 Token。`authentication_levels` 表示应用允许的方法所对应的等级，不代表某个用户的设备一定具备这些能力。`action_requirements` 中未配置的操作最低等级默认为 `confirm`。

首次使用自动发现时，信任从预先配置的 HTTPS 地址及证书校验建立：核对返回的 `client_id`、`public_url` 与配置相符，验证公钥指纹，再固定 `issuer` 和公钥集合用于后续验签。也可由管理员通过受控渠道交付 `keys-export` 导出的清单，其中包含 `issuer`、`public_url`、`keys`，并在本地预置。

公钥指纹计算规则为 `kid = Base64URL(SHA-256(SPKI DER 公钥字节))`，Base64URL 不带填充。公钥必须是 P-256 曲线。发现接口不构成后续自动换钥授权；收到未知 `kid` 时应停止认证并检查受控轮换配置，不能因一次验签失败就自动接受响应提供的新公钥。

## 3. 选择认证等级与操作参数

| `required_level` | 对应 `required_method` | 用户在 Android 上的行为 |
| --- | --- | --- |
| `confirm` | `approval` | 核对操作并点击确认 |
| `password` | `password` | 使用系统锁屏 PIN、密码或图案认证 |
| `bio` | `biometric` | 使用系统强生物识别认证，不允许密码回退 |

等级顺序为 `confirm < password < bio`。每次请求声明的等级必须满足应用对该 `action` 的最低要求，也必须具备相应的已登记设备能力。服务端不会自动把低等级请求升级为高等级请求。省略 `required_method` 时按等级推导；显式填写时必须与等级一致。本文示例明确填写三个策略字段，`required_assurance` 使用 `device_key`。

密码级验证的是 Android 锁屏凭据，与 AnyAuth Web 密码无关；密码和生物信息不会发给业务后端或 AnyAuth 服务端。默认部署信任已登记客户端执行本机系统认证，服务端验证设备签名及等级绑定；`device_key` 不表示硬件证明已经验证。可选硬件证明策略见 [认证等级](authentication-levels.md) 和 [安全边界](security.md)。

业务后端创建请求前，应固定所有影响授权的参数，例如租户、资源 ID、资源版本、金额、币种和收款方，写入 `context`。标题和描述应让用户能够理解具体操作；不应在这些字段中放入密码、Token 等秘密。

## 4. 创建请求并保存原始操作

以下示例使用文档发布操作，要求生物级认证。UUID、nonce、文档和租户均为格式示例，实际接入时应由业务后端生成或从可信业务数据读取。

```http
POST /api/v1/requests HTTP/1.1
Host: anyauth-api.example.com
Authorization: Bearer <client_token>
Content-Type: application/json
Accept: application/json

{
  "subject_id": "63836f66-420e-4a45-85ae-03ec06531613",
  "action": "documents.publish",
  "required_level": "bio",
  "required_method": "biometric",
  "required_assurance": "device_key",
  "title": "发布项目文档",
  "description": "请核对文档、版本和业务页面上的匹配码后确认",
  "context": {
    "tenant_id": "tenant-8",
    "document_id": "doc-42",
    "revision": 7
  },
  "client_nonce": "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefg",
  "expires_in": 120
}
```

| 字段 | 规则 |
| --- | --- |
| `subject_id` | 必填，应用获准使用的用户主体 UUID |
| `action` | 必填，1–100 字符，必须属于应用允许的操作 |
| `title` / `description` | 标题必填且为 1–200 字符；描述可省略，最长 2000 字符 |
| `required_level` | `confirm`、`password` 或 `bio`，也支持别名 `req`；建议统一使用正式字段名 |
| `required_method` / `required_assurance` | 使用上表对应方法及 `device_key` |
| `context` | JSON 对象；服务端按自身 JSON 序列化计算的 UTF-8 大小不得超过 16384 字节，建议预留余量 |
| `client_nonce` | 必填，每次新请求生成 32 字节密码学随机数，再作无填充 Base64URL 编码，恰好 43 字符，匹配 `[A-Za-z0-9_-]{43}` |
| `expires_in` | 1–300 秒，默认 120 秒；服务端可按部署上限缩短 |

不要复用示例中的 nonce，也不要把 nonce 当作可重试创建的幂等键；同一应用重复使用会被拒绝。请求模型拒绝未声明字段，创建时无需在 JSON 中填写 `client_id`，服务端由 Bearer Token 确定应用。

成功返回 `201`：

```json
{
  "request_id": "<请求 UUID>",
  "status": "pending",
  "request_jws": "<完整的请求 JWS 字符串>",
  "request_hash": "<请求 JWS 的 SHA-256 摘要>",
  "binding_code": "042731",
  "expires_in": 120
}
```

后端必须先按第 7 节验证 `request_jws`，将签名载荷与自己发送的原始参数逐项核对，再保存以下记录：

- 业务操作 ID、业务用户、租户和发起会话的关联关系。
- 完整原始请求参数，包含 nonce、认证策略和 `context`。
- `request_id`、原始 `request_jws`、`request_hash`、经签名核对的匹配码和到期时间。
- 后续处理状态及业务执行回执。

`request_hash = Base64URL(SHA-256(完整 request_jws 的原始字节))`，不带填充。JWS 为 ASCII 字符串，使用 UTF-8 编码得到相同字节；不要先解码载荷再重新序列化计算摘要。

前端只需取得请求 ID、匹配码、到期时间和业务展示信息。后续从业务数据库恢复原始请求，不能使用浏览器回传的 `context`、nonce 或完整授权记录作为执行依据。

## 5. 用户通过 AnyAuth 客户端认证

1. 业务页面显示「等待 AnyAuth 认证」、操作摘要、六位匹配码和剩余时间，提示用户打开已绑定的 Android 客户端。匹配码按字符串显示，保留前导零。
2. Android 客户端在前台每五秒查询待处理请求，验证服务端签名、主体、有效期和策略后展示操作。当前没有后台推送或常驻轮询。
3. 用户核对应用名称、操作、业务参数和两端匹配码。匹配码用于人工核对，不是口令，业务系统不应仅凭匹配码完成认证。
4. 用户点击批准并确认提交；客户端按请求等级执行本机认证，用对应登记密钥签署决定。用户也可以拒绝，拒绝可使用确认级密钥。
5. 服务端验证设备证明并更新状态。取消系统弹窗或认证失败不会产生批准证明，业务端继续按实际请求状态处理。

无需在业务页面增加手机 PIN、Web 密码或生物信息输入框。Android 的「保护认证器」启动解锁与本次操作的认证等级独立，不能代替请求要求的系统认证。

## 6. 查询、取消与消费授权

以下接口均由业务后端携带同一个应用 Bearer Token 调用：

| 用途 | 方法与路径 | 成功响应 |
| --- | --- | --- |
| 查询 | `GET /api/v1/requests/{request_id}` | `200`，包含 `request_id`、`status`、`request_hash`、`required_level` |
| 取消 | `POST /api/v1/requests/{request_id}/cancel` | `200`，包含 `request_id`、`status: cancelled`；无请求体，仅允许取消 `pending` |
| 消费 | `POST /api/v1/requests/{request_id}/consume` | `200`，包含 `request_id`、`status: consumed`、`grant_jws` |

业务页面查询自己的业务后端，由后端检查会话及请求归属，再查询 AnyAuth。建议每五秒查询一次，结合部署限流设置调整，并在请求结束或到期后停止。

| `status` | 业务侧处理 |
| --- | --- |
| `pending` | 继续等待用户处理 |
| `approved` | 发起一次授权消费，消费成功并验签后才能执行业务 |
| `denied` | 用户已拒绝，结束当前流程 |
| `cancelled` | 业务侧已取消，结束当前流程 |
| `expired` | 请求已到期，如仍需操作则重新发起认证 |
| `consumed` | 查业务执行账本返回已有结果；结果未知时进入核查流程 |

`pending` 可转为 `approved`、`denied`、`cancelled` 或 `expired`；`approved` 可转为 `consumed` 或 `expired`。已批准请求不能再通过取消接口撤回，取消也不撤销已执行的业务。

消费前，从本地保存记录重新验证原始签名请求和全部业务绑定，检查当前业务身份、权限及资源状态。通过本地锁或原子状态更新，避免多个工作进程同时消费同一个业务操作。

```http
POST /api/v1/requests/<request_id>/consume HTTP/1.1
Host: anyauth-api.example.com
Authorization: Bearer <client_token>
Content-Type: application/json
Accept: application/json

{
  "request_hash": "<本地保存的原请求摘要>",
  "client_nonce": "<本地保存的原请求 nonce>"
}
```

```json
{
  "request_id": "<请求 UUID>",
  "status": "consumed",
  "grant_jws": "<服务端签名的一次性授权 JWS>"
}
```

服务端消费时还会检查用户、应用权限、批准设备及密钥是否有效，以及设备凭据是否到期。审批后修改权限、提高最低等级或撤销设备，都可能导致消费失败，应停止执行并按新条件重新认证。

消费只成功一次，重复调用不会重新返回同一份 Grant。Grant 默认有效期为 30 秒，部署配置最大 60 秒，且不得超过原请求期限；收到后立即验证和处理。

## 7. 验证 JWS 与业务绑定

请求和 Grant 均采用 JWS Compact Serialization，即三个以句点分隔的 Base64URL 段。使用支持 ES256 的标准 JOSE 验签实现；ES256 签名段使用 64 字节的 `R || S`，不是 ASN.1 DER 签名。仅解码 JSON 不构成验签。

### 7.1 通用检查

1. 只允许 `ES256`，根据头部 `kid` 在已固定的可信公钥集合中选钥并验证签名。拒绝未知 `kid`，拒绝 `jku`、`jwk`、`x5u`、`crit` 头部。
2. 精确核对载荷 `iss` 与固定 `issuer`。消息业务类型在**载荷的 `typ` 字段**中，不能用 JWS 头部 `typ` 替代。
3. `iat`、`exp` 必须为整数 Unix 秒，`exp > iat`，当前时间严格小于 `exp`；如存在 `nbf`，其值也必须为整数且当前时间已达到该值。通用协议允许 `iat` 最多领先当前时间五秒，`exp` 和 `nbf` 不增加宽限。
4. 所有必需的绑定字段都必须存在、类型正确且匹配。任何校验失败均停止当前执行。

业务后端、AnyAuth 服务端和手机应保持时间同步。

### 7.2 创建响应和本地保存请求

`request_jws` 的载荷必须满足以下条件：

| 检查项 | 预期值 |
| --- | --- |
| `typ` | `3a.request.v1` |
| `client_id` | 本地配置的应用 ID |
| `request_id` | 创建响应中的请求 ID，并符合 UUID 格式 |
| `subject_id`、`action` | 业务后端原始请求中的目标用户与操作 |
| `title`、`description`、`context` | 与原始请求逐项一致 |
| `required_level`、`required_method`、`required_assurance` | 与原始认证策略一致 |
| `client_nonce` | 原始随机挑战 |
| `binding_code` | 与响应匹配，为六位数字字符串 |
| `exp - iat` | 不超过原始请求的 `expires_in` |
| 本地重新计算的 JWS 摘要 | 与响应 `request_hash` 一致 |

应按 JSON 值和类型比较 `context`，对象键顺序不影响相等，数组顺序有意义。金额等精确值可约定为十进制字符串或最小单位整数，避免不同实现的数字精度差异。不要对未约定的“规范化 JSON”计算请求摘要；摘要始终针对原始 JWS 字符串。

消费和执行前还要检查保存记录未被替换：重新验签，核对摘要、应用、原始业务参数与期限。Grant 不重复携带完整 `context`，而是通过 `request_hash` 绑定包含这些参数的原请求。

### 7.3 授权 Grant

对 `grant_jws` 完成通用验签后，再逐项验证：

| Grant 字段 | 预期值 |
| --- | --- |
| `typ` | `3a.grant.v1` |
| `aud` | 本地应用 `client_id`，精确匹配单一字符串 |
| `sub` | 原始 `subject_id` |
| `request_id`、`request_hash` | 本地保存并验证的原请求 ID 和摘要 |
| `client_nonce`、`action` | 原始 nonce 和操作 |
| `method`、`assurance` | 原始 `required_method`、`required_assurance` |
| `auth_level` | 原始 `required_level`，与本次请求精确匹配 |
| `jti`、`device_id` | 合法 UUID；`jti` 是本次授权的唯一 ID |
| `iat` | 不早于原请求 `iat`；业务执行时还应拒绝晚于当前时间的 Grant |
| `exp` | 不晚于原请求 `exp`，且 `exp - iat` 不超过 60 秒 |

应用最低等级用于决定能否创建和消费请求；Grant 则必须匹配该次请求实际选择的等级。不能仅因某个字段声称等级更高就忽略原始绑定。

## 8. 在业务系统中安全执行

验签通过后，使用本地保存的原始 `context` 执行操作，重新检查业务权限、租户归属、资源版本和可执行状态。例如发布 `doc-42` 的第 7 版时，应通过条件更新保证它仍属于 `tenant-8`、版本仍为 7、状态仍允许发布。资源变化后应结束本次执行，重新获取用户认证。

业务数据库应维护授权执行账本，至少保存 `jti`、`request_id`、业务操作 ID、主体、动作、执行状态和结果。为 `jti` 和 `request_id` 分别设置唯一约束；对接多个 AnyAuth 实例时，将可信实例身份纳入唯一约束范围。

同一业务事务内完成：

1. 插入唯一授权使用记录，阻止重复执行。
2. 按已绑定参数和当前资源条件执行业务写入。
3. 保存执行回执并提交事务。

重复页面请求应读取既有回执。对支付、邮件、远程命令等外部副作用，在本地事务中写入待执行事件（outbox），由执行器携带业务幂等键处理。

AnyAuth 的授权消费与业务库事务相互独立。消费成功后，网络中断、响应丢失、进程退出或业务事务回滚，可能造成授权已消费而业务未完成；远端消费不能随本地事务回滚。

出现这种不确定结果时，先查业务账本和外部系统回执；已有结果则返回该结果，未完成或无法确认则停止自动执行，核查后重新发起认证。不要把 `consumed` 解释为业务成功，不要盲目重试消费或外部操作。当前没有通过状态接口重新取回 Grant 的能力，也不承诺跨系统恰好执行一次。

## 9. 将 AnyAuth 接入业务登录

业务系统可以约定 `session.login` 操作，并复用同一认证链路：

1. 建立短期登录尝试，绑定目标账户、对应 `subject_id`、浏览器的预登录会话和随机挑战。目标账户映射由服务端确定。
2. 将登录尝试 ID 等信息放入签名 `context`，选择适当等级并创建请求。
3. 仅允许发起该尝试的会话查询、取消和完成登录，等待对应 Android 批准。
4. 消费并完整验签后，原子标记该登录尝试已使用，由业务系统签发自己的登录会话并轮换会话标识。

AnyAuth 不会为业务网站直接设置登录 Cookie。账户识别、登录防滥用、账号枚举防护、会话管理和后续资源权限仍由业务系统实现。对已经登录的用户，可只在敏感操作前增加认证步骤。

## 10. 错误、轮换与联调验收

失败响应通常包含 `error.code` 和 `error.message`；按稳定错误码处理，避免匹配提示文本。记录响应头 `X-Request-ID` 便于排查，该值是 HTTP 跟踪 ID，与业务认证请求的 `request_id` 不同。

| 现象或错误 | 建议处理 |
| --- | --- |
| `401` | 检查是否使用有效应用 Token，是否已到期或被轮换；设备 Token 和 Web Cookie 不能调用业务接口 |
| `403` / `FORBIDDEN` | 检查应用启用状态、授权主体、action、方法和权限变化 |
| `AUTH_LEVEL_TOO_LOW` | 请求等级低于当前应用策略，按新策略重新创建请求 |
| `METHOD_UNAVAILABLE` | 检查用户是否存在有效设备，且已登记请求所需等级的密钥；也检查设备凭据期限 |
| `404` | 检查主体、请求 ID 及当前应用归属，勿通过其他应用查询请求 |
| `409` / `INVALID_NONCE` | nonce 已使用，不要按同一 nonce 自动重发创建请求 |
| `409` / `GRANT_ALREADY_CONSUMED` / `REQUEST_ALREADY_PROCESSED` | 请求已处理，核查业务账本和当前状态，避免重复执行 |
| `410` / `REQUEST_EXPIRED` | 请求到期，重新发起认证 |
| `429` | 有 `Retry-After` 时遵循其值，降低查询频率，检查限流和待处理请求上限 |
| `503`、超时、断网 | 安全读取可有限退避重试；修改操作可能已成功，先核查状态和本地记录 |
| 手机没有显示请求 | 检查用户映射、设备等级、网络及凭据，打开客户端切到前台 |
| 收到 HTML 或重定向 | 检查是否误用了 Web 地址、反代路径或额外登录网关；使用最终 API origin |
| 签名、issuer、kid 或绑定不匹配 | 停止执行，核查实例配置、可信公钥和轮换状态 |

创建、注册、提交证明、消费和凭据轮换都是改变状态的操作，不应配置通用的自动重试。创建请求没有幂等返回或按 nonce 查询的接口；创建结果不明时应核查记录，避免循环生成重复认证请求。

应用 Token 到期前由管理员在 Web 轮换，安全更新业务后端配置；旧 Token 会立即失效。公钥轮换应先把新公钥加入可信清单并分发给业务后端和 Android，再切换服务端签名密钥，待旧消息到期且客户端完成迁移后移除旧公钥。设备凭据由 Android 设置页轮换；丢失设备应在 Web 撤销，清理手机本地配置不会自动撤销服务端记录。完整流程见 [协议](protocol.md) 和 [部署运维](deployment.md)。

上线前至少完成以下验收：

- 目标用户绑定设备后，三种已启用等级均能完成创建、手机认证、消费、验签和真实业务执行。
- 拒绝、取消、到期、系统认证失败时均不执行业务。
- 替换主体、资源、版本、nonce、摘要、认证等级或签名后，流程被拒绝。
- 跨用户、跨会话查询或执行被阻止，并发和重复点击只产生一次业务结果。
- 撤销设备、禁用用户、调整应用权限和轮换 Token 后，旧条件下的操作被阻止。
- 消费响应丢失或业务写入失败时进入核查流程，能够根据本地账本区分已执行与未确认结果。

精确接口定义见 [OpenAPI 契约](openapi.json)，生产实例默认关闭在线接口文档。协议细节和信任边界分别见 [协议文档](protocol.md)、[安全边界](security.md)。
