package com.altasci.aaa.authenticator.ui.theme

import android.app.Activity
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.Composable
import androidx.compose.runtime.SideEffect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.unit.dp
import androidx.core.view.WindowCompat

private val light =
    lightColorScheme(
        primary = Color(0xFF244FC4),
        onPrimary = Color.White,
        primaryContainer = Color(0xFFE5ECFF),
        onPrimaryContainer = Color(0xFF152D65),
        secondaryContainer = Color(0xFFEDF2FC),
        onSecondaryContainer = Color(0xFF344B75),
        background = Color(0xFFF5F7FB),
        surface = Color.White,
        surfaceContainer = Color.White,
        surfaceContainerHighest = Color.White,
        surfaceContainerHigh = Color(0xFFEEF2F8),
        onSurface = Color(0xFF18243A),
        onSurfaceVariant = Color(0xFF59677F),
        outline = Color(0xFF7A879C),
        outlineVariant = Color(0xFFDFE5EF),
    )
private val dark =
    darkColorScheme(
        primary = Color(0xFFAFC6FF),
        onPrimary = Color(0xFF123277),
        primaryContainer = Color(0xFF233E70),
        onPrimaryContainer = Color(0xFFDFE9FF),
        secondaryContainer = Color(0xFF25364F),
        onSecondaryContainer = Color(0xFFD0DEFA),
        background = Color(0xFF0F1725),
        surface = Color(0xFF172233),
        surfaceContainer = Color(0xFF172233),
        surfaceContainerHighest = Color(0xFF1C293D),
        surfaceContainerHigh = Color(0xFF223047),
        onSurface = Color(0xFFE3EAF7),
        onSurfaceVariant = Color(0xFFB0BDD1),
        outline = Color(0xFF8694AA),
        outlineVariant = Color(0xFF354158),
    )

@Composable
fun ThreeATheme(content: @Composable () -> Unit) {
    val darkTheme = isSystemInDarkTheme()
    val view = LocalView.current
    if (!view.isInEditMode)
        SideEffect {
            (view.context as? Activity)?.window?.let { window ->
                WindowCompat.getInsetsController(window, view).apply {
                    isAppearanceLightStatusBars = !darkTheme
                    isAppearanceLightNavigationBars = !darkTheme
                }
            }
        }
    MaterialTheme(
        colorScheme = if (darkTheme) dark else light,
        shapes =
            Shapes(
                extraSmall = RoundedCornerShape(8.dp),
                small = RoundedCornerShape(12.dp),
                medium = RoundedCornerShape(16.dp),
                large = RoundedCornerShape(24.dp),
                extraLarge = RoundedCornerShape(28.dp),
            ),
        content = content,
    )
}
