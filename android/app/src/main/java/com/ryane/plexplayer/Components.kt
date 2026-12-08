package com.ryane.plexplayer

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.gestures.detectVerticalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.border
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.unit.TextUnit
import coil.ImageLoader
import coil.compose.AsyncImage

val LocalApi = staticCompositionLocalOf<Api> { error("Api not provided") }
val LocalLoader = staticCompositionLocalOf<ImageLoader> { error("ImageLoader not provided") }
val LocalPlayer = staticCompositionLocalOf<PlayerHolder> { error("Player not provided") }

fun fmt(s: Double): String {
    val t = s.toInt()
    return "%d:%02d".format(t / 60, t % 60)
}

@Composable
fun Art(thumb: String?, size: Dp, radius: Dp = 12.dp, modifier: Modifier = Modifier) {
    val api = LocalApi.current
    val px = with(LocalDensity.current) { size.roundToPx() }
    Box(modifier.size(size).clip(RoundedCornerShape(radius)).background(MaterialTheme.colorScheme.surfaceVariant)) {
        val url: Any? = Downloads.artFile(thumb) ?: api.artUrl(thumb, px.coerceAtLeast(64))
        if (url != null) {
            AsyncImage(
                model = url, contentDescription = null, imageLoader = LocalLoader.current,
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize(),
            )
        }
    }
}

@Composable
fun PillChip(text: String, selected: Boolean, modifier: Modifier = Modifier, enabled: Boolean = true, icon: Ic? = null, danger: Boolean = false, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val accent = LocalAccent.current
    val shape = RoundedCornerShape(22.dp)
    var focused by remember { mutableStateOf(false) }
    Box(
        modifier.height(44.dp).alpha(if (enabled) 1f else 0.4f).clip(shape)
            .background(if (selected) accent.brush else SolidColor(Color.Transparent))
            .border(
                if (focused) 3.dp else 1.dp,
                when {
                    focused -> SolidColor(cs.tertiary)
                    selected || (icon != null && !danger) -> accent.brush
                    danger -> SolidColor(cs.error)
                    else -> SolidColor(cs.outline)
                },
                shape,
            )
            .onFocusChanged { focused = it.isFocused }
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        androidx.compose.foundation.layout.Row(Modifier.padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            if (icon != null) {
                if (selected) PrexGlyph(icon, 18.dp) else PrexIcon(icon, 24.dp, danger = danger)
                androidx.compose.foundation.layout.Spacer(Modifier.width(8.dp))
            }
            Text(
                text, color = if (selected) DarkInk else cs.onSurface, fontSize = 13.sp,
                fontWeight = if (selected) FontWeight.SemiBold else FontWeight.Medium, maxLines = 1,
            )
        }
    }
}

@Composable
fun SectionTitle(text: String) {
    Text(text, fontSize = 16.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(start = 16.dp, top = 16.dp, bottom = 8.dp))
}

/** The ranking icon of a song. Full strength = you set it with the buttons; faded = the automatic suggestion. */
@Composable
fun RankIcon(r: RankInfo, size: Dp = 22.dp, modifier: Modifier = Modifier) {
    PrexIcon(tierIc(r.tier), size, modifier.alpha(if (r.manual != null) 1f else 0.55f))
}

/** Icons in front of an album or artist name: songs that need the explicit version, and the ranking once played. */
@Composable
fun GroupMarks(kind: String, id: String, size: Dp = 18.dp) {
    val r = LocalPlayer.current.groupRanks["$kind:$id"] ?: return
    if (r.explicit > 0) PrexIcon(Ic.NeedsExplicit, size, Modifier.padding(end = 4.dp))
    if (r.plays > 0) PrexIcon(tierIc(r.tier), size, Modifier.padding(end = 4.dp).alpha(0.55f))
}

/** An album or artist name with its marks in front. */
@Composable
fun MarkedName(kind: String, id: String, name: String, modifier: Modifier = Modifier, fontSize: TextUnit = 15.sp,
    fontWeight: FontWeight = FontWeight.SemiBold, maxLines: Int = 1) {
    Row(modifier, verticalAlignment = Alignment.CenterVertically) {
        GroupMarks(kind, id)
        Text(name, fontSize = fontSize, fontWeight = fontWeight, maxLines = maxLines, overflow = TextOverflow.Ellipsis)
    }
}

@Composable
fun Tile(thumb: String?, title: String, sub: String?, onHold: (() -> Unit)? = null, albumId: String? = null, onClick: () -> Unit) {
    Column(Modifier.width(100.dp).tapOrHold(onClick) { onHold?.invoke() }) {
        Art(thumb, 100.dp, 12.dp)
        if (albumId != null) MarkedName("album", albumId, title, Modifier.padding(top = 6.dp), fontSize = 13.sp)
        else Text(title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 6.dp))
        if (sub != null) {
            Text(sub, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
    }
}

@Composable
fun TrackRow(t: Track, showNumber: Boolean, showArt: Boolean, onClick: () -> Unit) {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val menu = LocalMenu.current
    val rank = player.ranks[t.id]
    val isCurrent = player.current?.id == t.id
    Row(
        Modifier.fillMaxWidth().height(60.dp).tapOrHold(onClick) { menu(MenuTarget.TrackT(t)) }.padding(horizontal = 16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        if (showNumber) {
            Text((t.number ?: 0).toString(), color = cs.onSurfaceVariant, fontSize = 13.sp, modifier = Modifier.width(28.dp))
        }
        if (showArt) {
            Art(t.thumb, 44.dp, 8.dp)
            Spacer(Modifier.width(12.dp))
        }
        Column(Modifier.weight(1f)) {
            Text(
                t.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis,
                color = if (isCurrent) LocalAccentText.current else cs.onSurface,
            )
            Text(
                listOfNotNull(t.artist, t.album).joinToString(" · "), fontSize = 12.sp, color = cs.onSurfaceVariant,
                maxLines = 1, overflow = TextOverflow.Ellipsis,
            )
        }
        if (t.id in Downloads.have) PrexGlyph(Ic.Download, 14.dp, LocalAccentText.current, Modifier.padding(start = 6.dp))
        if (rank != null && (rank.plays > 0 || rank.tier == "avoid")) {
            RankIcon(rank, 22.dp, Modifier.padding(horizontal = 8.dp))
        }
        Text(fmt(t.duration_s), color = cs.onSurfaceVariant, fontSize = 13.sp)
    }
}

/** Loads a list once per key and shows a spinner or an error. */
@Composable
fun <T> Loaded(load: suspend () -> List<T>, key: Any, content: @Composable (List<T>) -> Unit) {
    var state by remember(key) { mutableStateOf<Result<List<T>>?>(null) }
    LaunchedEffect(key) { state = runCatching { load() } }
    val s = state
    when {
        s == null -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        s.isFailure -> Column(Modifier.padding(16.dp)) {
            Text("Could not load: ${s.exceptionOrNull()?.message}")
            Text("Check the backend address and key in Settings.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        else -> content(s.getOrThrow())
    }
}

@Composable
fun TopBar(title: String, onBack: (() -> Unit)? = null, trailing: (@Composable () -> Unit)? = null) {
    Row(Modifier.fillMaxWidth().height(56.dp).padding(horizontal = 8.dp), verticalAlignment = Alignment.CenterVertically) {
        if (onBack != null) {
            Box(Modifier.size(44.dp).clickable(onClick = onBack), contentAlignment = Alignment.Center) { Text("‹", fontSize = 30.sp) }
        } else {
            Spacer(Modifier.width(8.dp))
        }
        Text(title, fontSize = if (onBack == null) 28.sp else 20.sp, fontWeight = FontWeight.Bold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f))
        trailing?.invoke()
    }
}

@Composable
fun Spacer16() = Spacer(Modifier.height(16.dp))

@Composable
fun Arrange() = Arrangement.spacedBy(10.dp)

/** Four different album covers in a 2x2 grid (falls back to one cover). */
@Composable
fun Collage(thumbs: List<String?>, size: Dp, radius: Dp = 14.dp) {
    val t = thumbs.filterNotNull().distinct().take(4)
    if (t.size < 4) { Art(t.firstOrNull(), size, radius); return }
    val half = size / 2
    Column(Modifier.size(size).clip(RoundedCornerShape(radius))) {
        Row { Art(t[0], half, 0.dp); Art(t[1], half, 0.dp) }
        Row { Art(t[2], half, 0.dp); Art(t[3], half, 0.dp) }
    }
}


/** The "I have backed up my music folder" tick, remembered on the phone so it only needs ticking once. */
class BackupTick(private val sp: android.content.SharedPreferences) {
    private val st = mutableStateOf(sp.getBoolean("backup_ok", false))
    var value: Boolean
        get() = st.value
        set(v) { st.value = v; sp.edit().putBoolean("backup_ok", v).apply() }
    operator fun getValue(thisRef: Any?, property: kotlin.reflect.KProperty<*>): Boolean = value
    operator fun setValue(thisRef: Any?, property: kotlin.reflect.KProperty<*>, v: Boolean) { value = v }
}

@Composable
fun rememberBackup(): BackupTick {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    return remember { BackupTick(ctx.getSharedPreferences("pmp_state", android.content.Context.MODE_PRIVATE)) }
}

/** A thin A–Z strip down the right edge. Tap or drag on it to jump to a letter. */
@Composable
fun LetterRail(letters: List<Char>, modifier: Modifier = Modifier, onPick: (Char) -> Unit) {
    if (letters.size < 2) return
    var h by remember { mutableStateOf(1) }
    val pick = { y: Float -> onPick(letters[(y / h * letters.size).toInt().coerceIn(0, letters.size - 1)]) }
    Column(
        modifier.fillMaxHeight().padding(vertical = 8.dp).width(22.dp)
            .onSizeChanged { h = it.height.coerceAtLeast(1) }
            .pointerInput(letters) { detectTapGestures { pick(it.y) } }
            .pointerInput(letters) { detectVerticalDragGestures { c, _ -> pick(c.position.y) } },
        verticalArrangement = Arrangement.SpaceEvenly,
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        letters.forEach { Text(it.toString(), fontSize = 10.sp, fontWeight = FontWeight.Bold, color = LocalAccentText.current) }
    }
}
