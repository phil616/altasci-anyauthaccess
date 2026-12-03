package com.altasci.aaa.authenticator.data

import com.altasci.aaa.authenticator.crypto.Jws
import com.altasci.aaa.authenticator.model.EnrollmentForm
import java.security.PublicKey
import java.time.OffsetDateTime
import java.util.UUID
import org.json.JSONException
import org.json.JSONObject

/** The Web download and QR encode the same document; neither requires a URL lookup. */
data class EnrollmentTransfer(
    val form: EnrollmentForm,
    val token: String,
    val username: String,
    val expiresAt: Long,
) {
    companion object {
        fun parse(text: String, name: String = "Android Authenticator"): EnrollmentTransfer {
            require(text.toByteArray(Charsets.UTF_8).size <= 32768) { "绑定 JSON 超过 32KB 限制" }
            try {
                val data = JSONObject(text.trim().removePrefix("\uFEFF"))
                require(!data.has("type") || data.getString("type") == "anyauth.enrollment.v1") {
                    "不支持此二维码，请扫描 AnyAuth Web 生成的设备注册二维码"
                }
                require(data.has("enrollment_token") && data.has("trusted_keys")) {
                    "需要完整绑定 JSON（含 trusted_keys 和 enrollment_token），不能只导入公钥清单"
                }
                val origin = data.getString("server_url").trim().trimEnd('/')
                ApiClient().validateOrigin(origin)
                val issuer = data.getString("issuer").trim()
                require(issuer.isNotBlank() && issuer.length <= 200) { "服务器 Issuer 无效" }
                val token = data.getString("enrollment_token").trim()
                require(token.matches(Regex("[A-Za-z0-9_-]{43}"))) { "一次性注册令牌格式无效" }
                val enrollmentId = UUID.fromString(data.getString("enrollment_id")).toString()
                val subjectId = UUID.fromString(data.getString("subject_id")).toString()
                val expiry = data.get("expires_at")
                val expiresAt =
                    if (expiry is Number) expiry.toLong()
                    else OffsetDateTime.parse(expiry.toString()).toEpochSecond()
                require(expiresAt > System.currentTimeMillis() / 1000) {
                    "绑定信息已过期，请在 Web 重新生成二维码"
                }
                val manifest = data.get("trusted_keys").toString()
                TrustedKeys.parse(manifest, issuer, origin)
                return EnrollmentTransfer(
                    EnrollmentForm(origin, issuer, name, manifest, subjectId, enrollmentId),
                    token,
                    data.optString("username", ""),
                    expiresAt,
                )
            } catch (e: JSONException) {
                throw IllegalArgumentException("绑定 JSON 格式不完整或无效，请重新从 Web 导出", e)
            } catch (e: java.time.format.DateTimeParseException) {
                throw IllegalArgumentException("绑定信息的过期时间无效，请重新从 Web 导出", e)
            }
        }
    }
}

object TrustedKeys {
    fun parse(manifest: String, issuer: String, origin: String): Map<String, PublicKey> {
        try {
            val document = JSONObject(manifest.trim().removePrefix("\uFEFF"))
            // Also accept the full Web document in the older manual public-key field.
            val p =
                if (document.has("trusted_keys")) {
                    JSONObject(document.get("trusted_keys").toString())
                } else document
            require(p.getString("issuer") == issuer) { "可信公钥的 issuer 与服务器配置不匹配，请导入完整绑定 JSON" }
            if (!p.isNull("public_url") && p.optString("public_url").isNotEmpty()) {
                require(p.getString("public_url").trimEnd('/') == origin.trimEnd('/')) {
                    "可信公钥的服务地址与配置不匹配，请导入完整绑定 JSON"
                }
            }
            val entries = p.getJSONArray("keys")
            require(entries.length() in 1..16) { "可信公钥列表为空或过长" }
            val result = linkedMapOf<String, PublicKey>()
            for (index in 0 until entries.length()) {
                val item = entries.getJSONObject(index)
                val key = Jws.publicKey(item.getString("public_key_pem"))
                val kid = Jws.hash(key.encoded)
                require(kid == item.getString("kid") && !result.containsKey(kid)) { "公钥指纹无效或重复" }
                result[kid] = key
            }
            return result
        } catch (e: JSONException) {
            throw IllegalArgumentException("可信公钥 JSON 无效，需要包含 issuer 和 keys 的公钥清单或完整绑定 JSON", e)
        }
    }
}
