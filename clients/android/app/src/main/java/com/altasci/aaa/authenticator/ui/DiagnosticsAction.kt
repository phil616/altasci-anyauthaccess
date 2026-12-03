package com.altasci.aaa.authenticator.ui

import android.content.ClipData
import android.content.ClipboardManager
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.dp
import com.altasci.aaa.authenticator.diagnostics.AppDiagnostics
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

@Composable
internal fun DiagnosticsAction(notify: (String) -> Unit, asSettingsRow: Boolean = false) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var open by remember { mutableStateOf(false) }
    var report by remember { mutableStateOf("") }
    val export =
        rememberLauncherForActivityResult(
            ActivityResultContracts.CreateDocument("application/json")
        ) { uri ->
            if (uri != null)
                scope.launch {
                    try {
                        withContext(Dispatchers.IO) {
                            context.contentResolver.openOutputStream(uri)?.bufferedWriter()?.use {
                                it.write(report)
                            } ?: error("无法写入诊断文件")
                        }
                        notify("诊断信息已导出，不包含注册令牌、私钥或业务内容")
                    } catch (cancelled: CancellationException) {
                        throw cancelled
                    } catch (_: Exception) {
                        notify("无法导出诊断文件，请使用复制功能")
                    }
                }
        }
    LaunchedEffect(open) {
        if (open) report = withContext(Dispatchers.IO) { AppDiagnostics.report(context) }
    }
    if (asSettingsRow) SettingsItem("运行诊断", "查看与导出本机运行记录", AppSymbol.Info) { open = true }
    else TextButton(onClick = { open = true }) { Text("诊断") }
    if (open)
        AlertDialog(
            onDismissRequest = { open = false },
            title = { Text("本机运行诊断") },
            text = {
                Text(
                    report.ifBlank { "正在读取…" },
                    Modifier.heightIn(max = 320.dp).verticalScroll(rememberScrollState()),
                    style = MaterialTheme.typography.bodySmall,
                )
            },
            confirmButton = {
                TextButton(
                    enabled = report.isNotBlank(),
                    onClick = {
                        launchPlatformAction("诊断文件导出", notify) {
                            export.launch("anyauth-diagnostics.json")
                        }
                    },
                ) {
                    Text("导出")
                }
            },
            dismissButton = {
                TextButton(
                    enabled = report.isNotBlank(),
                    onClick = {
                        launchPlatformAction("剪贴板", notify) {
                            context
                                .getSystemService(ClipboardManager::class.java)
                                .setPrimaryClip(ClipData.newPlainText("AnyAuth 运行诊断", report))
                            notify("诊断信息已复制")
                            open = false
                        }
                    },
                ) {
                    Text("复制并关闭")
                }
            },
        )
}
