package com.altasci.aaa.authenticator.ui

import android.content.Intent
import android.provider.Settings
import androidx.compose.foundation.layout.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.altasci.aaa.authenticator.AuthenticatorApplication
import com.altasci.aaa.authenticator.crypto.SystemAuthentication
import com.altasci.aaa.authenticator.data.AuthenticatorProtection
import kotlin.coroutines.coroutineContext
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.launch

@Composable
internal fun AuthenticatorGate(
    protection: AuthenticatorProtection,
    exit: () -> Unit,
    content: @Composable () -> Unit,
) {
    val state by protection.state.collectAsStateWithLifecycle()
    if (!state.enabled || state.unlocked) {
        content()
        return
    }

    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var busy by remember { mutableStateOf(false) }
    var message by remember { mutableStateOf("验证身份后进入认证器") }
    val unlock: suspend () -> Unit = {
        busy = true
        try {
            SystemAuthentication.authenticateDevice("解锁 AnyAuth")
            coroutineContext.ensureActive()
            protection.unlock()
        } catch (cancelled: CancellationException) {
            throw cancelled
        } catch (failure: Exception) {
            message = failure.message ?: "系统认证未完成，请重试"
        } finally {
            busy = false
        }
    }
    LaunchedEffect(Unit) { unlock() }
    Surface(Modifier.fillMaxSize()) {
        Column(
            Modifier.fillMaxSize().safeDrawingPadding().padding(32.dp),
            verticalArrangement = Arrangement.spacedBy(20.dp, Alignment.CenterVertically),
            horizontalAlignment = Alignment.CenterHorizontally,
        ) {
            AppIcon(AppSymbol.Shield)
            Text("认证器已保护", style = MaterialTheme.typography.headlineSmall)
            Text(message, style = MaterialTheme.typography.bodyMedium)
            Button(onClick = { scope.launch { unlock() } }, enabled = !busy) {
                Text(if (busy) "正在验证身份" else "解锁认证器")
            }
            TextButton(
                onClick = { context.startActivity(Intent(Settings.ACTION_SECURITY_SETTINGS)) },
                enabled = !busy,
            ) {
                Text("系统安全设置")
            }
            TextButton(onClick = exit) { Text("退出") }
        }
    }
}

@Composable
internal fun AuthenticatorProtectionSetting(enabled: Boolean, notify: (String) -> Unit) {
    val context = LocalContext.current
    val protection = remember {
        (context.applicationContext as AuthenticatorApplication).protection
    }
    val state by protection.state.collectAsStateWithLifecycle()
    val scope = rememberCoroutineScope()
    var changing by remember { mutableStateOf(false) }
    Row(
        Modifier.fillMaxWidth().padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(16.dp),
    ) {
        AppIcon(AppSymbol.Shield)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text("保护认证器", style = MaterialTheme.typography.bodyLarge)
            Text(
                "每次冷启动需通过系统认证，从后台返回无需重复验证",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
        Switch(
            checked = state.enabled,
            enabled = enabled && !changing,
            modifier = Modifier.semantics { contentDescription = "保护认证器" },
            onCheckedChange = { requested ->
                changing = true
                scope.launch {
                    try {
                        if (requested) SystemAuthentication.authenticateDevice("开启认证器保护")
                        coroutineContext.ensureActive()
                        protection.setEnabled(requested)
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (failure: Exception) {
                        notify(failure.message ?: "无法更新保护设置，请重试")
                    } finally {
                        changing = false
                    }
                }
            },
        )
    }
}
