# 三级操作认证

应用按操作配置最低等级，业务后端为每次请求声明 `required_level`（别名 `req`）。例如 `note.delete req bio` 表示删除笔记必须进行生物级认证。配置入口为 Web 的“接入应用 → 权限”，每个 action 单独选择最低等级。

| 等级 | 请求值 | 签名方法 | Android 行为 |
| --- | --- | --- | --- |
| 确认级 | `confirm` | `approval` | 核对操作后点击确认 |
| 密码级 | `password` | `password` | Android 系统验证锁屏 PIN、密码或图案 |
| 生物级 | `bio` | `biometric` | Android 系统强生物识别，不允许密码回退 |

等级顺序为 confirm < password < bio。系统锁屏凭据与 AnyAuth Web 账户密码独立，密码和生物数据均不发送到服务端。强生物识别可以是符合 Android BIOMETRIC_STRONG 的指纹或人脸；具体模态由系统与设备决定，不声称所有设备都支持指纹。

## 配置与调用

先创建用户、在 Android 绑定支持相应等级的设备，然后创建业务应用：

```bash
uv run --env-file .env anyauth --output var/client.json client-create \
  --name notes --subject alice --action note.delete --require note.delete=bio
```

也可以在 Web 为已有应用添加 `note.delete` 并选择最低“生物级”。业务后端使用 SDK：

```python
saved = sdk.create(
    subject_id, "note.delete", title="删除笔记", req="bio",
    context={"note_id": note_id, "revision": revision},
)
# 保存 saved；等待 Android 批准后消费并验签，再执行绑定的操作。
result = sdk.consume(saved)
grant = sdk.verify_grant(result["grant_jws"], saved)
assert grant["auth_level"] == "bio"
```

HTTP 请求包含 `required_level: "bio"`、`required_method: "biometric"`、`required_assurance: "device_key"`。省略 method 时服务端按等级推导；显式 method 不匹配会拒绝。老的确认级请求继续兼容。Node 示例仍只需服务 URL、Client ID 与 Token，自动读取应用策略，页面可选择不低于最低要求的等级。

服务端签署请求的等级，Android 验签后选择对应密钥；设备证明与 Grant 均绑定 `auth_level`。只有点击批准才会触发高等级系统认证；拒绝请求可使用确认密钥。取消或系统认证失败不会生成批准证明。没有相应密钥的设备不会收到可处理的高等级请求。

## Android 登记与硬件证明

绑定前先在系统设置启用锁屏凭据和强生物识别，再在注册页勾选所需等级。注册每个高等级密钥时也需要系统认证。三种能力使用独立 P-256 密钥，密码/生物密钥要求每次签名获得系统授权，不能复用一次解锁来批准之后的请求。生物登记改变后，生物密钥可能失效，需要撤销原登记并重新绑定。

默认生产策略信任已登记 Android 客户端执行系统认证，服务端验证注册持有证明、一次性挑战、公钥、操作签名和等级绑定。Android 不申请硬件证明链、不设置 attestation challenge，因此不会因应用申请证明而依赖远程证明密钥池；没有 Google Play 服务也可使用三个等级。服务端如实记录 `verified=false, policy=device_signature`，不将本地模式标成硬件已验证。

管理员可显式设置 `ANDROID_REQUIRE_KEY_ATTESTATION=true`，要求硬件证明。此时服务端在本地验证证明链、公钥、注册挑战、可信根、TEE/StrongBox、安全启动、独占认证类型和每次操作授权；不联网、不检查证书吊销。根证书由随包静态文件或 `ANDROID_ATTESTATION_ROOTS_DIR` 提供。手机必须已有可用证明材料；该可选模式不承诺缺少远程证明密钥时仍可登记。切换到严格模式后，已登记但未经硬件证明的高等级密钥会被拒绝，需要重新注册。

已删除吊销快照、镜像、更新器和 24 小时有效期逻辑。旧 `ANDROID_ATTESTATION_REVOCATION_FILE`、`ANDROID_ATTESTATION_REVOCATION_URL` 和 `ALLOW_UNATTESTED_AUTH_KEYS` 环境变量不再生效。AnyAuth 自身的设备禁用、用户禁用、密钥撤销、Token 到期和操作有效期检查仍然执行，和外部证书吊销无关。

## 初始化与策略调整

初始数据库基线 `initial` 已包含操作最低等级、请求等级和密钥证明字段，首次启动一次性建齐，无需额外升级。用户和应用由管理员明确创建，不生成默认账户或演示数据。需要密码级或生物级时，在支持的 Android 上登记对应能力；已有登记未包含该能力时需重新绑定。提高操作最低等级会阻止尚未批准或尚未消费的低等级请求，业务端应重新发起认证。

实现与测试依据：[Android 生物认证](https://developer.android.com/identity/sign-in/biometric-auth)、[Android 密钥证明](https://developer.android.com/privacy-and-security/security-key-attestation)、[Keymaster 证明格式](https://source.android.com/docs/security/features/keystore/attestation)。模拟器结果不替代真机 TEE/StrongBox、指纹与企业网络验收。
