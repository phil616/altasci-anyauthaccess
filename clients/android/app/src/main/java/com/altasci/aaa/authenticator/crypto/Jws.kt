package com.altasci.aaa.authenticator.crypto

import android.util.Base64
import java.io.ByteArrayOutputStream
import java.nio.charset.StandardCharsets
import java.security.KeyFactory
import java.security.MessageDigest
import java.security.PublicKey
import java.security.Signature
import java.security.interfaces.ECPublicKey
import java.security.spec.X509EncodedKeySpec
import org.json.JSONObject

/** JCA performs ECDSA; these helpers only translate ES256's DER/raw signature framing. */
object Jws {
    fun encode(bytes: ByteArray): String =
        Base64.encodeToString(bytes, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)

    fun decode(value: String): ByteArray {
        require(value.matches(Regex("[A-Za-z0-9_-]+"))) { "Invalid Base64URL" }
        return Base64.decode(value, Base64.URL_SAFE or Base64.NO_PADDING or Base64.NO_WRAP)
    }

    fun hash(bytes: ByteArray): String = encode(MessageDigest.getInstance("SHA-256").digest(bytes))

    fun hash(value: String): String {
        require(value.all { it.code < 128 }) { "Non-ASCII JWS" }
        return hash(value.toByteArray(StandardCharsets.US_ASCII))
    }

    fun publicPem(key: PublicKey): String =
        "-----BEGIN PUBLIC KEY-----\n" +
            Base64.encodeToString(key.encoded, Base64.NO_WRAP).chunked(64).joinToString("\n") +
            "\n-----END PUBLIC KEY-----\n"

    fun publicKey(pem: String): ECPublicKey {
        require(pem.length <= 4096)
        val body =
            pem.replace("-----BEGIN PUBLIC KEY-----", "")
                .replace("-----END PUBLIC KEY-----", "")
                .filterNot(Char::isWhitespace)
        val key =
            KeyFactory.getInstance("EC")
                .generatePublic(X509EncodedKeySpec(Base64.decode(body, Base64.DEFAULT)))
                as ECPublicKey
        require(
            key.params.curve.field.fieldSize == 256 &&
                key.params.order.toString(16) ==
                    "ffffffff00000000ffffffffffffffffbce6faada7179e84f3b9cac2fc632551"
        ) {
            "Only P-256 keys are supported"
        }
        return key
    }

    fun signingInput(payload: JSONObject, publicKey: PublicKey): String {
        val header =
            JSONObject().put("alg", "ES256").put("typ", "JWT").put("kid", hash(publicKey.encoded))
        return (encode(header.toString().toByteArray(StandardCharsets.UTF_8)) +
            "." +
            encode(payload.toString().toByteArray(StandardCharsets.UTF_8)))
    }

    fun finishSignature(input: String, signature: ByteArray): String =
        input + "." + encode(derToRaw(signature))

    fun sign(payload: JSONObject, publicKey: PublicKey, signer: (ByteArray) -> ByteArray): String {
        val input = signingInput(payload, publicKey)
        return finishSignature(input, signer(input.toByteArray(StandardCharsets.US_ASCII)))
    }

    fun verify(
        token: String,
        keys: Map<String, PublicKey>,
        type: String,
        issuer: String,
        now: Long = System.currentTimeMillis() / 1000,
    ): JSONObject {
        require(token.length <= 65536 && token.all { it.code < 128 }) {
            "Invalid JWS size or encoding"
        }
        val segments = token.split('.')
        require(segments.size == 3) { "Invalid compact JWS" }
        val header = JSONObject(String(decode(segments[0]), StandardCharsets.UTF_8))
        require(
            header.getString("alg") == "ES256" &&
                listOf("crit", "jku", "jwk", "x5u").none(header::has)
        ) {
            "Unsupported JWS header"
        }
        val key =
            keys[header.getString("kid")]
                ?: error(
                    "Unknown server signing key; obtain updated public keys from the administrator"
                )
        val signature = decode(segments[2])
        require(signature.size == 64) { "Invalid ES256 signature length" }
        val verifier = Signature.getInstance("SHA256withECDSA")
        verifier.initVerify(key)
        verifier.update((segments[0] + "." + segments[1]).toByteArray(StandardCharsets.US_ASCII))
        require(verifier.verify(rawToDer(signature))) { "Server signature invalid" }
        val payload = JSONObject(String(decode(segments[1]), StandardCharsets.UTF_8))
        require(payload.getString("typ") == type && payload.getString("iss") == issuer) {
            "Wrong message type or issuer"
        }
        val iat = payload.get("iat")
        val exp = payload.get("exp")
        require((iat is Int || iat is Long) && (exp is Int || exp is Long)) {
            "Invalid timestamp type"
        }
        require(
            payload.getLong("iat") <= now + 5 &&
                payload.getLong("exp") > now &&
                payload.getLong("exp") > payload.getLong("iat")
        ) {
            "Request expired or issued in the future"
        }
        if (payload.has("nbf")) require(payload.getLong("nbf") <= now)
        return payload
    }

    fun derToRaw(der: ByteArray): ByteArray {
        require(
            der.size in 8..72 &&
                der[0] == 0x30.toByte() &&
                (der[1].toInt() and 0xff) == der.size - 2
        )
        var position = 2
        val result = ByteArray(64)
        repeat(2) { part ->
            require(position + 2 <= der.size && der[position++] == 0x02.toByte())
            val length = der[position++].toInt() and 0xff
            require(length in 1..33 && position + length <= der.size)
            val integer = der.copyOfRange(position, position + length)
            require((integer[0].toInt() and 0x80) == 0)
            val bytes =
                if (integer.size > 1 && integer[0] == 0.toByte())
                    integer.copyOfRange(1, integer.size)
                else integer
            require(bytes.size <= 32)
            bytes.copyInto(result, part * 32 + 32 - bytes.size)
            position += length
        }
        require(position == der.size)
        return result
    }

    fun rawToDer(raw: ByteArray): ByteArray {
        require(raw.size == 64)
        val output = ByteArrayOutputStream()
        repeat(2) { part ->
            val integer =
                raw.copyOfRange(part * 32, (part + 1) * 32)
                    .dropWhile { it == 0.toByte() }
                    .toByteArray()
                    .let { if (it.isEmpty()) byteArrayOf(0) else it }
            val padding = if ((integer[0].toInt() and 0x80) != 0) 1 else 0
            output.write(0x02)
            output.write(integer.size + padding)
            if (padding == 1) output.write(0)
            output.write(integer)
        }
        return byteArrayOf(0x30, output.size().toByte()) + output.toByteArray()
    }
}
