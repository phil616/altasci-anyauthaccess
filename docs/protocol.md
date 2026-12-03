# 协议和业务事务接入

首次接入从 [业务接入指南](integration.md) 开始；可运行的 Node.js 测试程序见 [Node Web 客户端](../examples/node-web-client/README.md)。

协议消息均使用 ES256/P-256，拒绝算法替换、远程公钥地址和不支持的 critical header。服务端签名带 `kid = base64url(SHA256(SPKI DER))`，客户端固定 `issuer` 和公钥清单。`typ` 位于签名 payload 中：注册 `3a.enrollment.v1`、请求 `3a.request.v1`、证明 `3a.proof.v1`、授权 `3a.grant.v1`、设备凭据轮换 `3a.credential.v1`。

1. 管理员创建启用的主体和最小权限业务客户端，再为主体创建短期一次性注册令牌。服务端只存令牌摘要。
2. Android 向 `/api/v1/enrollment/challenge` 获取 challenge，生成新的 Keystore P-256 密钥，签署注册 ID、主体、challenge、`approval` capability、公钥指纹，提交 `/api/v1/enrollment/complete`。服务端原子消费注册令牌、保存公钥并返回随机设备凭据及期限。不得从未验证来源复制公钥清单。
3. 业务端向 `/api/v1/requests` 提交主体、action、title、description、context、`approval`、`device_key` 和随机 nonce。服务端验证应用权限及可用设备，再签署这些字段、应用/主体名称、challenge、六位匹配码、iat/exp。
4. Android 在 `/api/v1/device/requests` 和单请求详情接口取得 JWS；验证签名、消息类型、issuer、主体、摘要、有效期和策略后显示。匹配码供用户与业务页面核对，不是口令。
5. 批准或拒绝均向 `/api/v1/device/requests/{id}/proof` 发送真实设备签名，绑定 request_id/hash、subject_id、key_id、challenge、client_nonce、method、assurance、decision、issuer/device、audience/server、iat/exp。服务端验证登记的密钥用途和签名等级绑定；默认信任登记客户端执行本机系统认证，可显式开启离线硬件证明校验。
6. 业务客户端查询状态后调用 `/api/v1/requests/{id}/consume`。服务端再次检查应用/主体权限、设备/密钥吊销和凭据期限；原子生成单一 Grant 并改为 consumed。Grant 包含绑定信息、jti、device_id、iat/exp。默认有效期 30 秒且不超出原请求期限。
7. SDK 验证已保存的原始请求、签名和全部上下文绑定，再验证 Grant。禁止把 `approved` 状态本身当作业务授权，禁止消费失败后执行操作。

设备凭据默认 30 天，通过 `/api/v1/device/token/rotate` 用当前 bearer 和登记密钥签名共同轮换，旧 bearer 立即失效。客户端凭据由管理员 CLI 轮换。所有令牌只在生成时明文返回，数据库仅存摘要。默认请求 120 秒，最大 300 秒；注册令牌默认 300 秒，最大 600 秒。iat 允许最多 5 秒前向时钟差，exp 和 nbf 不增加宽限；保持 NTP 同步，严重时钟偏差应修复设备时间。

## Web 与 Android 的绑定信息

Web `/web/api/enrollments` 的完整绑定文档使用 `type: anyauth.enrollment.v1`，包含 `server_url`、`issuer`、`trusted_keys`（对象，包含 issuer/public_url/keys）、`subject_id`、`enrollment_id`、`enrollment_token`、`expires_at`（带时区 ISO 8601）和 `username`。Android 也接受原有缺少 type 的完整文档及 Unix 秒格式过期时间。

`server_url` 和可信公钥清单中的 `public_url` 始终使用后端 API origin（例如 `https://anyauth-api.example.com`），不使用独立前端域名。同一份绑定文档用于二维码与 JSON 文件；API 额外返回 `qr_code` PNG data URI 和可选 `qr_error`，下载时排除这两个显示字段。二维码编码 UTF-8/ECI，Android 本地解码后执行与文件导入相同的校验。扫码不修改注册协议，也不消费令牌；用户确认后获取 challenge，并核对其中的主体和注册 ID，再提交设备持有证明。QRCode 超出单码容量时仍可导入完整 JSON。

## 业务执行

SDK `create()` 的返回值含 `original`、签名请求和摘要。持久化到业务数据库，关联当前已认证业务会话；业务用户不能替换这个对象。context 应包含租户、资源、版本、数量、收款对象等所有与授权有关的字段，避免签署一个资源却执行另一个资源。

业务库先用自己的迁移创建 `anyauth.sdk.transactions.metadata` 对应账本表。示意接入：

```python
from anyauth.sdk.transactions import consume_and_apply

def apply_publish(connection, context):
    # 在此重新验证业务主体权限、资源当前版本，并以绑定参数进行条件更新。
    result = connection.execute(
        publish_statement,
        {"document_id": context["document_id"], "revision": context["revision"]},
    )
    if result.rowcount != 1:
        raise RuntimeError("资源版本已改变，需要重新审批")
    return {"published": True}

with business_engine.begin() as connection:
    result = consume_and_apply(sdk, saved, connection, apply_publish)
```

`consume_and_apply` 真实消费并验签，在调用者的同一业务数据库事务写入唯一 jti/request_id 账本和业务写入。业务异常会一起回滚。不要把建账本表放在每次请求路径，也不要在回调中直接执行支付、发邮件或 SSH 等外部副作用；写事务 outbox，由具备幂等键的执行器处理。

授权服务和业务库不是分布式原子事务：消费成功但响应丢失、Grant 到期、业务事务回滚，均可能使授权已消费但业务未完成。默认失败关闭，重新授权；不自动重放业务操作，不承诺跨系统 exactly-once。可查询业务账本确认已执行的业务，但不能把服务器 consumed 状态解释为业务已完成。

## 接口契约

业务应用可携带 Bearer Token 调用 `GET /api/v1/client`，获取自己的 client_id、名称、期限、actions、获准且启用的用户列表及 trusted_keys（issuer/public_url/keys）。接口不返回 Token、设备凭据或未授权用户。Node 示例用此接口自动配置，首次信任通过配置服务地址的 HTTPS 建立，之后验证固定公钥签名；也保留手工可信清单模式。

完整接口见 [openapi.json](openapi.json)，生产实例关闭在线 OpenAPI、Swagger 和 ReDoc。所有业务与设备接口使用 `Authorization: Bearer ...`，管理 CLI 不提供网络管理接口。错误返回稳定 code，验证错误不回显输入，过期凭据为 401，撤销/权限错误为 403，冲突为 409，限流为 429，存储不可用为 503。调用者只对安全读取做有界退避；创建、注册、证明、消费和轮换不得盲目重试。

## 公钥轮换

先把新公钥加入可信清单并分别分发给全部 Android 与 SDK；确认更新后切换服务端私钥/匹配公钥，旧公钥放入 `VERIFICATION_KEYS_DIR`。保留到所有旧请求、Grant 均过期且客户端已迁移，再移除旧 pin。最多 16 个 pin。服务端不提供未经旧身份验证的自动换钥信任；密钥泄漏时需停服/吊销、带外分发新信任并使客户端移除旧 pin。单独添加新 pin 不能撤销已泄漏旧私钥。
