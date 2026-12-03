package com.altasci.aaa.authenticator

import android.graphics.BitmapFactory
import android.security.keystore.KeyInfo
import android.security.keystore.KeyProperties
import androidx.test.core.app.ActivityScenario
import androidx.test.filters.LargeTest
import androidx.test.platform.app.InstrumentationRegistry
import com.altasci.aaa.authenticator.crypto.DeviceKeys
import com.altasci.aaa.authenticator.crypto.Jws
import com.altasci.aaa.authenticator.data.DeviceStore
import com.altasci.aaa.authenticator.data.EnrollmentTransfer
import com.altasci.aaa.authenticator.data.HttpAuthRepository
import com.google.zxing.BinaryBitmap
import com.google.zxing.MultiFormatReader
import com.google.zxing.RGBLuminanceSource
import com.google.zxing.common.HybridBinarizer
import java.security.KeyFactory
import java.security.KeyStore
import java.security.PrivateKey
import java.security.cert.X509Certificate
import kotlinx.coroutines.runBlocking
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

/** Invoked by the Python cross-process integration runner with one-time test credentials. */
@LargeTest
class NetworkApprovalTest {
    @Test
    fun registerVerifyAndApproveRealServerRequest() = runBlocking {
        val arguments = InstrumentationRegistry.getArguments()
        val document = arguments.getString("enrollment_bundle_b64")
        assumeTrue(
            "Run Python Android integration to provide a live Web registration",
            document != null,
        )
        val downloaded = EnrollmentTransfer.parse(String(Jws.decode(document!!), Charsets.UTF_8))
        val png = Jws.decode(arguments.getString("enrollment_qr_b64")!!)
        val bitmap = BitmapFactory.decodeByteArray(png, 0, png.size)
        val pixels = IntArray(bitmap.width * bitmap.height)
        bitmap.getPixels(pixels, 0, bitmap.width, 0, 0, bitmap.width, bitmap.height)
        val decodedQr =
            MultiFormatReader()
                .decode(
                    BinaryBitmap(
                        HybridBinarizer(RGBLuminanceSource(bitmap.width, bitmap.height, pixels))
                    )
                )
                .text
        val scanned = EnrollmentTransfer.parse(decodedQr)
        assertEquals(downloaded, scanned)
        val repository =
            HttpAuthRepository(
                DeviceStore(InstrumentationRegistry.getInstrumentation().targetContext)
            )
        val level = arguments.getString("test_auth_level") ?: "confirm"
        val host =
            if (level != "confirm") ActivityScenario.launch(MainActivity::class.java) else null
        val form = scanned.form.copy(enabledLevels = listOf("confirm", level).distinct())
        try {
            repository.clearLocal()
            // A changed account in imported material must not silently bind another subject.
            try {
                repository.enroll(
                    scanned.form.copy(subjectId = java.util.UUID.randomUUID().toString()),
                    scanned.token,
                )
                fail("Mismatched subject accepted")
            } catch (_: IllegalArgumentException) {}
            assertNull(repository.device())
            val info = repository.enroll(form, scanned.token)
            assertTrue(info.id.isNotBlank())
            val configuration =
                requireNotNull(
                    DeviceStore(InstrumentationRegistry.getInstrumentation().targetContext).load()
                )
            val store = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
            for ((capability, registered) in configuration.additionalKeys) {
                assertFalse(
                    "Default enrollment must not claim hardware attestation",
                    registered.attested,
                )
                val certificate = store.getCertificate(registered.alias) as X509Certificate
                assertNull(
                    "Default key must not request an attestation challenge",
                    certificate.getExtensionValue("1.3.6.1.4.1.11129.2.1.17"),
                )
                val key = store.getKey(registered.alias, null) as PrivateKey
                val policy =
                    KeyFactory.getInstance(key.algorithm, "AndroidKeyStore")
                        .getKeySpec(key, KeyInfo::class.java)
                assertTrue(policy.isUserAuthenticationRequired)
                // Android 11 can report 0 here, while other implementations report -1.
                // Both represent per-operation authorization; verify enforcement as well.
                assertTrue(policy.userAuthenticationValidityDurationSeconds in -1..0)
                assertEquals(
                    if (capability == "biometric") KeyProperties.AUTH_BIOMETRIC_STRONG
                    else KeyProperties.AUTH_DEVICE_CREDENTIAL,
                    policy.userAuthenticationType,
                )
                assertThrows(Exception::class.java) {
                    DeviceKeys()
                        .sign(registered.alias, JSONObject().put("without_system_auth", true))
                }
            }
            // The runner creates the request after observing enrollment in PostgreSQL.
            var pending = repository.pending()
            repeat(30) {
                if (pending.isEmpty()) {
                    kotlinx.coroutines.delay(500)
                    pending = repository.pending()
                }
            }
            assertEquals(1, pending.size)
            assertEquals("documents.publish", pending.single().action)
            assertEquals(level, pending.single().authLevel)
            repository.decide(pending.single(), "approve")
            val previousExpiry = info.expiresAt
            assertTrue(repository.rotateToken().expiresAt >= previousExpiry)
            repository.clearLocal()
        } finally {
            host?.close()
        }
    }
}
