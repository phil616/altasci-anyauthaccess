package com.altasci.aaa.authenticator.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalUriHandler
import androidx.compose.ui.res.stringResource
import androidx.compose.ui.unit.dp
import com.altasci.aaa.authenticator.BuildConfig
import com.altasci.aaa.authenticator.R
import com.altasci.aaa.authenticator.model.DeviceInfo
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter

@Composable
internal fun SettingsScreen(
    device: DeviceInfo?,
    busy: Boolean,
    bind: () -> Unit,
    rotate: () -> Unit,
    updateKeys: (String) -> Unit,
    clear: () -> Unit,
    health: () -> Unit,
    notify: (String) -> Unit,
) {
    var detail by rememberSaveable { mutableStateOf<String?>(null) }
    var manifest by remember { mutableStateOf("") }
    val expiry =
        device
            ?.let {
                DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm")
                    .withZone(ZoneId.systemDefault())
                    .format(Instant.ofEpochSecond(it.expiresAt))
            }
            .orEmpty()
    BackHandler(detail != null) { detail = null }
    LazyColumn(
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(10.dp),
    ) {
        item {
            Card(
                colors =
                    CardDefaults.cardColors(
                        containerColor = MaterialTheme.colorScheme.primaryContainer
                    )
            ) {
                Column(
                    Modifier.fillMaxWidth().padding(20.dp),
                    verticalArrangement = Arrangement.spacedBy(14.dp),
                ) {
                    Row(
                        verticalAlignment = androidx.compose.ui.Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.spacedBy(16.dp),
                    ) {
                        Surface(
                            shape = MaterialTheme.shapes.medium,
                            color = MaterialTheme.colorScheme.surface,
                        ) {
                            Box(Modifier.padding(14.dp)) { AppIcon(AppSymbol.Device) }
                        }
                        Column(
                            Modifier.weight(1f),
                            verticalArrangement = Arrangement.spacedBy(5.dp),
                        ) {
                            Text(
                                device?.name ?: "连接认证设备",
                                style = MaterialTheme.typography.titleLarge,
                            )
                            Text(
                                if (device == null) "绑定账户，开始确认业务操作"
                                else "已绑定 · ${device.authenticationLevels.size} 项认证能力",
                                style = MaterialTheme.typography.bodySmall,
                            )
                        }
                    }
                    if (device == null) Button(onClick = bind, enabled = !busy) { Text("前往绑定") }
                }
            }
        }
        item { SectionLabel("应用保护") }
        item { Card { AuthenticatorProtectionSetting(enabled = !busy, notify = notify) } }
        if (device != null) {
            item { SectionLabel("账户与设备") }
            item {
                Card {
                    SettingsItem("设备信息", "查看设备与账户标识", AppSymbol.Device) { detail = "设备信息" }
                    HorizontalDivider()
                    SettingsItem(
                        "认证能力",
                        device.authenticationLevels.joinToString(" · ") {
                            when (it) {
                                "bio" -> "生物识别"
                                "password" -> "系统密码"
                                else -> "确认"
                            }
                        },
                        AppSymbol.Shield,
                    ) {
                        detail = "认证能力"
                    }
                }
            }
            item { SectionLabel("安全管理") }
            item {
                Card {
                    SettingsItem("通信凭据", "有效期至 $expiry", AppSymbol.Key, !busy) { detail = "通信凭据" }
                    HorizontalDivider()
                    SettingsItem("更新可信公钥", "仅在服务管理员通知换钥时操作", AppSymbol.Shield, !busy) {
                        detail = "更新可信公钥"
                    }
                }
            }
            item { SectionLabel("服务连接") }
            item {
                Card {
                    SettingsItem("连接详情", device.serverUrl, AppSymbol.Server) { detail = "连接详情" }
                    HorizontalDivider()
                    SettingsItem(
                        "检查服务器连接",
                        "检测当前配置的认证服务是否可用",
                        AppSymbol.Refresh,
                        !busy,
                        onClick = health,
                    )
                }
            }
        }
        item { SectionLabel("支持与关于") }
        item {
            Card {
                DiagnosticsAction(notify, asSettingsRow = true)
                HorizontalDivider()
                SettingsItem("关于 AnyAuth", "版本 ${BuildConfig.VERSION_NAME}", AppSymbol.Info) {
                    detail = "关于 AnyAuth"
                }
            }
        }
        if (device != null) {
            item { SectionLabel("设备管理") }
            item {
                Card {
                    SettingsItem(
                        "解除本机绑定",
                        "移除本机密钥与通信凭据",
                        AppSymbol.Device,
                        !busy,
                        destructive = true,
                    ) {
                        detail = "解除本机绑定"
                    }
                }
            }
        }
        item {
            Text(
                stringResource(R.string.app_full_name),
                Modifier.fillMaxWidth().padding(vertical = 12.dp),
                style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
    detail?.let { title ->
        AlertDialog(
            onDismissRequest = {
                detail = null
                manifest = ""
            },
            title = { Text(title) },
            text = {
                Column(
                    Modifier.heightIn(max = 420.dp).verticalScroll(rememberScrollState()),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    when (title) {
                        "设备信息" -> {
                            SettingValue("设备名称", device?.name.orEmpty())
                            SettingValue("设备 ID", device?.id.orEmpty())
                            SettingValue("账户主体 ID", device?.subjectId.orEmpty())
                        }
                        "认证能力" -> {
                            for (level in listOf("confirm", "password", "bio")) {
                                Text(
                                    (if (level in device?.authenticationLevels.orEmpty()) "已登记 · "
                                    else "未登记 · ") +
                                        when (level) {
                                            "password" -> "系统锁屏密码"
                                            "bio" -> "强生物识别"
                                            else -> "点击确认"
                                        }
                                )
                            }
                            Text("如需添加认证能力，请先在系统中启用，再由管理员撤销旧设备并重新绑定。")
                        }
                        "通信凭据" -> {
                            Text("有效期至 $expiry。更新后旧通信凭据立即失效，不影响已登记的设备签名密钥。")
                            Text("请保持网络连接，完成后再离开此页面。")
                        }
                        "更新可信公钥" -> {
                            Text("请核对管理员提供的可信公钥清单。此操作将更新设备信任的服务端签名身份。")
                            OutlinedTextField(
                                manifest,
                                { if (it.length <= 32768) manifest = it },
                                label = { Text("公钥清单 JSON") },
                                minLines = 3,
                                maxLines = 5,
                                modifier = Modifier.fillMaxWidth(),
                            )
                        }
                        "连接详情" -> {
                            SettingValue("服务地址", device?.serverUrl.orEmpty())
                            SettingValue("服务发行者", device?.issuer.orEmpty())
                        }
                        "解除本机绑定" -> Text("本机私钥与通信凭据将被删除，之后需要重新扫码绑定。请先在 Web 撤销此设备；解除本机绑定不会撤销服务端登记。")
                        "许可证" -> {
                            val context = LocalContext.current
                            val licenses = remember {
                                listOf("NOTICE", "LICENSE", "Apache-2.0.txt").joinToString("\n\n") { name ->
                                    context.assets.open("legal/$name").bufferedReader().use { it.readText() }
                                }
                            }
                            SelectionContainer { Text(licenses, style = MaterialTheme.typography.bodySmall) }
                        }
                        else -> {
                            SettingValue("应用名称", stringResource(R.string.app_full_name))
                            Text("AnyAuth 让你核对并确认每一次重要业务操作。")
                            SettingValue("客户端版本", BuildConfig.VERSION_NAME)
                            Text("系统密码与生物信息由 Android 本机验证，不发送给认证服务。")
                            Text("Copyright (C) 2026 @phil616 <omendecat@gmail.com>")
                            Text("AGPL-3.0-or-later · 本软件不提供担保，遵循许可可再分发。")
                            val uriHandler = LocalUriHandler.current
                            TextButton(onClick = {
                                launchPlatformAction("源码仓库", notify) {
                                    uriHandler.openUri("https://github.com/phil616/altasci-anyauthaccess")
                                }
                            }) { Text("获取源码") }
                            TextButton(onClick = { detail = "许可证" }) { Text("查看许可证与第三方声明") }
                        }
                    }
                }
            },
            confirmButton = {
                when (title) {
                    "通信凭据" ->
                        TextButton(
                            onClick = {
                                detail = null
                                rotate()
                            },
                            enabled = !busy,
                        ) {
                            Text("更新通信凭据")
                        }
                    "更新可信公钥" ->
                        TextButton(
                            onClick = {
                                detail = null
                                updateKeys(manifest)
                                manifest = ""
                            },
                            enabled = !busy && manifest.isNotBlank(),
                        ) {
                            Text("确认更新")
                        }
                    "解除本机绑定" ->
                        TextButton(
                            onClick = {
                                detail = null
                                clear()
                            },
                            enabled = !busy,
                            colors =
                                ButtonDefaults.textButtonColors(
                                    contentColor = MaterialTheme.colorScheme.error
                                ),
                        ) {
                            Text("确认解除绑定")
                        }
                    else -> TextButton(onClick = { detail = null }) { Text("完成") }
                }
            },
            dismissButton = {
                if (title in listOf("通信凭据", "更新可信公钥", "解除本机绑定"))
                    TextButton(
                        onClick = {
                            detail = null
                            manifest = ""
                        }
                    ) {
                        Text("取消")
                    }
            },
        )
    }
}

@Composable
internal fun SettingValue(label: String, value: String) {
    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Text(
            label,
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )
        SelectionContainer { Text(value, style = MaterialTheme.typography.bodyMedium) }
    }
}
