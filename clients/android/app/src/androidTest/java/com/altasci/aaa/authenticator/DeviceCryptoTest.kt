package com.altasci.aaa.authenticator

import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.platform.app.InstrumentationRegistry
import com.altasci.aaa.authenticator.crypto.DeviceKeys
import com.altasci.aaa.authenticator.crypto.Jws
import com.altasci.aaa.authenticator.data.DeviceConfiguration
import com.altasci.aaa.authenticator.data.DeviceStore
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test
import org.junit.runner.RunWith

@RunWith(AndroidJUnit4::class)
class DeviceCryptoTest {
    @Test
    fun androidKeystoreSignsRealJws() {
        val keys = DeviceKeys()
        val alias = keys.create()
        try {
            val publicKey = keys.publicKey(alias)
            val now = System.currentTimeMillis() / 1000
            val payload =
                JSONObject()
                    .put("typ", "3a.request.v1")
                    .put("iss", "test-server")
                    .put("iat", now)
                    .put("exp", now + 60)
            val token = keys.sign(alias, payload)
            val pins = mapOf(Jws.hash(publicKey.encoded) to publicKey)
            assertEquals(
                "test-server",
                Jws.verify(token, pins, "3a.request.v1", "test-server").getString("iss"),
            )
            val parts = token.split('.')
            val wrong =
                parts[0] +
                    "." +
                    Jws.encode(payload.put("iss", "attacker").toString().toByteArray()) +
                    "." +
                    parts[2]
            assertThrows(Exception::class.java) {
                Jws.verify(wrong, pins, "3a.request.v1", "test-server")
            }
            assertThrows(Exception::class.java) {
                Jws.verify(token, pins, "3a.grant.v1", "test-server")
            }
            assertThrows(Exception::class.java) {
                Jws.verify(token, emptyMap(), "3a.request.v1", "test-server")
            }
        } finally {
            keys.delete(alias)
        }
    }

    @Test
    fun tokenIsEncryptedAtRest() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val store = DeviceStore(context)
        store.clear()
        val configuration =
            DeviceConfiguration(
                "https://auth.example.test",
                "test-issuer",
                "{}",
                "Device",
                "device",
                "subject",
                "SECRET-TOKEN-FOR-TEST",
                Long.MAX_VALUE,
                "key",
                "alias",
            )
        try {
            store.save(configuration)
            val encrypted =
                context
                    .getSharedPreferences("anyauth_credentials_v1", 0)
                    .getString("encrypted", null)!!
            assertFalse(encrypted.contains("SECRET-TOKEN"))
            assertFalse(
                String(android.util.Base64.decode(encrypted, android.util.Base64.NO_WRAP))
                    .contains("SECRET-TOKEN")
            )
            assertEquals(configuration.token, store.load()!!.token)
        } finally {
            store.clear()
        }
    }
}
