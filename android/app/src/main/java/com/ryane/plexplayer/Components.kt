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
        val url = api.artUrl(thumb, px.coerceAtLeast(64))
        if (url != null) {
            AsyncImage(
                model = url, contentDescription = null, imageLoader = LocalLoader.current,
                contentScale = ContentScale.Crop, modifier = Modifier.fillMaxSize(),
            )
        }
    }
}

@Composable
fun PillChip(text: String, selected: Boolean, modifier: Modifier = Modifier, enabled: Boolean = true, icon: Ic? = null, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val shape = RoundedCornerShape(22.dp)
    var focused by remember { mutableStateOf(false) }
    Box(
        modifier.height(44.dp).alpha(if (enabled) 1f else 0.4f).clip(shape)
            .background(if (selected) cs.primary else Color.Transparent)
            .border(if (focused) 3.dp else 1.dp, if (focused) cs.tertiary else if (selected) cs.primary else cs.outline, shape)
            .onFocusChanged { focused = it.isFocused }
            .clickable(enabled = enabled, onClick = onClick),
        contentAlignment = Alignment.Center,
    ) {
        androidx.compose.foundation.layout.Row(Modifier.padding(horizontal = 14.dp), verticalAlignment = Alignment.CenterVertically) {
            if (icon != null) { PrexIcon(icon, 24.dp, active = selected); androidx.compose.foundation.layout.Spacer(Modifier.width(8.dp)) }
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

/** "😍 " in front of an album or artist name when its songs have been played (faded: it is suggested, not set by you). */
@Composable
fun groupEmoji(kind: String, id: String): String {
    val r = LocalPlayer.current.groupRanks["$kind:$id"]
    if (r == null) return ""
    // 🔞 = some of its songs are flagged "needs explicit version"
    return (if (r.explicit > 0) "🔞 " else "") + (if (r.plays > 0) r.emoji + " " else "")
}

@Composable
fun Tile(thumb: String?, title: String, sub: String?, onHold: (() -> Unit)? = null, emoji: String = "", onClick: () -> Unit) {
    Column(Modifier.width(100.dp).tapOrHold(onClick) { onHold?.invoke() }) {
        Art(thumb, 100.dp, 12.dp)
        Text(emoji + title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 6.dp))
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
        if (rank != null && (rank.plays > 0 || rank.tier == "avoid")) {
            // Full strength = you set it with the buttons; faded = the automatic suggestion.
            Text(rank.emoji, fontSize = 18.sp, modifier = Modifier.padding(horizontal = 8.dp).alpha(if (rank.manual != null) 1f else 0.45f))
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
