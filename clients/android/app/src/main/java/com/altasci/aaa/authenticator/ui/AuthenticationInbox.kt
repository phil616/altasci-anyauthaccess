package com.altasci.aaa.authenticator.ui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.unit.dp
import com.altasci.aaa.authenticator.model.VerifiedRequest

@Composable
internal fun AuthenticationInbox(
    requests: List<VerifiedRequest>,
    now: Long,
    refreshing: Boolean,
    refresh: () -> Unit,
    open: (String) -> Unit,
) {
    LazyColumn(
        contentPadding = PaddingValues(20.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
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
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                            Text("待你确认", style = MaterialTheme.typography.labelLarge)
                            Text(
                                "${requests.size} 项待处理",
                                style = MaterialTheme.typography.headlineSmall,
                            )
                        }
                        AppIcon(AppSymbol.Shield)
                    }
                    Text("请核对每项操作的来源与匹配码。", style = MaterialTheme.typography.bodySmall)
                }
            }
        }
        item {
            Row(
                Modifier.fillMaxWidth(),
                verticalAlignment = Alignment.CenterVertically,
                horizontalArrangement = Arrangement.SpaceBetween,
            ) {
                Text("待处理请求", style = MaterialTheme.typography.titleMedium)
                TextButton(onClick = refresh, enabled = !refreshing) {
                    AppIcon(AppSymbol.Refresh)
                    Spacer(Modifier.width(6.dp))
                    Text(if (refreshing) "正在刷新" else "刷新请求")
                }
            }
        }
        if (requests.isEmpty())
            item {
                Card {
                    Column(
                        Modifier.fillMaxWidth().padding(28.dp),
                        verticalArrangement = Arrangement.spacedBy(14.dp),
                    ) {
                        AppIcon(AppSymbol.Shield)
                        Text("当前没有待处理请求", style = MaterialTheme.typography.titleMedium)
                        Text(
                            "业务系统发起认证后，请求会显示在这里。保持应用在前台可自动刷新。",
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                    }
                }
            }
        items(requests, key = { it.id }) { request ->
            OutlinedCard(onClick = { open(request.id) }, modifier = Modifier.fillMaxWidth()) {
                Column(Modifier.padding(20.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Row(Modifier.fillMaxWidth()) {
                        Text(
                            request.application,
                            Modifier.weight(1f),
                            style = MaterialTheme.typography.labelLarge,
                            color = MaterialTheme.colorScheme.onSurfaceVariant,
                        )
                        AppIcon(AppSymbol.Arrow)
                    }
                    Text(request.title, style = MaterialTheme.typography.titleLarge)
                    StatusPill(
                        when (request.authLevel) {
                            "bio" -> "生物认证"
                            "password" -> "系统密码"
                            else -> "点击确认"
                        }
                    )
                    HorizontalDivider()
                    Text("操作匹配码", style = MaterialTheme.typography.labelSmall)
                    Text(
                        request.bindingCode,
                        style = MaterialTheme.typography.headlineMedium,
                        fontFamily = FontFamily.Monospace,
                    )
                    Text(
                        if (now >= request.expiresAt) "已过期" else "${request.expiresAt - now} 秒后到期",
                        style = MaterialTheme.typography.labelMedium,
                        color =
                            if (now >= request.expiresAt) MaterialTheme.colorScheme.error
                            else MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}
