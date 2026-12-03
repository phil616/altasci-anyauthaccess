package com.altasci.aaa.authenticator

import android.graphics.Color
import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.fragment.app.FragmentActivity
import com.altasci.aaa.authenticator.crypto.SystemAuthentication
import com.altasci.aaa.authenticator.ui.AuthenticatorApp
import com.altasci.aaa.authenticator.ui.AuthenticatorGate
import com.altasci.aaa.authenticator.ui.theme.ThreeATheme

class MainActivity : FragmentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        SystemAuthentication.bind(this)
        if (!BuildConfig.DEBUG) {
            window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
            if (Build.VERSION.SDK_INT >= 31)
                runCatching { window.setHideOverlayWindows(true) }
                    .onFailure {
                        com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.record(
                            "hide-overlays",
                            it,
                        )
                    }
        }
        enableEdgeToEdge(
            statusBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
            navigationBarStyle = SystemBarStyle.dark(Color.TRANSPARENT),
        )
        val protection = (application as AuthenticatorApplication).protection
        setContent {
            ThreeATheme {
                AuthenticatorGate(protection, exit = { finish() }) { AuthenticatorApp() }
            }
        }
    }

    override fun onDestroy() {
        SystemAuthentication.unbind(this)
        super.onDestroy()
    }
}
