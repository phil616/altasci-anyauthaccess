package com.altasci.aaa.authenticator

import android.content.ActivityNotFoundException
import androidx.test.platform.app.InstrumentationRegistry
import com.altasci.aaa.authenticator.diagnostics.AppDiagnostics
import com.altasci.aaa.authenticator.diagnostics.NetworkRequestException
import com.altasci.aaa.authenticator.diagnostics.NetworkTrace
import com.altasci.aaa.authenticator.ui.launchPlatformAction
import java.io.File
import org.json.JSONObject
import org.junit.Assert.*
import org.junit.Test

class RecoveryTest {
    @Test
    fun missingSystemActivityIsReportedWithoutCrashing() {
        var message = ""
        launchPlatformAction("文件选择器", { message = it }) {
            throw ActivityNotFoundException("unavailable")
        }
        assertTrue(message.contains("无法打开文件选择器"))
        launchPlatformAction("相机", { message = it }) {
            throw SecurityException("permission denied")
        }
        assertTrue(message.contains("系统权限"))
    }

    @Test
    fun exportedDiagnosticsNeverContainExceptionMessageSecrets() {
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        val secret = "NEVER-EXPORT-THIS-TOKEN-AND-URL"
        val trace = NetworkTrace("/api/v1/devices/$secret?token=$secret").snapshot()
        AppDiagnostics.record(
            "sanitization-check",
            NetworkRequestException(secret, IllegalStateException(secret), trace),
        )
        val file = File(context.filesDir, "last-failure.json")
        repeat(50) {
            if (
                runCatching { JSONObject(file.readText()).getString("event") }.getOrNull() !=
                    "sanitization-check"
            )
                Thread.sleep(50)
        }
        val report = AppDiagnostics.report(context)
        assertFalse(report.contains(secret))
        assertTrue(report.contains("sanitization-check"))
        assertTrue(report.contains("java.lang.IllegalStateException"))
        assertTrue(JSONObject(report).has("android_api"))
        val network =
            JSONObject(report)
                .getJSONObject("last-failure")
                .getJSONArray("causes")
                .getJSONObject(0)
                .getJSONObject("network")
        assertEquals(trace.getString("request_id"), network.getString("request_id"))
        assertEquals("authenticated_api", network.getString("endpoint"))
    }
}
