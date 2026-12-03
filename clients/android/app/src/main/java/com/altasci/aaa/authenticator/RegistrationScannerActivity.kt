package com.altasci.aaa.authenticator

import android.os.Build
import android.os.Bundle
import android.view.WindowManager
import com.journeyapps.barcodescanner.CaptureActivity

/** Offline camera decoder; captured frames are never uploaded or stored. */
class RegistrationScannerActivity : CaptureActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        window.addFlags(WindowManager.LayoutParams.FLAG_SECURE)
        if (Build.VERSION.SDK_INT >= 31)
            runCatching { window.setHideOverlayWindows(true) }
                .onFailure {
                    com.altasci.aaa.authenticator.diagnostics.AppDiagnostics.record(
                        "hide-overlays",
                        it,
                    )
                }
        super.onCreate(savedInstanceState)
    }
}
