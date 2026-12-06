package com.ryane.plexplayer

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/** The app's icon set: a white shape on a round teal-to-blue gradient, one look everywhere. */
enum class Ic { Play, Pause, Next, Prev, Heart, Block, Shuffle, Search, Settings, Home, Artist, Album, List, Music, Close }

private val OnTop = Color(0xFFFFB36B)
private val OnBottom = Color(0xFFFF4D7D)

@Composable
fun PrexIcon(ic: Ic, size: Dp = 40.dp, modifier: Modifier = Modifier, active: Boolean = false) {
    // follows the chosen accent colour, so icons and buttons always match
    val accent = MaterialTheme.colorScheme.primary
    val second = remember(accent) { turnedTowardBlue(accent) }
    Canvas(modifier.size(size)) {
        val w = this.size.minDimension
        drawCircle(Brush.verticalGradient(listOf(if (active) OnTop else accent, if (active) OnBottom else second)), radius = w / 2)
        val g = w * 0.44f                      // the glyph box
        val o = Offset((w - g) / 2, (w - g) / 2)
        glyph(ic, o, g)
    }
}

/** The second colour of the gradient: the accent turned about 38 degrees round the colour wheel and a little deeper. */
private fun turnedTowardBlue(c: Color): Color {
    val hsv = FloatArray(3)
    android.graphics.Color.colorToHSV(c.toArgb(), hsv)
    hsv[0] = (hsv[0] + 38f) % 360f
    hsv[2] = (hsv[2] - 0.08f).coerceIn(0.5f, 1f)
    return Color(android.graphics.Color.HSVToColor(hsv))
}

private fun DrawScope.glyph(ic: Ic, o: Offset, g: Float) {
    val white = Color.White
    fun x(v: Float) = o.x + v * g
    fun y(v: Float) = o.y + v * g
    fun poly(vararg p: Float) {
        val path = Path()
        path.moveTo(x(p[0]), y(p[1]))
        var i = 2
        while (i < p.size) { path.lineTo(x(p[i]), y(p[i + 1])); i += 2 }
        path.close()
        drawPath(path, white)
    }
    fun rect(l: Float, t: Float, r: Float, b: Float) = drawRect(white, Offset(x(l), y(t)), Size((r - l) * g, (b - t) * g))
    val sw = g * 0.13f
    fun line(a: Float, b: Float, c: Float, d: Float) = drawLine(white, Offset(x(a), y(b)), Offset(x(c), y(d)), sw, StrokeCap.Round)
    when (ic) {
        Ic.Play -> poly(0.12f, 0f, 1f, 0.5f, 0.12f, 1f)
        Ic.Pause -> { rect(0.1f, 0f, 0.4f, 1f); rect(0.6f, 0f, 0.9f, 1f) }
        Ic.Next -> { poly(0f, 0.05f, 0.75f, 0.5f, 0f, 0.95f); rect(0.82f, 0.05f, 1f, 0.95f) }
        Ic.Prev -> { poly(1f, 0.05f, 0.25f, 0.5f, 1f, 0.95f); rect(0f, 0.05f, 0.18f, 0.95f) }
        Ic.Heart -> {
            val p = Path()
            p.moveTo(x(0.5f), y(1f))
            p.cubicTo(x(0.05f), y(0.65f), x(-0.08f), y(0.3f), x(0.12f), y(0.1f))
            p.cubicTo(x(0.28f), y(-0.05f), x(0.45f), y(0.05f), x(0.5f), y(0.22f))
            p.cubicTo(x(0.55f), y(0.05f), x(0.72f), y(-0.05f), x(0.88f), y(0.1f))
            p.cubicTo(x(1.08f), y(0.3f), x(0.95f), y(0.65f), x(0.5f), y(1f))
            p.close()
            drawPath(p, white)
        }
        Ic.Block -> {
            drawCircle(white, radius = g * 0.46f, center = Offset(x(0.5f), y(0.5f)), style = Stroke(sw))
            line(0.2f, 0.8f, 0.8f, 0.2f)
        }
        Ic.Shuffle -> {
            val p1 = Path(); p1.moveTo(x(0f), y(0.28f)); p1.lineTo(x(0.3f), y(0.28f)); p1.lineTo(x(0.62f), y(0.75f)); p1.lineTo(x(0.8f), y(0.75f))
            val p2 = Path(); p2.moveTo(x(0f), y(0.75f)); p2.lineTo(x(0.3f), y(0.75f)); p2.lineTo(x(0.62f), y(0.28f)); p2.lineTo(x(0.8f), y(0.28f))
            drawPath(p1, white, style = Stroke(sw, cap = StrokeCap.Round)); drawPath(p2, white, style = Stroke(sw, cap = StrokeCap.Round))
            poly(0.78f, 0.55f, 1f, 0.75f, 0.78f, 0.95f); poly(0.78f, 0.08f, 1f, 0.28f, 0.78f, 0.48f)
        }
        Ic.Search -> {
            drawCircle(white, radius = g * 0.32f, center = Offset(x(0.4f), y(0.4f)), style = Stroke(sw))
            line(0.64f, 0.64f, 0.97f, 0.97f)
        }
        Ic.Settings -> {
            line(0.18f, 0.02f, 0.18f, 0.98f); line(0.5f, 0.02f, 0.5f, 0.98f); line(0.82f, 0.02f, 0.82f, 0.98f)
            for ((cx, cy) in listOf(0.18f to 0.3f, 0.5f to 0.68f, 0.82f to 0.4f)) {
                drawCircle(white, g * 0.17f, Offset(x(cx), y(cy)))
            }
        }
        Ic.Home -> poly(0.5f, 0f, 1f, 0.48f, 0.84f, 0.48f, 0.84f, 1f, 0.16f, 1f, 0.16f, 0.48f, 0f, 0.48f)
        Ic.Artist -> {
            drawRoundRect(white, Offset(x(0.34f), y(0f)), Size(0.32f * g, 0.6f * g), androidx.compose.ui.geometry.CornerRadius(0.16f * g))
            drawArc(white, 0f, 180f, false, Offset(x(0.14f), y(0.12f)), Size(0.72f * g, 0.66f * g), style = Stroke(sw))
            line(0.5f, 0.78f, 0.5f, 1f)
        }
        Ic.Album -> {
            drawCircle(white, radius = g * 0.46f, center = Offset(x(0.5f), y(0.5f)), style = Stroke(sw))
            drawCircle(white, radius = g * 0.12f, center = Offset(x(0.5f), y(0.5f)))
        }
        Ic.List -> {
            for (r in listOf(0.12f, 0.5f, 0.88f)) { drawCircle(white, g * 0.07f, Offset(x(0.05f), y(r))); line(0.25f, r, 1f, r) }
        }
        Ic.Music -> {
            drawCircle(white, g * 0.2f, Offset(x(0.22f), y(0.8f))); drawCircle(white, g * 0.2f, Offset(x(0.78f), y(0.7f)))
            rect(0.34f, 0.1f, 0.44f, 0.8f); rect(0.9f, 0f, 1f, 0.7f)
            poly(0.34f, 0.1f, 1f, 0f, 1f, 0.22f, 0.34f, 0.32f)
        }
        Ic.Close -> { line(0.1f, 0.1f, 0.9f, 0.9f); line(0.9f, 0.1f, 0.1f, 0.9f) }
    }
}
