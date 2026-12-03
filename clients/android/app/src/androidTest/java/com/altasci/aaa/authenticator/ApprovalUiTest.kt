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

/** UI fixture exists only in the instrumentation APK, never in the production app. */
class ApprovalUiTest {
    @get:Rule val compose = createComposeRule()

    private class RepositoryFixture : AuthRepository {
        var decision: String? = null
        var current =
            listOf(
                VerifiedRequest(
                    "request",
                    "Publish report",
                    "Review exact operation",
                    "report.publish",
                    "Publishing service",
                    "Operator",
                    "{\"report\":\"quarterly\"}",
                    "462718",
                    System.currentTimeMillis() / 1000 + 120,
                    "hash",
                    "jws",
                )
            )

        override suspend fun device() =
            DeviceInfo("device", "subject", "Device", "https://auth.test", "issuer", Long.MAX_VALUE)

        override suspend fun enroll(form: EnrollmentForm, enrollmentToken: String) = device()

        override suspend fun pending() = current

        override suspend fun decide(request: VerifiedRequest, decision: String) {
            this.decision = decision
            current = emptyList()
        }

        override suspend fun rotateToken() = device()

        override suspend fun updateTrustedKeys(manifest: String) {}

        override suspend fun health(origin: String) = "ok"

        override suspend fun clearLocal() {}
    }

    @Test
    fun approvalRequiresExplicitConfirmation() {
        val repository = RepositoryFixture()
        val model = AuthViewModel(repository)
        compose.setContent { ThreeATheme { AuthenticatorApp(model) } }
        compose.onNodeWithText("Publish report").performClick()
        compose.onNodeWithText("来源已验证", substring = true).assertIsDisplayed()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("批准此操作"))
        compose.onNodeWithText("批准此操作").performClick()
        assertNull(repository.decision)
        compose.onNodeWithText("确认提交").performClick()
        compose.waitUntil { repository.decision != null }
        assertEquals("approve", repository.decision)
    }

    @Test
    fun denialIsSentAsDenial() {
        val repository = RepositoryFixture()
        val model = AuthViewModel(repository)
        compose.setContent { ThreeATheme { AuthenticatorApp(model) } }
        compose.onNodeWithText("Publish report").performClick()
        compose.onNode(hasScrollToIndexAction()).performScrollToNode(hasText("拒绝此操作"))
        compose.onNodeWithText("拒绝此操作").performClick()
        compose.onNodeWithText("确认提交").performClick()
        compose.waitUntil { repository.decision != null }
        assertEquals("deny", repository.decision)
    }
}
