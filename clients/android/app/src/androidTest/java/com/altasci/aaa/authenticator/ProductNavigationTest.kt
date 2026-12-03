package com.altasci.aaa.authenticator

import android.graphics.Bitmap
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.altasci.aaa.authenticator.data.AuthRepository
import com.altasci.aaa.authenticator.model.*
import com.altasci.aaa.authenticator.ui.AuthViewModel
import com.altasci.aaa.authenticator.ui.AuthenticatorApp
import com.altasci.aaa.authenticator.ui.theme.ThreeATheme
import java.io.File
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class ProductNavigationTest {
    @get:Rule val compose = createComposeRule()

    private class Repository : AuthRepository {
        var cleared = false

        override suspend fun device() =
            DeviceInfo(
                "device-123",
                "subject-456",
                "工作手机",
                "https://auth.example.com",
                "anyauth",
                System.currentTimeMillis() / 1000 + 86400,
                listOf("confirm", "password", "bio"),
            )

        override suspend fun pending() =
            listOf(
                VerifiedRequest(
                    "request-1",
                    "删除季度预算草稿",
                    "核对后确认删除",
                    "note.delete",
                    "文档管理系统",
                    "Alice",
                    "{}",
                    "128 640",
                    System.currentTimeMillis() / 1000 + 120,
                    "hash",
                    "jws",
                    "bio",
                )
            )

        override suspend fun enroll(form: EnrollmentForm, enrollmentToken: String): DeviceInfo =
            error("not used")

        override suspend fun decide(request: VerifiedRequest, decision: String) {}

        override suspend fun rotateToken(): DeviceInfo = device()

        override suspend fun updateTrustedKeys(manifest: String) {}

        override suspend fun health(origin: String) = "连接正常"

        override suspend fun clearLocal() {
            cleared = true
        }
    }

    private fun capture(name: String) {
        compose.waitForIdle()
        val context = InstrumentationRegistry.getInstrumentation().targetContext
        InstrumentationRegistry.getInstrumentation().uiAutomation.takeScreenshot()?.let { bitmap ->
            File(context.filesDir, name).outputStream().use {
                bitmap.compress(Bitmap.CompressFormat.PNG, 100, it)
            }
        }
    }

    @Test
    fun settingsAreGroupedAndDangerousActionRequiresConfirmation() {
        val repository = Repository()
        val model = AuthViewModel(repository)
        compose.setContent { ThreeATheme { AuthenticatorApp(model) } }
        compose.waitUntil(5000) {
            compose.onAllNodesWithText("删除季度预算草稿").fetchSemanticsNodes().isNotEmpty()
        }
        capture("product-authentication.png")
        compose.onNodeWithText("设置", substring = false).performClick()
        compose.onNodeWithText("账户与设备").assertIsDisplayed()
        capture("product-settings.png")
        compose.onNodeWithText("设备信息").performClick()
        compose.onNodeWithText("device-123").assertIsDisplayed()
        compose.onNodeWithText("完成").performClick()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("解除本机绑定"))
        compose.onNodeWithText("解除本机绑定").performClick()
        compose.onNodeWithText("确认解除绑定").assertIsDisplayed()
        assertFalse(repository.cleared)
        compose.onNodeWithText("取消", substring = false).performClick()
        assertFalse(repository.cleared)
        compose.onNodeWithText("认证", substring = false).performClick()
        compose.onNodeWithText("删除季度预算草稿").assertIsDisplayed()
    }
}
