# 安全边界

AnyAuth 验证应用/设备凭据、用户与请求归属、设备签名、等级、参数摘要、随机挑战和有效期。业务应用需再验服务端请求与 Grant 签名，并维护本地唯一执行记录。生产关闭模拟认证。

默认 `ANDROID_REQUIRE_KEY_ATTESTATION=false`，信任登记的 Android 客户端正确执行本机系统认证。系统 PIN、密码和生物信息不发送到服务器；私钥保存在 Keystore。服务端记录硬件证明未验证，不承诺检测被控制的客户端、系统或已泄露的设备密钥。显式严格模式仅离线验证硬件证明链，不查询外部证书吊销。管理员撤销设备、禁用账户、撤销应用与凭据到期仍生效。

API 服务端不强制回源 scheme，允许 TLS 反代后的 HTTP；公开地址、Android Release 和默认业务 SDK 使用 HTTPS。配置明确的 Host 和代理信任范围。应用 Token 不进入浏览器或手机，设备 Token 不交给业务系统。私钥、数据库凭据、APK 签名密钥不进入源码、镜像或公共产物。

Web 前端独立托管，后端通过 `WEB_ORIGINS` 精确匹配来源，允许携带凭据的 CORS 请求；不使用通配符。Web 使用服务端会话、Origin 校验、会话绑定 CSRF Token 与权限隔离。生产 Cookie 为 API 主机限定的 `__Host-anyauth_session`，带 Secure、HttpOnly、SameSite=Strict、Path=/，不设置 Domain。指定的两个 HTTPS 域名属于同一站点；无需将 Cookie 扩大到父域或改为 SameSite=None。CORS 不代替 CSRF 或业务权限校验。管理员开户，不提供匿名注册。系统不创建默认账户、业务客户端、业务授权或演示数据。

数据库启动默认补齐版本，不审计运行账户角色或表权限；审计表能否只追加取决于部署方的实际授权。数据库最小权限是可选部署策略，不能把应用日志称为独立不可篡改审计。

授权消费与业务写入不是分布式事务。响应丢失或本地失败时需核对执行账本；外部副作用使用业务幂等键或 outbox，不宣称跨系统 exactly-once。

应用运行不依赖 Google 服务。APK 安装仍受目标系统和分发渠道规则影响。Release 签名、备份恢复、容量、物理手机兼容性和第三方安全审计应以实际部署验收为准。发现漏洞请先通过仓库维护者的私有联系方式报告，不在公开 issue 附带生产凭据。

独立前端托管方负责 HTTPS、SPA 路由回退和响应安全头，示例见 [Nginx 配置](../deploy/frontend.nginx.conf)。CSP 的 connect-src 仅允许后端 API；脚本限制为本站，MUI/Emotion 的浏览器动态样式需要 style-src 允许内联样式。后端响应使用 API 专用的 default-src none 策略，不再给 HTML 注入 CSP nonce。
