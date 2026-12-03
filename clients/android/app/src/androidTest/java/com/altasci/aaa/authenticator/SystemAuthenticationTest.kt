package com.altasci.aaa.authenticator

import androidx.test.core.app.ActivityScenario
import androidx.test.ext.junit.runners.AndroidJUnit4
import androidx.test.filters.LargeTest
import androidx.test.platform.app.InstrumentationRegistry
import com.altasci.aaa.authenticator.crypto.DeviceKeys
import com.altasci.aaa.authenticator.crypto.Jws
import com.altasci.aaa.authenticator.crypto.SystemAuthentication
import kotlinx.coroutines.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test
import org.junit.runner.RunWith

/** Opt-in, disposable emulator only. Never changes a developer's phone lock settings. */
@RunWith(AndroidJUnit4::class)
@LargeTest
class SystemAuthenticationTest {
    private val instrumentation = InstrumentationRegistry.getInstrumentation()

    @Test
    fun systemPinAuthorizesOnlyOneExactSignature(): Unit = runBlocking {
        val pin = InstrumentationRegistry.getArguments().getString("testSystemPin")
        assumeTrue("Requires explicit disposable-emulator PIN", !pin.isNullOrEmpty())
        ActivityScenario.launch(MainActivity::class.java).use {
            val keys = DeviceKeys()
            val alias = keys.create("password")
            try {
                assertThrows(Exception::class.java) {
                    keys.sign(alias, JSONObject().put("unauthorized", true))
                }
                val now = System.currentTimeMillis() / 1000
                val payload =
                    JSONObject()
                        .put("typ", "3a.proof.v1")
                        .put("iss", "system-test")
                        .put("auth_level", "password")
                        .put("iat", now)
                        .put("exp", now + 60)
                val result =
                    async(Dispatchers.Default) {
                        SystemAuthentication.sign(
                            keys,
                            alias,
                            payload,
                            "password",
                            "验证系统 PIN 与本次签名",
                        )
                    }
                var shown = false
                repeat(150) {
                    if (!shown) {
                        val descriptor =
                            instrumentation.uiAutomation.executeShellCommand("dumpsys window")
                        val window =
                            android.os.ParcelFileDescriptor.AutoCloseInputStream(descriptor)
                                .bufferedReader()
                                .use { it.readText() }
                        shown =
                            window.lineSequence().any {
                                it.contains("mCurrentFocus=") && it.contains("BiometricPrompt")
                            }
                        if (!shown) Thread.sleep(100)
                    }
                }
                assertTrue("System credential prompt must be focused", shown)
                val digits = pin!!.map { it.digitToInt() + 7 }.joinToString(" ")
                instrumentation.uiAutomation.executeShellCommand("input keyevent $digits 66").use {
                    android.os.ParcelFileDescriptor.AutoCloseInputStream(it).readBytes()
                }
                val token = withTimeout(15000) { result.await() }
                val public = keys.publicKey(alias)
                assertEquals(
                    "password",
                    Jws.verify(
                            token,
                            mapOf(Jws.hash(public.encoded) to public),
                            "3a.proof.v1",
                            "system-test",
                        )
                        .getString("auth_level"),
                )
                assertThrows(Exception::class.java) {
                    keys.sign(alias, payload.put("different", true))
                }
            } finally {
                keys.delete(alias)
            }
        }
    }

    @Test
    fun strongBiometricAuthorizesOneSignatureWithoutCredentialFallback(): Unit = runBlocking {
        assumeTrue(InstrumentationRegistry.getArguments().getString("testBiometric") == "true")
        ActivityScenario.launch(MainActivity::class.java).use {
            assertTrue(
                "Enroll a strong fingerprint on the disposable emulator first",
                "bio" in SystemAuthentication.availableLevels(),
            )
            val keys = DeviceKeys()
            val alias = keys.create("bio")
            try {
                val now = System.currentTimeMillis() / 1000
                val payload =
                    JSONObject()
                        .put("typ", "3a.proof.v1")
                        .put("iss", "system-test")
                        .put("auth_level", "bio")
                        .put("iat", now)
                        .put("exp", now + 90)
                assertThrows(Exception::class.java) { keys.sign(alias, payload) }
                val result =
                    async(Dispatchers.Default) {
                        SystemAuthentication.sign(keys, alias, payload, "bio", "请在临时模拟器模拟已登记指纹")
                    }
                val token = withTimeout(60000) { result.await() }
                val public = keys.publicKey(alias)
                assertEquals(
                    "bio",
                    Jws.verify(
                            token,
                            mapOf(Jws.hash(public.encoded) to public),
                            "3a.proof.v1",
                            "system-test",
                        )
                        .getString("auth_level"),
                )
                assertThrows(Exception::class.java) {
                    keys.sign(alias, payload.put("different", true))
                }
                val cancelled =
                    async(Dispatchers.Default) {
                        runCatching {
                            SystemAuthentication.sign(keys, alias, payload, "bio", "取消认证不应产生签名")
                        }
                    }
                delay(1000)
                instrumentation.uiAutomation.executeShellCommand("input keyevent 4").close()
                assertTrue(withTimeout(10000) { cancelled.await() }.isFailure)
            } finally {
                keys.delete(alias)
            }
        }
    }
}
