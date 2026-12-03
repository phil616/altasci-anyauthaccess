package com.altasci.aaa.authenticator.data

import com.altasci.aaa.authenticator.crypto.DeviceKeys
import com.altasci.aaa.authenticator.crypto.Jws
import com.altasci.aaa.authenticator.crypto.SystemAuthentication
import com.altasci.aaa.authenticator.model.DeviceInfo
import com.altasci.aaa.authenticator.model.EnrollmentForm
import com.altasci.aaa.authenticator.model.VerifiedRequest
import java.security.PublicKey
import java.util.UUID
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject

interface AuthRepository {
    suspend fun device(): DeviceInfo?

    suspend fun enroll(form: EnrollmentForm, enrollmentToken: String): DeviceInfo

    suspend fun pending(): List<VerifiedRequest>

    suspend fun decide(request: VerifiedRequest, decision: String)

    suspend fun rotateToken(): DeviceInfo

    suspend fun updateTrustedKeys(manifest: String)

    suspend fun health(origin: String): String

    suspend fun clearLocal()
}

class HttpAuthRepository(
    private val store: DeviceStore,
    private val keys: DeviceKeys = DeviceKeys(),
    private val api: ApiClient = ApiClient(),
) : AuthRepository {
    private val mutex = Mutex()

    override suspend fun device(): DeviceInfo? =
        withContext(Dispatchers.IO) { mutex.withLock { store.load()?.info() } }

    private fun trustedKeys(
        manifest: String,
        issuer: String,
        origin: String,
    ): Map<String, PublicKey> {
        return TrustedKeys.parse(manifest, issuer, origin)
    }

    override suspend fun enroll(form: EnrollmentForm, enrollmentToken: String): DeviceInfo =
        withContext(Dispatchers.IO) {
            mutex.withLock {
                check(store.load() == null) { "本机已有已注册设备，请先由管理员撤销旧设备" }
                api.validateOrigin(form.serverUrl)
                require(enrollmentToken.matches(Regex("[A-Za-z0-9_-]{43}"))) { "注册令牌格式无效" }
                require(form.issuer.isNotBlank() && form.name.length in 1..200)
                trustedKeys(form.trustedKeys, form.issuer, form.serverUrl)
                val challenge =
                    api.request(
                        form.serverUrl,
                        "/api/v1/enrollment/challenge",
                        "POST",
                        body = JSONObject().put("enrollment_token", enrollmentToken),
                    )
                require(challenge.getLong("expires_at") > System.currentTimeMillis() / 1000) {
                    "注册令牌已过期"
                }
                UUID.fromString(challenge.getString("enrollment_id"))
                UUID.fromString(challenge.getString("subject_id"))
                require(
                    form.subjectId == null || form.subjectId == challenge.getString("subject_id")
                ) {
                    "注册主体与 Web 绑定信息不匹配，请重新生成绑定信息"
                }
                require(
                    form.enrollmentId == null ||
                        form.enrollmentId == challenge.getString("enrollment_id")
                ) {
                    "注册令牌与 Web 绑定信息不匹配，请重新生成绑定信息"
                }
                val available = SystemAuthentication.availableLevels()
                val requested = form.enabledLevels ?: available
                require("confirm" in requested && requested.all { it in available }) {
                    "请选择设备已启用的认证等级，确认级必须保留"
                }
                val advertised = challenge.optJSONArray("authentication_levels")
                val supported =
                    if (advertised == null) listOf("confirm")
                    else (0 until advertised.length()).map { advertised.getString(it) }
                require(requested.all { it in supported }) { "服务端尚未支持所选认证等级，请更新服务端后重新绑定" }
                val created = linkedMapOf<String, String>()
                try {
                    val submitted = JSONArray()
                    for (level in requested) {
                        val capability =
                            when (level) {
                                "password" -> "password"
                                "bio" -> "biometric"
                                else -> "approval"
                            }
                        val attest = challenge.optBoolean("attestation_required", false)
                        val keyChallenge =
                            if (level == "confirm" || !attest) null
                            else
                                ("anyauth.enrollment.v2:" +
                                        challenge.getString("enrollment_id") +
                                        ":" +
                                        challenge.getString("challenge") +
                                        ":" +
                                        capability)
                                    .toByteArray(Charsets.UTF_8)
                        val alias = keys.create(level, keyChallenge)
                        created[capability] = alias
                        val publicKey = keys.publicKey(alias)
                        val proof =
                            JSONObject()
                                .put("typ", "3a.enrollment.v1")
                                .put("enrollment_id", challenge.getString("enrollment_id"))
                                .put("subject_id", challenge.getString("subject_id"))
                                .put("challenge", challenge.getString("challenge"))
                                .put("capability", capability)
                                .put("public_key_sha256", Jws.hash(publicKey.encoded))
                        val entry =
                            JSONObject()
                                .put("capability", capability)
                                .put("public_key_pem", Jws.publicPem(publicKey))
                                .put(
                                    "proof_jws",
                                    SystemAuthentication.sign(
                                        keys,
                                        alias,
                                        proof,
                                        level,
                                        "登记认证设备 · " + form.name,
                                    ),
                                )
                        if (level != "confirm" && attest)
                            entry.put("attestation_chain", JSONArray(keys.attestationChain(alias)))
                        submitted.put(entry)
                    }
                    val material =
                        JSONObject()
                            .put("enrollment_token", enrollmentToken)
                            .put("device_name", form.name)
                            .put("platform", "android")
                            .put("keys", submitted)
                    val response =
                        api.request(
                            form.serverUrl,
                            "/api/v1/enrollment/complete",
                            "POST",
                            body = material,
                        )
                    require(response.getString("subject_id") == challenge.getString("subject_id")) {
                        "注册主体发生变化"
                    }
                    UUID.fromString(response.getString("device_id"))
                    val registered = response.getJSONArray("keys")
                    require(registered.length() == created.size) { "服务端未登记全部认证能力" }
                    val entries = linkedMapOf<String, RegisteredKey>()
                    for (index in 0 until registered.length()) {
                        val entry = registered.getJSONObject(index)
                        val capability = entry.getString("capability")
                        val id = entry.getString("key_id")
                        UUID.fromString(id)
                        check(capability in created && capability !in entries) { "服务端返回了不匹配的认证能力" }
                        entries[capability] =
                            RegisteredKey(
                                id,
                                created.getValue(capability),
                                entry.optBoolean("attestation_verified"),
                            )
                    }
                    val approval = entries.getValue("approval")
                    val token = response.getString("device_token")
                    require(token.matches(Regex("[A-Za-z0-9_-]{43}")))
                    val configuration =
                        DeviceConfiguration(
                            form.serverUrl.trimEnd('/'),
                            form.issuer,
                            form.trustedKeys,
                            form.name,
                            response.getString("device_id"),
                            response.getString("subject_id"),
                            token,
                            response.getLong("device_token_expires_at"),
                            approval.id,
                            approval.alias,
                            entries.filterKeys { it != "approval" },
                        )
                    store.save(configuration)
                    configuration.info()
                } catch (failure: Exception) {
                    created.values.forEach { runCatching { keys.delete(it) } }
                    throw failure
                }
            }
        }

    private fun configuration(): DeviceConfiguration {
        val value = store.load() ?: error("请先注册认证设备")
        require(value.expiresAt > System.currentTimeMillis() / 1000) { "设备通信凭据已过期，请由管理员撤销并重新注册" }
        return value
    }

    private fun verified(response: JSONObject, config: DeviceConfiguration): VerifiedRequest {
        val token = response.getString("request_jws")
        val hash = Jws.hash(token)
        require(hash == response.getString("request_hash")) { "请求摘要不匹配" }
        val p =
            Jws.verify(
                token,
                trustedKeys(config.trustedKeys, config.issuer, config.serverUrl),
                "3a.request.v1",
                config.issuer,
            )
        val id = response.getString("request_id")
        UUID.fromString(id)
        require(p.getString("request_id") == id && p.getString("subject_id") == config.subjectId) {
            "请求 ID 或认证主体不匹配"
        }
        require(
            p.getString("required_method") in listOf("approval", "password", "biometric") &&
                p.getString("required_assurance") == "device_key"
        ) {
            "此设备不接受模拟或其他认证方式"
        }
        val level = p.optString("required_level", "confirm")
        val expected =
            when (level) {
                "confirm" -> "approval"
                "password" -> "password"
                "bio" -> "biometric"
                else -> error("不支持的认证等级")
            }
        require(p.getString("required_method") == expected) { "请求的认证方式和等级不匹配" }
        require(config.signingKeys().containsKey(expected)) { "设备尚未登记所需的认证密钥，请重新绑定" }
        require(p.getLong("exp") - p.getLong("iat") <= 300) { "请求有效期超出限制" }
        UUID.fromString(p.getString("client_id"))
        require(
            p.getString("challenge").matches(Regex("[A-Za-z0-9_-]{43}")) &&
                p.getString("client_nonce").matches(Regex("[A-Za-z0-9_-]{43}"))
        )
        require(p.getString("binding_code").matches(Regex("[0-9]{6}")))
        return VerifiedRequest(
            id,
            p.getString("title"),
            p.getString("description"),
            p.getString("action"),
            p.optString("client_name", p.getString("client_id")),
            p.optString("subject_name", config.subjectId),
            p.getJSONObject("context").toString(2),
            p.getString("binding_code"),
            p.getLong("exp"),
            hash,
            token,
            level,
        )
    }

    override suspend fun pending(): List<VerifiedRequest> =
        withContext(Dispatchers.IO) {
            mutex.withLock {
                val config = configuration()
                val result =
                    api.request(
                            config.serverUrl,
                            "/api/v1/device/requests?limit=100",
                            token = config.token,
                        )
                        .getJSONArray("requests")
                buildList {
                    for (index in 0 until result.length()) add(
                        verified(result.getJSONObject(index), config)
                    )
                }
            }
        }

    override suspend fun decide(request: VerifiedRequest, decision: String) =
        withContext(Dispatchers.IO) {
            mutex.withLock {
                require(decision in listOf("approve", "deny"))
                val config = configuration()
                val response =
                    api.request(
                        config.serverUrl,
                        "/api/v1/device/requests/${UUID.fromString(request.id)}",
                        token = config.token,
                    )
                require(response.getString("status") == "pending") { "请求已被处理或已过期，请刷新列表" }
                val current = verified(response, config)
                require(current.hash == request.hash && current.jws == request.jws) {
                    "请求内容与展示内容不一致，操作已中止"
                }
                val payload =
                    Jws.verify(
                        current.jws,
                        trustedKeys(config.trustedKeys, config.issuer, config.serverUrl),
                        "3a.request.v1",
                        config.issuer,
                    )
                val level = if (decision == "deny") "confirm" else current.authLevel
                val capability =
                    when (level) {
                        "bio" -> "biometric"
                        "password" -> "password"
                        else -> "approval"
                    }
                val signingKey = config.signingKeys()[capability] ?: error("本机没有所需认证密钥，请重新绑定")
                val proof =
                    JSONObject()
                        .put("typ", "3a.proof.v1")
                        .put("iss", config.deviceId)
                        .put("aud", config.issuer)
                        .put("request_id", request.id)
                        .put("subject_id", config.subjectId)
                        .put("key_id", signingKey.id)
                        .put("request_hash", current.hash)
                        .put("challenge", payload.getString("challenge"))
                        .put("client_nonce", payload.getString("client_nonce"))
                        .put("method", capability)
                        .put("auth_level", level)
                        .put("decision", decision)
                        .put("assurance", "device_key")
                        .put(
                            "iat",
                            maxOf(System.currentTimeMillis() / 1000, payload.getLong("iat")),
                        )
                        .put("exp", payload.getLong("exp"))
                val result =
                    api.request(
                        config.serverUrl,
                        "/api/v1/device/requests/${request.id}/proof",
                        "POST",
                        config.token,
                        JSONObject()
                            .put("key_id", signingKey.id)
                            .put(
                                "proof_jws",
                                SystemAuthentication.sign(
                                    keys,
                                    signingKey.alias,
                                    proof,
                                    level,
                                    current.title,
                                ),
                            ),
                    )
                require(
                    result.getString("status") ==
                        if (decision == "approve") "approved" else "denied"
                ) {
                    "服务器未确认审批结果"
                }
            }
        }

    override suspend fun rotateToken(): DeviceInfo =
        withContext(Dispatchers.IO) {
            mutex.withLock {
                val config = configuration()
                val now = System.currentTimeMillis() / 1000
                val proof =
                    JSONObject()
                        .put("typ", "3a.credential.v1")
                        .put("iss", config.deviceId)
                        .put("aud", config.issuer)
                        .put("key_id", config.keyId)
                        .put("operation", "rotate_device_token")
                        .put("token_hash", Jws.hash(config.token))
                        .put("iat", now)
                        .put("exp", now + 55)
                val response =
                    api.request(
                        config.serverUrl,
                        "/api/v1/device/token/rotate",
                        "POST",
                        config.token,
                        JSONObject()
                            .put("key_id", config.keyId)
                            .put("proof_jws", keys.sign(config.keyAlias, proof)),
                    )
                val next =
                    config.copy(
                        token = response.getString("device_token"),
                        expiresAt = response.getLong("device_token_expires_at"),
                    )
                require(next.token.matches(Regex("[A-Za-z0-9_-]{43}")))
                store.save(next)
                next.info()
            }
        }

    override suspend fun updateTrustedKeys(manifest: String) =
        withContext(Dispatchers.IO) {
            mutex.withLock {
                val config = configuration()
                trustedKeys(manifest, config.issuer, config.serverUrl)
                store.save(config.copy(trustedKeys = manifest))
            }
        }

    override suspend fun health(origin: String): String =
        withContext(Dispatchers.IO) {
            require(api.request(origin, "/healthz").getString("status") == "ok")
            "授权服务连接正常"
        }

    override suspend fun clearLocal() =
        withContext(Dispatchers.IO) {
            mutex.withLock {
                val configuration = runCatching { store.load() }.getOrNull()
                configuration?.signingKeys()?.values?.forEach {
                    runCatching { keys.delete(it.alias) }
                        .onFailure { failure ->
                            com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.record(
                                "delete-device-key",
                                failure,
                            )
                        }
                }
                store.clear()
            }
        }
}
