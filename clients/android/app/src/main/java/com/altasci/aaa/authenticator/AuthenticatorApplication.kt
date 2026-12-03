package com.altasci.aaa.authenticator

import android.app.Application
import com.altasci.aaa.authenticator.data.AppContainer
import com.altasci.aaa.authenticator.data.AuthenticatorProtection
import com.altasci.aaa.authenticator.data.DefaultAppContainer

class AuthenticatorApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.install(this)
    }

    val container: AppContainer by lazy { DefaultAppContainer(this) }
    val protection: AuthenticatorProtection by lazy { AuthenticatorProtection(this) }
}
