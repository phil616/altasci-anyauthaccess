# 架构

```mermaid
flowchart LR
  W[业务页面] <--> B[业务后端 / SDK]
  B <-->|HTTPS JSON / JWS| A[AnyAuth 服务端]
  D[个人 Android] <-->|HTTPS / 设备签名| A
  C[独立 Web / anyauth.example.com] <-->|HTTPS / CORS / Cookie| A
  A --> P[(PostgreSQL)]
  B --> Q[(业务数据库)]
```

服务端以 FastAPI 提供 API，公开地址为 `https://anyauth-api.example.com`；Docker 镜像不包含前端、Node 或 Web 静态资源。Web 控制台独立构建并部署到 `https://anyauth.example.com`，通过明确的 CORS 来源白名单和携带 Cookie 的 HTTPS 请求访问后端。Android 与业务后端各自连接服务端，不直接相连。认证客户端在前台轮询，无系统推送或 webhook。

- Subject 是用户主体，WebAccount 是其管理/登录账户。
- AccessClient 是获准为指定用户和操作创建请求的业务应用，使用自己的 ID/Token。
- Device 归属一个 Subject，每个设备有独立 Token 与 Keystore 密钥。一个用户可绑定多个设备；当前 Android 应用实例保存一份登记。
- AuthorizationRequest 绑定应用、用户、操作、参数、nonce、等级和期限。
- AuthenticationProof 是设备对具体请求的签名。AuthorizationGrant 是业务后端消费取得的短期授权。

业务用户与 Subject UUID 的映射由业务后端控制。设备凭据只能读取本用户请求，应用凭据只能管理自己的请求。多个设备不构成联合审批，第一次有效决定生效。当前没有组织/租户管理层。

业务后端先验证自己的用户和资源权限，再创建请求，持久化原始业务参数；批准后消费并验签，在自己的业务库记录唯一授权与执行结果。两个数据库没有分布式原子事务。AnyAuth 不执行业务 SQL、支付或 SSH 命令。

默认策略信任登记客户端执行本机系统认证，服务端不宣称仅凭签名可以远程验证硬件或系统状态。完整假设见 [安全边界](security.md)，调用细节见 [接入指南](integration.md)。
