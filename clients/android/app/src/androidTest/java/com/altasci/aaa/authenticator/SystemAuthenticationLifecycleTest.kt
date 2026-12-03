package com.altasci.aaa.authenticator

import androidx.test.core.app.ActivityScenario
import androidx.test.filters.LargeTest
import com.altasci.aaa.authenticator.crypto.DeviceKeys
import com.altasci.aaa.authenticator.crypto.SystemAuthentication
import kotlinx.coroutines.*
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Test

@LargeTest
class SystemAuthenticationLifecycleTest {
    @Test
    fun destroyingPromptHostAlwaysReleasesAuthenticationWait(): Unit = runBlocking {
        ActivityScenario.launch(MainActivity::class.java).use { scenario ->
            assumeTrue("password" in SystemAuthentication.availableLevels())
            val keys = DeviceKeys()
            val alias = keys.create("password")
            try {
                val result =
                    async(Dispatchers.Default) {
                        runCatching {
                            SystemAuthentication.sign(
                                keys,
                                alias,
                                JSONObject().put("test", true),
                                "password",
                                "生命周期恢复测试",
                            )
                        }
                    }
                delay(1500)
                scenario.recreate()
                assertTrue(withTimeout(7000) { result.await() }.isFailure)
                // A later prompt can be cancelled as well; neither leaves the singleton locked.
                val retry =
                    async(Dispatchers.Default) {
                        SystemAuthentication.sign(
                            keys,
                            alias,
                            JSONObject().put("test", true),
                            "password",
                            "重试取消测试",
                        )
                    }
                delay(1000)
                withTimeout(3000) { retry.cancelAndJoin() }
                val confirmationAlias = keys.create()
                try {
                    assertTrue(
                        SystemAuthentication.sign(
                                keys,
                                confirmationAlias,
                                JSONObject().put("test", true),
                                "confirm",
                                "确认级恢复测试",
                            )
                            .isNotBlank()
                    )
                } finally {
                    keys.delete(confirmationAlias)
                }
            } finally {
                keys.delete(alias)
            }
        }
    }
}
