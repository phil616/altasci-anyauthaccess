package com.altasci.aaa.authenticator

import androidx.test.filters.LargeTest
import androidx.test.platform.app.InstrumentationRegistry
import com.altasci.aaa.authenticator.data.ApiClient
import java.io.IOException
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

/**
 * Read-only probes; never run against a public service unless its origin is explicitly supplied.
 */
@LargeTest
class PublicServerConnectionTest {
    @Test
    fun healthAndApiUseTheSameAndroidTransport() {
        val origin =
            requireNotNull(InstrumentationRegistry.getArguments().getString("publicServerOrigin")) {
                "Supply publicServerOrigin explicitly for this read-only probe"
            }
        val api = ApiClient()
        assertEquals("ok", api.call(origin, "/healthz").getString("status"))
        val error =
            assertThrows(IOException::class.java) {
                // The real route accepts POST; GET must reach AnyAuth and return 405, not HTML.
                api.call(origin, "/api/v1/enrollment/challenge")
            }
        assertTrue(error.message, error.message!!.contains("HTTP 405"))
        for (path in listOf("/api/v1/enrollment/challenge", "/api/v1/enrollment/complete")) {
            val invalid =
                assertThrows(IOException::class.java) {
                    // Missing required fields: validation rejects these without creating a device.
                    api.call(origin, path, "POST", body = JSONObject())
                }
            assertTrue(invalid.message, invalid.message!!.contains("HTTP 422"))
        }
    }
}
