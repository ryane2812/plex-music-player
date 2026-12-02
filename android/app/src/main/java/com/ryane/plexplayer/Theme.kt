package com.ryane.plexplayer

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.graphics.Color

val AccentOptions = listOf(
    "Teal" to Color(0xFF3DD6C6),
    "Violet" to Color(0xFFA78BFA),
    "Coral" to Color(0xFFFF7A6B),
    "Amber" to Color(0xFFF5A524),
    "Sky" to Color(0xFF4FB3FF),
    "Lime" to Color(0xFFA3E635),
)

val DarkInk = Color(0xFF0E0F12)

/** Accent shade that stays readable as text on the current background. */
val LocalAccentText = compositionLocalOf { Color.Unspecified }

private fun darken(c: Color, t: Float) = Color(c.red * (1 - t), c.green * (1 - t), c.blue * (1 - t), 1f)

@Composable
fun AppTheme(light: Boolean, accent: Color, content: @Composable () -> Unit) {
    val scheme = if (light) {
        lightColorScheme(
            primary = accent, onPrimary = DarkInk,
            background = Color(0xFFF6F7F9), surface = Color(0xFFFFFFFF), surfaceVariant = Color(0xFFE9ECF1),
            onBackground = Color(0xFF14161B), onSurface = Color(0xFF14161B), onSurfaceVariant = Color(0xFF5B626E),
            outline = Color(0xFFD5D9E0), outlineVariant = Color(0xFFE1E4EA),
        )
    } else {
        darkColorScheme(
            primary = accent, onPrimary = DarkInk,
            background = DarkInk, surface = Color(0xFF181A1F), surfaceVariant = Color(0xFF23262D),
            onBackground = Color(0xFFF2F3F5), onSurface = Color(0xFFF2F3F5), onSurfaceVariant = Color(0xFF9AA0AA),
            outline = Color(0xFF2A2D35), outlineVariant = Color(0xFF23262D),
        )
    }
    CompositionLocalProvider(LocalAccentText provides (if (light) darken(accent, 0.5f) else accent)) {
        MaterialTheme(colorScheme = scheme, content = content)
    }
}
