package com.altasci.aaa.authenticator

import android.accessibilityservice.AccessibilityServiceInfo
import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.lifecycle.Lifecycle
import androidx.test.filters.LargeTest
import androidx.test.platform.app.InstrumentationRegistry
import kotlinx.coroutines.runBlocking
import org.junit.Assert.*
import org.junit.Assume.assumeTrue
import org.junit.Rule
import org.junit.Test

/** Only run with an explicitly supplied PIN on a disposable emulator. */
@LargeTest
class AuthenticatorProtectionSystemTest {
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()
    private val instrumentation = InstrumentationRegistry.getInstrumentation()

    private fun shell(command: String): String =
        instrumentation.uiAutomation.executeShellCommand(command).use {
            android.os.ParcelFileDescriptor.AutoCloseInputStream(it).bufferedReader().readText()
        }

    private fun waitForPrompt() {
        compose.waitUntil(15000) {
            shell("dumpsys window").lineSequence().any {
                it.contains("mCurrentFocus=") && it.contains("BiometricPrompt")
            }
        }
    }

    private fun pressSystemKey(label: String) {
        val automation = instrumentation.uiAutomation
        automation.serviceInfo =
            automation.serviceInfo.apply {
                flags =
                    flags or
                        AccessibilityServiceInfo.FLAG_RETRIEVE_INTERACTIVE_WINDOWS or
                        AccessibilityServiceInfo.FLAG_INCLUDE_NOT_IMPORTANT_VIEWS
            }
        val bounds = Rect()
        fun findKey(node: AccessibilityNodeInfo?): AccessibilityNodeInfo? {
            if (node == null) return null
            if (
                node.isClickable &&
                    (node.text?.toString() == label || node.contentDescription?.toString() == label)
            )
                return node
            for (index in 0 until node.childCount) findKey(node.getChild(index))?.let {
                return it
            }
            return null
        }
        compose.waitUntil(5000) {
            val key =
                automation.windows.firstNotNullOfOrNull { findKey(it.root) }
                    ?: findKey(automation.rootInActiveWindow)
            key?.getBoundsInScreen(bounds)
            key != null && !bounds.isEmpty
        }
        shell("input tap ${bounds.centerX()} ${bounds.centerY()}")
    }

    @Test
    fun enablingRequiresSystemPinAndWarmReturnDoesNotPromptAgain(): Unit = runBlocking {
        val pin = InstrumentationRegistry.getArguments().getString("testSystemPin")
        assumeTrue("Requires explicit disposable-emulator PIN", !pin.isNullOrEmpty())
        val protection = (compose.activity.application as AuthenticatorApplication).protection
        protection.setEnabled(false)
        try {
            compose.onNodeWithText("设置", substring = false).performClick()
            compose.onNodeWithContentDescription("保护认证器").performScrollTo().performClick()
            waitForPrompt()
            shell("input keyevent 4")
            compose.waitUntil(5000) {
                compose.onAllNodesWithContentDescription("保护认证器").fetchSemanticsNodes().any {
                    !it.config.contains(androidx.compose.ui.semantics.SemanticsProperties.Disabled)
                }
            }
            compose.onNodeWithContentDescription("保护认证器").assertIsOff()

            compose.onNodeWithContentDescription("保护认证器").performScrollTo().performClick()
            waitForPrompt()
            // Android 17's combined biometric/credential PIN pad ignores hardware digit events.
            pin!!.forEach { pressSystemKey(it.toString()) }
            pressSystemKey("Enter")
            compose.waitUntil(10000) { protection.state.value.enabled }
            compose.onNodeWithContentDescription("保护认证器").assertIsOn()
            assertTrue(protection.state.value.unlocked)

            compose.activityRule.scenario.recreate()
            compose.onNodeWithContentDescription("保护认证器").assertIsOn()
            compose.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
            compose.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
            compose.onNodeWithContentDescription("保护认证器").assertIsOn()
            compose.onNodeWithText("认证器已保护").assertDoesNotExist()
        } finally {
            protection.setEnabled(false)
        }
    }
}
