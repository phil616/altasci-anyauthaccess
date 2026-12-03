package com.altasci.aaa.authenticator.data

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import com.altasci.aaa.authenticator.model.DeviceInfo
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec
import org.json.JSONObject

internal data class RegisteredKey(val id: String, val alias: String, val attested: Boolean = false)

internal data class DeviceConfiguration(
    val serverUrl: String,
    val issuer: String,
    val trustedKeys: String,
    val name: String,
    val deviceId: String,
    val subjectId: String,
    val token: String,
    val expiresAt: Long,
    val keyId: String,
    val keyAlias: String,
    val additionalKeys: Map<String, RegisteredKey> = emptyMap(),
) {
    fun signingKeys() = mapOf("approval" to RegisteredKey(keyId, keyAlias)) + additionalKeys

    fun info() =
        DeviceInfo(
            deviceId,
            subjectId,
            name,
            serverUrl,
            issuer,
            expiresAt,
            signingKeys().keys.map {
                when (it) {
                    "biometric" -> "bio"
                    "password" -> "password"
                    else -> "confirm"
                }
            },
        )

    fun json() =
        JSONObject()
            .put("serverUrl", serverUrl)
            .put("issuer", issuer)
            .put("trustedKeys", trustedKeys)
            .put("name", name)
            .put("deviceId", deviceId)
            .put("subjectId", subjectId)
            .put("token", token)
            .put("expiresAt", expiresAt)
            .put("keyId", keyId)
            .put("keyAlias", keyAlias)
            .put(
                "keys",
                JSONObject().apply {
                    additionalKeys.forEach { (capability, key) ->
                        put(
                            capability,
                            JSONObject()
                                .put("id", key.id)
                                .put("alias", key.alias)
                                .put("attested", key.attested),
                        )
                    }
                },
            )

    override fun toString() = "DeviceConfiguration(deviceId=$deviceId, credentials=REDACTED)"
}

class DeviceStore(context: Context) {
    private val preferences =
        context.getSharedPreferences("anyauth_credentials_v1", Context.MODE_PRIVATE)
    private val alias = "anyauth.configuration.aes.v1"

    private fun key(): SecretKey {
        val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        if (store.containsAlias(alias)) return store.getKey(alias, null) as SecretKey
        return KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore").run {
            init(
                KeyGenParameterSpec.Builder(
                        alias,
                        KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT,
                    )
                    .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                    .setKeySize(256)
                    .build()
            )
            generateKey()
        }
    }

    internal fun load(): DeviceConfiguration? {
        val encoded = preferences.getString("encrypted", null) ?: return null
        try {
            val bytes = Base64.decode(encoded, Base64.NO_WRAP)
            require(bytes.size > 28)
            val cipher = Cipher.getInstance("AES/GCM/NoPadding")
            cipher.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, bytes.copyOfRange(0, 12)))
            val p =
                JSONObject(
                    String(cipher.doFinal(bytes.copyOfRange(12, bytes.size)), Charsets.UTF_8)
                )
            return DeviceConfiguration(
                p.getString("serverUrl"),
                p.getString("issuer"),
                p.getString("trustedKeys"),
                p.getString("name"),
                p.getString("deviceId"),
                p.getString("subjectId"),
                p.getString("token"),
                p.getLong("expiresAt"),
                p.getString("keyId"),
                p.getString("keyAlias"),
                buildMap {
                    val registered = p.optJSONObject("keys") ?: JSONObject()
                    for (capability in listOf("password", "biometric")) {
                        if (registered.has(capability)) {
                            val entry = registered.getJSONObject(capability)
                            put(
                                capability,
                                RegisteredKey(
                                    entry.getString("id"),
                                    entry.getString("alias"),
                                    entry.optBoolean("attested"),
                                ),
                            )
                        }
                    }
                },
            )
        } catch (_: Exception) {
            throw IllegalStateException("设备配置无法解密；请联系管理员撤销旧设备，再清除本机配置并重新注册")
        }
    }

    internal fun save(config: DeviceConfiguration) {
        val cipher = Cipher.getInstance("AES/GCM/NoPadding")
        cipher.init(Cipher.ENCRYPT_MODE, key())
        require(cipher.iv.size == 12)
        val encrypted =
            cipher.iv + cipher.doFinal(config.json().toString().toByteArray(Charsets.UTF_8))
        check(
            preferences
                .edit()
                .putString("encrypted", Base64.encodeToString(encrypted, Base64.NO_WRAP))
                .commit()
        ) {
            "设备配置保存失败"
        }
    }

    fun clear() {
        check(preferences.edit().clear().commit())
    }
}
