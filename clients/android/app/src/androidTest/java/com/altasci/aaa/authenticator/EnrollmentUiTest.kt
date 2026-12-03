package com.altasci.aaa.authenticator

import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createComposeRule
import com.altasci.aaa.authenticator.data.AuthRepository
import com.altasci.aaa.authenticator.model.*
import com.altasci.aaa.authenticator.ui.AuthViewModel
import com.altasci.aaa.authenticator.ui.AuthenticatorApp
import com.altasci.aaa.authenticator.ui.theme.ThreeATheme
import org.junit.Assert.*
import org.junit.Rule
import org.junit.Test

class EnrollmentUiTest {
    @get:Rule val compose = createComposeRule()

    private class RepositoryFixture : AuthRepository {
        var hangHealth = false
        var submitted: Pair<EnrollmentForm, String>? = null

        override suspend fun device(): DeviceInfo? = null

        override suspend fun enroll(form: EnrollmentForm, enrollmentToken: String): DeviceInfo {
            submitted = form to enrollmentToken
            return DeviceInfo(
                "device",
                "subject",
                form.name,
                form.serverUrl,
                form.issuer,
                Long.MAX_VALUE,
            )
        }

        override suspend fun pending() = emptyList<VerifiedRequest>()

        override suspend fun decide(request: VerifiedRequest, decision: String) {}

        override suspend fun rotateToken(): DeviceInfo = error("not used")

        override suspend fun updateTrustedKeys(manifest: String) {}

        override suspend fun health(origin: String): String {
            if (hangHealth) kotlinx.coroutines.awaitCancellation()
            return "ok"
        }

        override suspend fun clearLocal() {}
    }

    @Test
    fun completeWebJsonFillsFormAndRequiresConfirmation() {
        val repository = RepositoryFixture()
        val document = testEnrollmentDocument()
        val model = AuthViewModel(repository)
        compose.setContent { ThreeATheme { AuthenticatorApp(model) } }
        compose.onNodeWithText("扫描 Web 注册二维码").assertIsDisplayed()
        compose.onNodeWithText("粘贴绑定 JSON").performScrollTo().performClick()
        compose.onNodeWithText("完整绑定 JSON", substring = false).performTextInput(document.toString())
        androidx.test.espresso.Espresso.closeSoftKeyboard()
        compose.onNodeWithText("导入", substring = false).performClick()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("核对注册信息"))
        compose.onNodeWithText("核对注册信息").assertIsDisplayed()
        compose.onNodeWithText("账户：测试用户").performScrollTo().assertIsDisplayed()
        assertNull(repository.submitted)
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("确认注册设备"))
        compose.onNodeWithText("确认注册设备").performClick()
        compose.waitUntil { repository.submitted != null }
        assertEquals("https://auth.example.test", repository.submitted!!.first.serverUrl)
        assertEquals(document.getString("subject_id"), repository.submitted!!.first.subjectId)
        assertEquals(document.getString("enrollment_token"), repository.submitted!!.second)
    }

    @Test
    fun stalledConnectionCanBeCancelledFromTheVisibleUi() {
        val repository = RepositoryFixture().apply { hangHealth = true }
        val model = AuthViewModel(repository)
        compose.setContent { ThreeATheme { AuthenticatorApp(model) } }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("检查服务器连接"))
        compose.onNodeWithText("检查服务器连接").performClick()
        compose.onNodeWithText("取消等待").assertIsDisplayed().performClick()
        compose.waitUntil { !model.busy.value }
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("粘贴绑定 JSON"))
        compose.onNodeWithText("粘贴绑定 JSON").assertIsEnabled().performClick()
        compose.onNodeWithText("完整绑定 JSON").assertIsDisplayed()
    }
}
