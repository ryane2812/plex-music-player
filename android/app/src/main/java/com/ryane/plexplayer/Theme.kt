package com.ryane.plexplayer

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.lerp

/** A colour is a two-colour gradient. New ones go at the end, because the choice is saved by position. */
class Accent(val name: String, val from: Color, val to: Color) {
    val brush get() = Brush.linearGradient(listOf(from, to))
}

val AccentOptions = listOf(
    Accent("Teal", Color(0xFF4DFFB0), Color(0xFF4A6CFF)),
    Accent("Violet", Color(0xFFE79BFF), Color(0xFF5570FF)),
    Accent("Coral", Color(0xFFFFB852), Color(0xFFFF3D9E)),
    Accent("Amber", Color(0xFFFFEC3D), Color(0xFFFF6A2B)),
    Accent("Sky", Color(0xFF58F7FF), Color(0xFF6F63FF)),
    Accent("Lime", Color(0xFFEEFF38), Color(0xFF00CFA6)),
    Accent("Rose", Color(0xFFFF7FB5), Color(0xFF8A62FF)),
    Accent("Silver", Color(0xFFFFFFFF), Color(0xFF6B7DA3)),
)

/** Dark backgrounds, mixed freely with any colour. The first is the plain one. */
class Ground(val name: String, val top: Color, val bottom: Color) {
    val brush get() = Brush.linearGradient(0f to top, 0.75f to bottom, 1f to bottom)
}

val BackgroundOptions = listOf(
    Ground("Classic", Color(0xFF0E0F12), Color(0xFF0E0F12)),
    Ground("Teal", Color(0xFF134540), Color(0xFF0C1426)),
    Ground("Violet", Color(0xFF34215F), Color(0xFF0F1022)),
    Ground("Coral", Color(0xFF512229), Color(0xFF1A0F1C)),
    Ground("Amber", Color(0xFF47340C), Color(0xFF180F0B)),
    Ground("Sky", Color(0xFF103D61), Color(0xFF0B1028)),
    Ground("Lime", Color(0xFF304510), Color(0xFF08201A)),
    Ground("Rose", Color(0xFF4E1D4B), Color(0xFF140F2A)),
    Ground("Silver", Color(0xFF393F4E), Color(0xFF101217)),
)

val DarkInk = Color(0xFF0E0F12)

/** Accent shade that stays readable as text on the current background. */
val LocalAccentText = compositionLocalOf { Color.Unspecified }

/** The chosen colour, for filled buttons. */
val LocalAccent = compositionLocalOf { AccentOptions[0] }

private fun darken(c: Color, t: Float) = Color(c.red * (1 - t), c.green * (1 - t), c.blue * (1 - t), 1f)

@Composable
fun AppTheme(light: Boolean, accent: Accent, ground: Ground, content: @Composable () -> Unit) {
    val scheme = if (light) {
        lightColorScheme(
            primary = accent.from, onPrimary = DarkInk,
            background = Color(0xFFF6F7F9), surface = Color(0xFFFFFFFF), surfaceVariant = Color(0xFFE9ECF1),
            onBackground = Color(0xFF14161B), onSurface = Color(0xFF14161B), onSurfaceVariant = Color(0xFF5B626E),
            outline = Color(0xFFD5D9E0), outlineVariant = Color(0xFFE1E4EA),
        )
    } else {
        val classic = ground === BackgroundOptions[0]
        val base = lerp(ground.bottom, ground.top, 0.35f)
        val surface = if (classic) Color(0xFF181A1F) else lerp(base, Color.White, 0.05f)
        val surfaceVariant = if (classic) Color(0xFF23262D) else lerp(base, Color.White, 0.10f)
        val outline = if (classic) Color(0xFF2A2D35) else lerp(base, Color.White, 0.16f)
        darkColorScheme(
            primary = accent.from, onPrimary = DarkInk,
            background = ground.bottom, surface = surface, surfaceVariant = surfaceVariant,
            onBackground = Color(0xFFF2F3F5), onSurface = Color(0xFFF2F3F5), onSurfaceVariant = Color(0xFF9AA0AA),
            outline = outline, outlineVariant = surfaceVariant,
        )
    }
    // on a white background the bright colours are darkened so drawings stay readable
    val gradient = if (light) darken(accent.from, 0.35f) to darken(accent.to, 0.2f) else accent.from to accent.to
    CompositionLocalProvider(
        LocalAccentText provides (if (light) darken(accent.from, 0.5f) else accent.from),
        LocalGradient provides gradient,
        LocalAccent provides accent,
    ) {
        MaterialTheme(colorScheme = scheme, content = content)
    }
}
