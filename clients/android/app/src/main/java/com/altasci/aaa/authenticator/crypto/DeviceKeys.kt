package com.altasci.aaa.authenticator.crypto

import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import java.security.KeyPairGenerator
import java.security.KeyStore
import java.security.PublicKey
import java.security.Signature
import java.security.spec.ECGenParameterSpec
import java.util.UUID
import org.json.JSONObject

class DeviceKeys {
    private fun store() = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }

    fun create(level: String = "confirm", challenge: ByteArray? = null): String {
        require(level in listOf("confirm", "password", "bio"))
        val alias = "anyauth.$level.${UUID.randomUUID()}"
        val generator =
            KeyPairGenerator.getInstance(KeyProperties.KEY_ALGORITHM_EC, "AndroidKeyStore")
        val builder =
            KeyGenParameterSpec.Builder(
                    alias,
                    KeyProperties.PURPOSE_SIGN or KeyProperties.PURPOSE_VERIFY,
                )
                .setAlgorithmParameterSpec(ECGenParameterSpec("secp256r1"))
                .setDigests(KeyProperties.DIGEST_SHA256)
        if (level != "confirm") {
            builder
                .setUserAuthenticationRequired(true)
                .setUserAuthenticationParameters(
                    0,
                    if (level == "bio") KeyProperties.AUTH_BIOMETRIC_STRONG
                    else KeyProperties.AUTH_DEVICE_CREDENTIAL,
                )
                .setInvalidatedByBiometricEnrollment(level == "bio")
            if (challenge != null) builder.setAttestationChallenge(challenge)
        }
        generator.initialize(builder.build())
        generator.generateKeyPair()
        return alias
    }

    fun publicKey(alias: String): PublicKey =
        store().getCertificate(alias)?.publicKey
            ?: error("Device key missing; re-enrollment required")

    fun sign(alias: String, payload: JSONObject): String {
        val keyStore = store()
        val privateKey = keyStore.getKey(alias, null) as java.security.PrivateKey
        return Jws.sign(payload, publicKey(alias)) { input ->
            Signature.getInstance("SHA256withECDSA").run {
                initSign(privateKey)
                update(input)
                sign()
            }
        }
    }

    fun signature(alias: String): Signature =
        Signature.getInstance("SHA256withECDSA").apply {
            initSign(store().getKey(alias, null) as java.security.PrivateKey)
        }

    fun attestationChain(alias: String): List<String> =
        store().getCertificateChain(alias)?.map {
            android.util.Base64.encodeToString(it.encoded, android.util.Base64.NO_WRAP)
        } ?: emptyList()

    fun delete(alias: String) {
        store().deleteEntry(alias)
    }
}
