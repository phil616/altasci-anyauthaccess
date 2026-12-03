package com.altasci.aaa.authenticator

import com.altasci.aaa.authenticator.crypto.Jws
import com.altasci.aaa.authenticator.data.EnrollmentTransfer
import com.altasci.aaa.authenticator.data.TrustedKeys
import java.security.KeyPairGenerator
import java.security.spec.ECGenParameterSpec
import java.time.Instant
import java.time.OffsetDateTime
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.util.UUID
import org.json.JSONArray
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

internal fun testEnrollmentDocument(): JSONObject {
    val key =
        KeyPairGenerator.getInstance("EC")
            .apply {
                initialize(ECGenParameterSpec("secp256r1"))
            }
            .generateKeyPair()
            .public
    return JSONObject()
        .put("type", "anyauth.enrollment.v1")
        .put("server_url", "https://auth.example.test")
        .put("issuer", "company-authorization")
        .put("username", "测试用户")
        .put("subject_id", UUID.randomUUID().toString())
        .put("enrollment_id", UUID.randomUUID().toString())
        .put("enrollment_token", "a".repeat(43))
        .put("expires_at", Instant.now().plusSeconds(300).toString())
        .put(
            "trusted_keys",
            JSONObject()
                .put("issuer", "company-authorization")
                .put("public_url", "https://auth.example.test")
                .put(
                    "keys",
                    JSONArray()
                        .put(
                            JSONObject()
                                .put("kid", Jws.hash(key.encoded))
                                .put("public_key_pem", Jws.publicPem(key))
                        ),
                ),
        )
}

class EnrollmentTransferTest {
    @Test
    fun importsWebDocumentWithBomUnicodeAndPemNewlines() {
        val document = testEnrollmentDocument()
        val parsed = EnrollmentTransfer.parse("\uFEFF" + document.toString(2))
        assertEquals("测试用户", parsed.username)
        assertEquals("company-authorization", parsed.form.issuer)
        assertEquals(document.getString("subject_id"), parsed.form.subjectId)
        assertTrue(parsed.form.trustedKeys.contains("PUBLIC KEY"))
        assertEquals(
            1,
            TrustedKeys.parse(document.toString(), parsed.form.issuer, parsed.form.serverUrl).size,
        )
    }

    @Test
    fun acceptsServerMicrosecondsAndExplicitTimezoneOnOlderAndroid() {
        val now = Instant.now().plusSeconds(300)
        for (offset in listOf(ZoneOffset.UTC, ZoneOffset.ofHours(8), ZoneOffset.ofHours(-5))) {
            val expiry =
                OffsetDateTime.ofInstant(now, offset)
                    .withNano(123456000)
                    .format(DateTimeFormatter.ofPattern("uuuu-MM-dd'T'HH:mm:ss.SSSSSSxxx"))
            val document = testEnrollmentDocument().put("expires_at", expiry)
            assertEquals(now.epochSecond, EnrollmentTransfer.parse(document.toString()).expiresAt)
        }
    }

    @Test
    fun acceptsOriginalWebDownloadAndUnixExpiry() {
        val document = testEnrollmentDocument()
        document.remove("type")
        document.put("expires_at", Instant.now().epochSecond + 300)
        document.put("enrollment_token", "  " + "a".repeat(43) + "\n")
        assertEquals("a".repeat(43), EnrollmentTransfer.parse(document.toString()).token)
    }

    @Test
    fun rejectsExpiredOrUnrelatedQrAndReportsMissingDocument() {
        val document = testEnrollmentDocument().put("expires_at", "2000-01-01T00:00:00Z")
        assertThrows(IllegalArgumentException::class.java) {
            EnrollmentTransfer.parse(document.toString())
        }
        assertThrows(IllegalArgumentException::class.java) {
            EnrollmentTransfer.parse("https://unrelated.test")
        }
        assertThrows(IllegalArgumentException::class.java) {
            EnrollmentTransfer.parse("x".repeat(32769))
        }
        val manifest = testEnrollmentDocument().getJSONObject("trusted_keys").toString()
        val error =
            assertThrows(IllegalArgumentException::class.java) {
                EnrollmentTransfer.parse(manifest)
            }
        assertTrue(error.message!!.contains("完整绑定 JSON"))
        val wrongType = testEnrollmentDocument().put("type", "another.product")
        assertThrows(IllegalArgumentException::class.java) {
            EnrollmentTransfer.parse(wrongType.toString())
        }
    }

    @Test
    fun rejectsMismatchedIssuerOriginAndPublicKey() {
        for (field in listOf("issuer", "public_url", "kid")) {
            val document = testEnrollmentDocument()
            val manifest = document.getJSONObject("trusted_keys")
            if (field == "kid") manifest.getJSONArray("keys").getJSONObject(0).put("kid", "wrong")
            else manifest.put(field, "wrong")
            assertThrows(IllegalArgumentException::class.java) {
                EnrollmentTransfer.parse(document.toString())
            }
        }
    }
}
