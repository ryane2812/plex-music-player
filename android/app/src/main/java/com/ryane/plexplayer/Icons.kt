package com.ryane.plexplayer

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.remember
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.drawscope.scale
import androidx.compose.ui.graphics.vector.PathParser
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp

/**
 * The icon set (see "Design language" in CLAUDE.md): rounded line drawings in the colour gradient, on a dark tile with
 * a gradient edge. Switched on, the tile fills with the gradient. The drawings match the web app's js/icons.js.
 * Never use emoji or text symbols as icons.
 */
enum class Ic {
    Loved, Liked, Neutral, Skipped, Avoid, Explicit, NeedsExplicit, Done, Warning,
    Play, Pause, Stop, Next, Prev, Shuffle, Radio, Heart, Block, PlayNext, QueueAdd,
    Flag, Broken, Artist, Album, AddArtist, RemoveArtist, Edit, Trim, Trash, Rename, Playlist,
    Home, Search, Music, List, Settings, Close, More, Download, Wand,
}

fun tierIc(tier: String): Ic = when (tier) {
    "loved" -> Ic.Loved
    "liked" -> Ic.Liked
    "skipped" -> Ic.Skipped
    "avoid" -> Ic.Avoid
    else -> Ic.Neutral
}

/** The two colours of the chosen gradient, set by AppTheme. */
val LocalGradient = compositionLocalOf { Color(0xFF4DFFB0) to Color(0xFF4A6CFF) }

private val Danger = Color(0xFFE5484D)

/** One piece of a drawing: a path that is filled, stroked, or both (width 0 = fill only). */
private class Piece(val d: String, val width: Float, val filled: Boolean) {
    val path: Path by lazy { PathParser().parsePathString(d).toPath() }
}

private fun line(d: String, w: Float = 2.2f) = Piece(d, w, false)
private fun solid(d: String) = Piece(d, 1.2f, true)
private fun dot(x: Float, y: Float, r: Float = 1.4f) = Piece("M${x - r} ${y}a$r $r 0 1 0 ${r * 2} 0a$r $r 0 1 0 ${-r * 2} 0z", 0f, true)

private val eyes = arrayOf(dot(8.7f, 9.5f), dot(15.3f, 9.5f))
private const val STAR = "M12 5.5l2 4.3 4.6.6-3.4 3.2.9 4.6-4.1-2.3-4.1 2.3.9-4.6-3.4-3.2 4.6-.6z"
private const val PERSON = "M10 6a3 3 0 1 0 0 6a3 3 0 1 0 0-6zM4.5 18.5c.7-3 2.7-4.3 5.5-4.3 1.3 0 2.4.3 3.3.9"
private val block = line("M12 5.5a6.5 6.5 0 1 0 0 13a6.5 6.5 0 1 0 0-13zM7.4 16.6l9.2-9.2")

private fun build(ic: Ic): List<Piece> = when (ic) {
    Ic.Liked -> listOf(*eyes, line("M7.8 14.5c2.4 3 6 3 8.4 0"))
    Ic.Neutral -> listOf(*eyes, line("M8 15.5h8"))
    Ic.Skipped -> listOf(*eyes, line("M8 16.8c2.2-3 5.8-3 8 0"))
    Ic.Avoid -> listOf(block)
    Ic.Loved -> listOf(solid("M8.2 12C5.6 10.1 5.4 8.4 6.1 7.5c.6-.8 1.6-.7 2.1.1.5-.8 1.5-.9 2.1-.1.7.9.5 2.6-2.1 4.5z"), solid("M15.8 12c-2.6-1.9-2.8-3.6-2.1-4.5.6-.8 1.6-.7 2.1.1.5-.8 1.5-.9 2.1-.1.7.9.5 2.6-2.1 4.5z"), solid("M7.5 14h9c-.7 3-2.6 4.3-4.5 4.3S8.2 17 7.5 14z"))
    Ic.Explicit -> listOf(line("M15.5 7h-7v10h7M8.5 12H14", 2.4f))
    Ic.NeedsExplicit -> listOf(line("M12 7H6v10h6M6 12h4.5"), line("M17.5 7v6"), dot(17.5f, 17f))
    Ic.Done -> listOf(line("M6 12.5l4 4l8-9", 2.6f))
    Ic.Warning -> listOf(line("M12 5.5L19.5 18h-15zM12 10.5v3"), dot(12f, 15.8f, 1.1f))
    Ic.Play -> listOf(solid("M9 6.5v11l9-5.5z"))
    Ic.Pause -> listOf(line("M9 7v10M15 7v10", 3.2f))
    Ic.Stop -> listOf(solid("M7.5 7.5h9v9h-9z"))
    Ic.Next -> listOf(solid("M6.5 7v10l7.5-5z"), line("M17.5 7v10"))
    Ic.Prev -> listOf(solid("M17.5 7v10L10 12z"), line("M6.5 7v10"))
    Ic.Shuffle -> listOf(line("M5 8h3l7 8h3M5 16h3l7-8h3M16.5 5.5L19 8l-2.5 2.5M16.5 13.5L19 16l-2.5 2.5", 1.9f))
    Ic.Radio -> listOf(dot(12f, 12f, 2f), line("M8.5 15.5a5 5 0 0 1 0-7M15.5 8.5a5 5 0 0 1 0 7M6 18a8.5 8.5 0 0 1 0-12M18 6a8.5 8.5 0 0 1 0 12", 1.8f))
    Ic.Heart -> listOf(solid("M12 18.5C6.5 14.6 5.2 11.4 6.5 9c1.2-2.1 4-2.2 5.5-.2 1.5-2 4.3-1.9 5.5.2 1.3 2.4 0 5.6-5.5 9.5z"))
    Ic.PlayNext -> listOf(solid("M5.5 12v7l5.5-3.5z"), line("M5.5 6h13M5.5 9h8M14 15.5h5", 1.9f))
    Ic.QueueAdd -> listOf(line("M5 7h13M5 11.5h13M5 16h6M16.5 14v6M13.5 17h6", 1.9f))
    Ic.Flag -> listOf(line("M7 19V5.5h10l-2.5 3.8L17 13H7"))
    Ic.Broken -> listOf(line("M7 5h7l3.5 3.5V19h-11V5zM13 5.5l-2.5 5 3 2.5-2.5 5.5", 1.8f))
    Ic.Artist -> listOf(line("M12 5.5a3.2 3.2 0 1 0 0 6.4a3.2 3.2 0 1 0 0-6.4zM6 18.5c.8-3.2 3-4.5 6-4.5s5.2 1.3 6 4.5"))
    Ic.Album -> listOf(line("M12 5a7 7 0 1 0 0 14a7 7 0 1 0 0-14z"), dot(12f, 12f, 2f))
    Ic.AddArtist -> listOf(line(PERSON + "M17 13v6M14 16h6", 1.9f))
    Ic.RemoveArtist -> listOf(line(PERSON + "M14 16h6", 1.9f))
    Ic.Edit -> listOf(line("M6 18l.8-3.8L15.5 5.5l3 3-8.7 8.7zM13.5 7.5l3 3", 1.9f))
    Ic.Trim -> listOf(line("M7 5.5a2 2 0 1 0 0 4a2 2 0 1 0 0-4zM7 14.5a2 2 0 1 0 0 4a2 2 0 1 0 0-4zM8.7 9l9.3 8M8.7 15l9.3-8", 1.9f))
    Ic.Trash -> listOf(line("M5.5 7.5h13M9.5 7.5v-2h5v2M7.5 7.5l.8 11h7.4l.8-11M10.5 11v4M13.5 11v4", 1.8f))
    Ic.Rename -> listOf(line("M5 8h8M5 12h7M5 16h8M16.5 6v12M14.5 6h4M14.5 18h4", 1.8f))
    Ic.Playlist -> listOf(line("M5 7h12M5 11h8M5 15h6M17 17v-7l2.5 1.5", 1.9f), dot(15f, 17f, 2.2f))
    Ic.Home -> listOf(line("M5.5 11.5L12 5.5l6.5 6M7.5 10.5v8h9v-8"))
    Ic.Search -> listOf(line("M11 6a5 5 0 1 0 0 10a5 5 0 1 0 0-10zM15 15l4 4"))
    Ic.Music -> listOf(line("M9.5 17V7l8-1.5v10"), dot(7.5f, 17f, 2.2f), dot(15.5f, 15.5f, 2.2f))
    Ic.List -> listOf(line("M10 7.5h8M10 12h8M10 16.5h8", 2f), dot(6.4f, 7.5f, 1.2f), dot(6.4f, 12f, 1.2f), dot(6.4f, 16.5f, 1.2f))
    Ic.Settings -> listOf(line("M7 6v12M12 6v12M17 6v12", 1.8f), dot(7f, 9.5f, 2.1f), dot(12f, 14.5f, 2.1f), dot(17f, 10.5f, 2.1f))
    Ic.Close -> listOf(line("M7.5 7.5l9 9M16.5 7.5l-9 9", 2.4f))
    Ic.More -> listOf(dot(12f, 6.8f, 1.6f), dot(12f, 12f, 1.6f), dot(12f, 17.2f, 1.6f))
    Ic.Block -> listOf(block)
    Ic.Download -> listOf(line("M12 5.5v9M8 11l4 4 4-4M7 18.5h10"))
    Ic.Wand -> listOf(solid("M10.5 4l1.7 5 5 1.7-5 1.7-1.7 5-1.7-5-5-1.7 5-1.7z"), solid("M18 14.5l.8 2.2 2.2.8-2.2.8-.8 2.2-.8-2.2-2.2-.8 2.2-.8z"))
}

private val cache = HashMap<Ic, List<Piece>>()

private fun DrawScope.drawGlyph(ic: Ic, brush: Brush) {
    for (p in cache.getOrPut(ic) { build(ic) }) {
        if (p.filled) drawPath(p.path, brush)
        if (p.width > 0f) drawPath(p.path, brush, style = Stroke(p.width, cap = StrokeCap.Round, join = StrokeJoin.Round))
    }
}

/** An icon on its tile. `active` fills the tile to show a switched-on state, `danger` turns it red. */
@Composable
fun PrexIcon(ic: Ic, size: Dp = 40.dp, modifier: Modifier = Modifier, active: Boolean = false, danger: Boolean = false) {
    val (from, to) = LocalGradient.current
    val surface = MaterialTheme.colorScheme.surface
    val tile = remember(from, surface) { androidx.compose.ui.graphics.lerp(surface, from, 0.13f) }
    val small = size < 28.dp
    Canvas(modifier.size(size)) {
        val unit = this.size.minDimension / 24f
        scale(unit, unit, Offset.Zero) {
            val centre = Offset(12f, 12f)
            val across = Brush.linearGradient(listOf(from, to), Offset(2f, 2f), Offset(22f, 22f))
            if (active) drawCircle(across, 11.4f, centre) else drawCircle(if (danger) Danger else tile, 11.4f, centre)
            if (danger) drawCircle(Danger, 11.4f, centre, style = Stroke(1f)) else drawCircle(across, 11.4f, centre, style = Stroke(1f))
            val ink: Brush = when {
                active -> androidx.compose.ui.graphics.SolidColor(DarkInk)
                danger -> androidx.compose.ui.graphics.SolidColor(Color.White)
                else -> Brush.linearGradient(listOf(from, to), Offset(7f, 7f), Offset(17f, 17f))
            }
            val inner = if (small) 0.86f else 0.76f
            scale(inner, inner, centre) { drawGlyph(ic, ink) }
        }
    }
}

/** The bare drawing without a tile, for use on a filled button. */
@Composable
fun PrexGlyph(ic: Ic, size: Dp = 18.dp, color: Color = DarkInk, modifier: Modifier = Modifier) {
    Canvas(modifier.size(size)) {
        val unit = this.size.minDimension / 24f
        scale(unit, unit, Offset.Zero) { drawGlyph(ic, androidx.compose.ui.graphics.SolidColor(color)) }
    }
}
