package com.altasci.aaa.authenticator

import android.content.Context
import androidx.compose.material3.Text
import androidx.compose.ui.test.*
import androidx.compose.ui.test.junit4.v2.createComposeRule
import androidx.test.platform.app.InstrumentationRegistry
import com.altasci.aaa.authenticator.data.AuthenticatorProtection
import com.altasci.aaa.authenticator.ui.AuthenticatorGate
import com.altasci.aaa.authenticator.ui.theme.ThreeATheme
import kotlinx.coroutines.runBlocking
import org.junit.After
import org.junit.Assert.*
import org.junit.Before
import org.junit.Rule
import org.junit.Test

class AuthenticatorProtectionTest {
    @get:Rule val compose = createComposeRule()
    private val context = InstrumentationRegistry.getInstrumentation().targetContext
    private val preferences =
        context.getSharedPreferences("anyauth_protection", Context.MODE_PRIVATE)

    @Before
    fun resetPreference() {
        assertTrue(preferences.edit().clear().commit())
    }

    @After
    fun cleanUp() {
        assertTrue(preferences.edit().clear().commit())
    }

    @Test
    fun protectionIsOptInAndDisabledLaunchShowsContent() {
        val protection = AuthenticatorProtection(context)
        assertFalse(protection.state.value.enabled)
        compose.setContent {
            ThreeATheme {
                AuthenticatorGate(protection, exit = {}) { Text("受保护的内容") }
            }
        }
        compose.onNodeWithText("受保护的内容").assertIsDisplayed()
        compose.onNodeWithText("认证器已保护").assertDoesNotExist()
    }

    @Test
    fun enabledPreferenceSurvivesButUnlockDoesNotSurviveNewProcessState(): Unit = runBlocking {
        val currentProcess = AuthenticatorProtection(context)
        currentProcess.setEnabled(true)
        assertTrue(currentProcess.state.value.unlocked)

        val coldStart = AuthenticatorProtection(context)
        assertTrue(coldStart.state.value.enabled)
        assertFalse(coldStart.state.value.unlocked)
        compose.setContent {
            ThreeATheme {
                AuthenticatorGate(coldStart, exit = {}) { Text("受保护的内容") }
            }
        }
        compose.onNodeWithText("认证器已保护").assertIsDisplayed()
        compose.onNodeWithText("受保护的内容").assertDoesNotExist()
        // No bound authentication host: failure and retry must keep the gate closed.
        compose.waitUntil(5000) {
            compose.onAllNodesWithText("解锁认证器").fetchSemanticsNodes().isNotEmpty()
        }
        compose.onNodeWithText("解锁认证器").performClick()
        compose.onNodeWithText("受保护的内容").assertDoesNotExist()
        assertFalse(coldStart.state.value.unlocked)

        // Simulate the success callback, then rebuild the UI with the same process state.
        compose.runOnIdle { coldStart.unlock() }
        compose.onNodeWithText("受保护的内容").assertIsDisplayed()
        assertFalse(AuthenticatorProtection(context).state.value.unlocked)
    }

    @Test
    fun disablingProtectionPersistsAcrossRestarts(): Unit = runBlocking {
        val protection = AuthenticatorProtection(context)
        protection.setEnabled(true)
        protection.setEnabled(false)
        assertFalse(AuthenticatorProtection(context).state.value.enabled)
    }
}
