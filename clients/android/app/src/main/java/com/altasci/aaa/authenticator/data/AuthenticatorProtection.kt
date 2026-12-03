package com.altasci.aaa.authenticator.data

import android.content.Context
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.withContext

data class ProtectionState(val enabled: Boolean, val unlocked: Boolean = false)

/**
 * The preference survives restarts; the unlock deliberately lives only in the Application process.
 */
class AuthenticatorProtection(context: Context) {
    private val preferences =
        context.getSharedPreferences("anyauth_protection", Context.MODE_PRIVATE)
    private val mutableState =
        MutableStateFlow(ProtectionState(preferences.getBoolean("enabled", false)))
    val state = mutableState.asStateFlow()

    suspend fun setEnabled(enabled: Boolean) {
        check(
            withContext(Dispatchers.IO) {
                preferences.edit().putBoolean("enabled", enabled).commit()
            }
        ) {
            "无法保存保护设置，请重试"
        }
        // Enabling is called only after system authentication has succeeded.
        mutableState.value = ProtectionState(enabled, unlocked = true)
    }

    fun unlock() {
        mutableState.value = mutableState.value.copy(unlocked = true)
    }
}
