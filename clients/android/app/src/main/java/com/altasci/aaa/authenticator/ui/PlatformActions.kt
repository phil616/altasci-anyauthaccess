package com.altasci.aaa.authenticator.ui

import com.altasci.aaa.authenticator.diagnostics.AppDiagnostics

/** OEMs can remove document/settings activities; a missing handler must not crash the app. */
internal fun launchPlatformAction(label: String, onFailure: (String) -> Unit, action: () -> Unit) {
    try {
        action()
    } catch (failure: Exception) {
        AppDiagnostics.record("platform-launch", failure)
        onFailure("无法打开$label，请检查系统权限或改用其他导入方式")
    }
}
