package com.altasci.aaa.authenticator.ui

import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.graphics.vector.path
import androidx.compose.ui.unit.dp

internal enum class AppSymbol {
    Shield,
    Settings,
    Device,
    Key,
    Server,
    Info,
    Arrow,
    Back,
    Refresh,
}

private val symbols =
    AppSymbol.entries.associateWith { symbol ->
        ImageVector.Builder(symbol.name, 24.dp, 24.dp, 24f, 24f)
            .apply {
                path(stroke = SolidColor(Color.Black), strokeLineWidth = 1.7f) {
                    when (symbol) {
                        AppSymbol.Shield -> {
                            moveTo(12f, 2f)
                            lineTo(21f, 6f)
                            lineTo(20f, 14f)
                            curveTo(19f, 18f, 15f, 21f, 12f, 22f)
                            curveTo(9f, 21f, 5f, 18f, 4f, 14f)
                            lineTo(3f, 6f)
                            close()
                            moveTo(8f, 12f)
                            lineTo(11f, 15f)
                            lineTo(16f, 9f)
                        }
                        AppSymbol.Settings -> {
                            moveTo(4f, 6f)
                            lineTo(20f, 6f)
                            moveTo(4f, 12f)
                            lineTo(20f, 12f)
                            moveTo(4f, 18f)
                            lineTo(20f, 18f)
                            moveTo(8f, 3f)
                            lineTo(8f, 9f)
                            moveTo(16f, 9f)
                            lineTo(16f, 15f)
                            moveTo(10f, 15f)
                            lineTo(10f, 21f)
                        }
                        AppSymbol.Device -> {
                            moveTo(7f, 2f)
                            lineTo(17f, 2f)
                            lineTo(17f, 22f)
                            lineTo(7f, 22f)
                            close()
                            moveTo(10f, 18f)
                            lineTo(14f, 18f)
                        }
                        AppSymbol.Key -> {
                            moveTo(14f, 10f)
                            curveTo(14f, 3f, 4f, 3f, 4f, 10f)
                            curveTo(4f, 15f, 10f, 16f, 13f, 12f)
                            lineTo(21f, 12f)
                            moveTo(18f, 12f)
                            lineTo(18f, 16f)
                            moveTo(21f, 12f)
                            lineTo(21f, 15f)
                        }
                        AppSymbol.Server -> {
                            moveTo(3f, 4f)
                            lineTo(21f, 4f)
                            lineTo(21f, 10f)
                            lineTo(3f, 10f)
                            close()
                            moveTo(3f, 14f)
                            lineTo(21f, 14f)
                            lineTo(21f, 20f)
                            lineTo(3f, 20f)
                            close()
                            moveTo(6f, 7f)
                            lineTo(8f, 7f)
                            moveTo(6f, 17f)
                            lineTo(8f, 17f)
                        }
                        AppSymbol.Info -> {
                            moveTo(12f, 2f)
                            curveTo(25f, 2f, 25f, 22f, 12f, 22f)
                            curveTo(-1f, 22f, -1f, 2f, 12f, 2f)
                            close()
                            moveTo(12f, 10f)
                            lineTo(12f, 17f)
                            moveTo(12f, 6f)
                            lineTo(12f, 7f)
                        }
                        AppSymbol.Arrow -> {
                            moveTo(9f, 5f)
                            lineTo(16f, 12f)
                            lineTo(9f, 19f)
                        }
                        AppSymbol.Back -> {
                            moveTo(15f, 5f)
                            lineTo(8f, 12f)
                            lineTo(15f, 19f)
                        }
                        AppSymbol.Refresh -> {
                            moveTo(20f, 10f)
                            curveTo(18f, 1f, 4f, 2f, 4f, 12f)
                            curveTo(4f, 21f, 17f, 23f, 20f, 15f)
                            moveTo(20f, 4f)
                            lineTo(20f, 10f)
                            lineTo(14f, 10f)
                        }
                    }
                }
            }
            .build()
    }

@Composable
internal fun AppIcon(
    symbol: AppSymbol,
    description: String? = null,
    modifier: Modifier = Modifier,
) {
    Icon(requireNotNull(symbols[symbol]), description, modifier.size(24.dp))
}

@Composable
internal fun SectionLabel(title: String, description: String? = null) {
    Column(
        Modifier.padding(start = 4.dp, top = 12.dp, bottom = 4.dp),
        verticalArrangement = Arrangement.spacedBy(4.dp),
    ) {
        Text(
            title,
            style = MaterialTheme.typography.titleSmall,
            color = MaterialTheme.colorScheme.primary,
        )
        description?.let {
            Text(
                it,
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
            )
        }
    }
}

@Composable
internal fun SettingsItem(
    title: String,
    subtitle: String,
    symbol: AppSymbol,
    enabled: Boolean = true,
    destructive: Boolean = false,
    onClick: () -> Unit,
) {
    Surface(onClick = onClick, enabled = enabled, color = Color.Transparent) {
        Row(
            Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 16.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.spacedBy(14.dp),
        ) {
            Surface(
                shape = RoundedCornerShape(12.dp),
                color =
                    if (destructive) MaterialTheme.colorScheme.errorContainer
                    else MaterialTheme.colorScheme.surfaceContainerHigh,
            ) {
                Box(Modifier.padding(10.dp)) { AppIcon(symbol) }
            }
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(
                    title,
                    style = MaterialTheme.typography.titleSmall,
                    color =
                        if (destructive) MaterialTheme.colorScheme.error
                        else MaterialTheme.colorScheme.onSurface,
                )
                Text(
                    subtitle,
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                )
            }
            AppIcon(AppSymbol.Arrow)
        }
    }
}

@Composable
internal fun StatusPill(text: String) {
    Surface(
        shape = RoundedCornerShape(8.dp),
        color = MaterialTheme.colorScheme.secondaryContainer,
    ) {
        Text(
            text,
            Modifier.padding(horizontal = 10.dp, vertical = 5.dp),
            style = MaterialTheme.typography.labelMedium,
            color = MaterialTheme.colorScheme.onSecondaryContainer,
        )
    }
}
