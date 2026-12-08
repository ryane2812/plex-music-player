package com.ryane.plexplayer

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.requiredWidth
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.scale
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.zIndex
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.unit.Density
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Where we are on the TV. */
sealed interface TvDest {
    data object Home : TvDest
    data object Artists : TvDest
    data object Albums : TvDest
    data object Playlists : TvDest
    data object Search : TvDest
    data object Settings : TvDest
    data object NowPlaying : TvDest
    data object Queue : TvDest
    data class ArtistD(val a: Artist) : TvDest
    data class AlbumD(val a: Album) : TvDest
    data class PlaylistD(val p: Playlist) : TvDest
}

/** Anything the remote can land on: shows a bright ring and grows a little when focused. */
@Composable
fun Modifier.tvFocus(onClick: () -> Unit, shape: androidx.compose.ui.graphics.Shape = RoundedCornerShape(14.dp)): Modifier {
    var focused by remember { mutableStateOf(false) }
    val cs = MaterialTheme.colorScheme
    return this
        .scale(if (focused) 1.06f else 1f)
        .clip(shape)
        .border(if (focused) 4.dp else 0.dp, if (focused) cs.primary else Color.Transparent, shape)
        .onFocusChanged { focused = it.isFocused }
        .clickable(onClick = onClick)
}

@Composable
fun TvTile(thumb: String?, title: String, sub: String?, onClick: () -> Unit) {
    Column(Modifier.width(190.dp).padding(6.dp).tvFocus(onClick).padding(6.dp)) {
        Art(thumb, 178.dp, 10.dp)
        Text(title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(top = 6.dp))
        if (!sub.isNullOrBlank()) Text(sub, fontSize = 12.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun TvButton(text: String, big: Boolean = false, selected: Boolean = false, pad: Int = 0, w: Int = 0, icon: Ic? = null, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    Box(
        Modifier.height(if (big) 72.dp else 56.dp).then(if (w > 0) Modifier.width(w.dp) else Modifier).background(if (selected) LocalAccent.current.brush else androidx.compose.ui.graphics.SolidColor(cs.surfaceVariant), RoundedCornerShape(36.dp))
            .tvFocus(onClick, RoundedCornerShape(36.dp)).padding(horizontal = if (w > 0) 0.dp else if (pad > 0) pad.dp else if (big) 36.dp else 26.dp),
        contentAlignment = Alignment.Center,
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            if (icon != null) {
                if (selected) PrexGlyph(icon, if (big) 30.dp else 24.dp) else PrexIcon(icon, if (big) 40.dp else 32.dp)
                Spacer(Modifier.width(10.dp))
            }
            Text(text, fontSize = if (big) 26.sp else 18.sp, fontWeight = FontWeight.SemiBold, color = if (selected) DarkInk else cs.onSurface)
        }
    }
}

/** A round icon-only control. */
@Composable
fun TvIconButton(ic: Ic, size: Int = 56, active: Boolean = false, onClick: () -> Unit) {
    PrexIcon(ic, size.dp, Modifier.tvFocus(onClick, RoundedCornerShape((size / 2).dp)), active)
}

@Composable
fun TvTrackRow(t: Track, n: Int?, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().padding(vertical = 2.dp).tvFocus(onClick, RoundedCornerShape(10.dp)).padding(horizontal = 14.dp, vertical = 10.dp), verticalAlignment = Alignment.CenterVertically) {
        if (n != null) Text("$n", fontSize = 16.sp, modifier = Modifier.width(44.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
        Art(t.thumb, 48.dp, 6.dp)
        Spacer(Modifier.width(14.dp))
        Column(Modifier.weight(1f)) {
            Text(t.title, fontSize = 18.sp, fontWeight = FontWeight.Medium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(listOfNotNull(t.artist, t.album).joinToString(" · "), fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Text(fmt(t.duration_s), fontSize = 14.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
fun TvShell(
    prefs: Prefs, light: Boolean, accent: Int, ground: Int,
    onLight: (Boolean) -> Unit, onAccent: (Int) -> Unit, onBackground: (Int) -> Unit, onApi: (String, String) -> Unit,
) {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val stack = remember { mutableStateListOf<TvDest>(if (prefs.baseUrl.isBlank()) TvDest.Settings else TvDest.Home) }
    val dest = stack.last()
    fun go(d: TvDest) { stack.add(d) }
    fun top(d: TvDest) { stack.clear(); stack.add(d) }
    BackHandler(enabled = stack.size > 1) { stack.removeAt(stack.lastIndex) }
    val play: (List<Track>, Int, String) -> Unit = { l, i, s -> if (l.isNotEmpty()) { player.playQueue(l, i, s) } }

    val d0 = LocalDensity.current
    CompositionLocalProvider(LocalDensity provides Density(d0.density * 0.82f, d0.fontScale)) {
    Column(Modifier.fillMaxSize()) {
        UpdateBanner()
        Row(Modifier.weight(1f).fillMaxWidth()) {
            // left rail: a slim icon bar that opens out while the remote is on it
            var railOpen by remember { mutableStateOf(false) }
            Box(Modifier.width(64.dp).fillMaxHeight().zIndex(1f)) {
                Column(
                    Modifier.requiredWidth(if (railOpen) 200.dp else 64.dp).fillMaxHeight().background(cs.surface)
                        .onFocusChanged { railOpen = it.hasFocus }.padding(6.dp),
                    verticalArrangement = Arrangement.spacedBy(6.dp),
                ) {
                    Row(Modifier.padding(6.dp), verticalAlignment = Alignment.CenterVertically) {
                        PrexIcon(Ic.Music, 32.dp)
                        if (railOpen) Text("  Prex", fontSize = 24.sp, fontWeight = FontWeight.Bold, color = cs.primary)
                    }
                    listOf(
                        Triple(Ic.Home, "Home", TvDest.Home), Triple(Ic.Artist, "Artists", TvDest.Artists), Triple(Ic.Album, "Albums", TvDest.Albums),
                        Triple(Ic.List, "Playlists", TvDest.Playlists), Triple(Ic.Search, "Search", TvDest.Search),
                        Triple(Ic.Music, "Now playing", TvDest.NowPlaying), Triple(Ic.Settings, "Settings", TvDest.Settings),
                    ).forEach { (icon, name, d) ->
                        Row(
                            Modifier.fillMaxWidth().background(if (dest == d) cs.surfaceVariant else Color.Transparent, RoundedCornerShape(10.dp))
                                .tvFocus({ top(d) }, RoundedCornerShape(10.dp)).padding(horizontal = 12.dp, vertical = 12.dp),
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            PrexIcon(icon, 32.dp)
                            if (railOpen) Text("  " + name, fontSize = 18.sp, fontWeight = if (dest == d) FontWeight.Bold else FontWeight.Medium, maxLines = 1, softWrap = false)
                        }
                    }
                }
            }
            Box(Modifier.weight(1f).fillMaxHeight().padding(24.dp)) {
                when (val d = dest) {
                    TvDest.Home -> TvHome(play, { go(TvDest.AlbumD(it)) }, { go(TvDest.PlaylistD(it)) }, { go(TvDest.NowPlaying) })
                    TvDest.Artists -> TvGrid({ it.artists().sortedBy { a -> a.name.lowercase() } }, "artists") { a -> TvTile(a.thumb, a.name, null) { go(TvDest.ArtistD(a)) } }
                    TvDest.Albums -> TvGrid({ it.albums().sortedBy { a -> a.title.lowercase() } }, "albums") { a -> TvTile(a.thumb, a.title, a.artist) { go(TvDest.AlbumD(a)) } }
                    TvDest.Playlists -> TvGrid({ it.playlists() }, "playlists") { p -> TvTile(p.thumb, p.title, "${p.count} songs") { go(TvDest.PlaylistD(p)) } }
                    TvDest.Search -> SearchScreen({ go(TvDest.ArtistD(it)) }, { go(TvDest.AlbumD(it)) }, play)
                    TvDest.NowPlaying -> TvNowPlaying { go(TvDest.Queue) }
                    TvDest.Queue -> TvQueue()
                    TvDest.Settings -> SettingsScreen(prefs, light, accent, ground, onLight, onAccent, onBackground, onApi, null, {}, {}, {}, {})
                    is TvDest.ArtistD -> TvGrid({ it.artistAlbums(d.a.id) }, "artist:${d.a.id}", d.a.name, "artist" to d.a.id) { a -> TvTile(a.thumb, a.title, a.year?.toString()) { go(TvDest.AlbumD(a)) } }
                    is TvDest.AlbumD -> TvTrackList(d.a.title, d.a.artist, d.a.thumb, true, { it.albumTracks(d.a.id) }, "album:${d.a.id}", play, "album" to d.a.id)
                    is TvDest.PlaylistD -> TvTrackList(d.p.title, "${d.p.count} songs", d.p.thumb, false, { it.playlistTracks(d.p.id) }, "playlist:${d.p.id}", play)
                }
            }
            // right panel: what's playing, with remote-friendly controls (keeps the whole height free for scrolling pages)
            val cur = player.current
            if (cur != null && dest != TvDest.NowPlaying) {
                Column(Modifier.width(250.dp).fillMaxHeight().background(cs.surface).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                    Art(cur.thumb, 226.dp, 12.dp)
                    Text(cur.title, fontSize = 17.sp, fontWeight = FontWeight.SemiBold, maxLines = 2, overflow = TextOverflow.Ellipsis, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                    Text(cur.artist ?: "", fontSize = 14.sp, color = cs.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis, textAlign = androidx.compose.ui.text.style.TextAlign.Center)
                    val rk = player.ranks[cur.id]
                    val like = rk?.manual == "like"
                    val never = rk?.manual == "never"
                    // every row is centred on the play button
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally)) {
                        TvIconButton(Ic.Prev, 56) { player.previous() }
                        TvIconButton(if (player.isPlaying) Ic.Pause else Ic.Play, 56) { player.toggle() }
                        TvIconButton(Ic.Next, 56) { player.next() }
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally)) {
                        TvButton("Queue", w = 108, icon = Ic.List) { go(TvDest.Queue) }
                        TvButton("Open", w = 108, icon = Ic.Music) { go(TvDest.NowPlaying) }
                    }
                    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp, Alignment.CenterHorizontally)) {
                        TvButton("Like", selected = like, w = 108, icon = Ic.Heart) { player.setFeedback(cur, !like, false) }
                        TvButton("Never", selected = never, w = 108, icon = Ic.Block) { player.setFeedback(cur, false, !never); if (!never) player.next() }
                    }
                }
            }
        }
    }
    }
}

@Composable
fun <T> TvGrid(load: suspend (Api) -> List<T>, key: Any, title: String? = null, radio: Pair<String, String>? = null, tile: @Composable (T) -> Unit) {
    val api = LocalApi.current
    Column {
        if (title != null) Text(title, fontSize = 30.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(bottom = 12.dp))
        if (radio != null) TvRadioButton(radio.first, radio.second, Modifier.padding(bottom = 12.dp))
        Loaded({ load(api) }, key) { list ->
            LazyVerticalGrid(GridCells.Adaptive(190.dp), contentPadding = androidx.compose.foundation.layout.PaddingValues(bottom = 24.dp)) {
                items(list.size) { i -> tile(list[i]) }
            }
        }
    }
}

/** Endless songs that sound like this album or artist. */
@Composable
fun TvRadioButton(kind: String, id: String, modifier: Modifier = Modifier) {
    val player = LocalPlayer.current
    val scope = rememberCoroutineScope()
    var note by remember { mutableStateOf("") }
    Column(modifier) {
        TvButton(if (note == "…") "Starting…" else "Radio", icon = Ic.Radio) {
            note = "…"
            scope.launch { note = runCatching { player.startRadio(kind, id) }.fold({ "" }, { "Radio failed: ${it.message}" }) }
        }
        if (note.isNotEmpty() && note != "…") Text(note, fontSize = 13.sp, color = MaterialTheme.colorScheme.error)
    }
}

@Composable
fun TvTrackList(title: String, sub: String?, thumb: String?, numbered: Boolean, load: suspend (Api) -> List<Track>, key: Any, play: (List<Track>, Int, String) -> Unit, radio: Pair<String, String>? = null) {
    val api = LocalApi.current
    Loaded({ load(api) }, key) { tracks ->
        Row(Modifier.fillMaxSize()) {
            Column(Modifier.width(300.dp).padding(end = 24.dp)) {
                Art(thumb, 280.dp, 14.dp)
                Text(title, fontSize = 26.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(top = 14.dp))
                if (!sub.isNullOrBlank()) Text(sub, fontSize = 16.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Spacer(Modifier.height(18.dp))
                TvButton("Play", big = true, selected = true, icon = Ic.Play) { play(tracks, 0, title) }
                Spacer(Modifier.height(12.dp))
                TvButton("Shuffle") { play(tracks.shuffled(), 0, title) }
                if (radio != null) { Spacer(Modifier.height(12.dp)); TvRadioButton(radio.first, radio.second) }
            }
            LazyColumn(Modifier.weight(1f)) {
                itemsIndexed(tracks) { i, t -> TvTrackRow(t, if (numbered) (t.number ?: (i + 1)) else null) { play(tracks, i, title) } }
            }
        }
    }
}

@Composable
fun TvHome(play: (List<Track>, Int, String) -> Unit, onAlbum: (Album) -> Unit, onPlaylist: (Playlist) -> Unit, onNowPlaying: () -> Unit) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val scope = rememberCoroutineScope()
    var playlists by remember { mutableStateOf<List<Playlist>>(emptyList()) }
    var albums by remember { mutableStateOf<List<Album>>(emptyList()) }
    var msg by remember { mutableStateOf("") }
    var days by remember { mutableStateOf<List<DayList>>(emptyList()) }
    LaunchedEffect(api) {   // checked again now and then, so one saved on the computer appears without reopening Home
        while (true) {
            runCatching { days = api.dayPlaylists() }
            kotlinx.coroutines.delay(30_000)
        }
    }
    LaunchedEffect(Unit) {
        playlists = runCatching { api.playlists() }.getOrDefault(emptyList())
        albums = runCatching { api.recentAlbums() }.getOrDefault(emptyList())
    }
    LazyColumn(Modifier.fillMaxSize()) {
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp), modifier = Modifier.padding(bottom = 18.dp)) {
                TvButton("Shuffle library", big = true, selected = true, icon = Ic.Shuffle) {
                    scope.launch { runCatching { api.randomTracks() }.onSuccess { play(it, 0, "Shuffle library") }.onFailure { msg = "Could not reach the server: ${it.message}" } }
                }
                TvButton("Daily Mix", big = true) {
                    scope.launch {
                        runCatching { api.mixLatest().mix?.tracks ?: emptyList() }
                            .onSuccess { if (it.isEmpty()) msg = "No Daily Mix yet." else play(it, 0, "Daily Mix") }
                            .onFailure { msg = "Could not reach the server: ${it.message}" }
                    }
                }
                TvButton("Forgotten favorites", big = true, icon = Ic.Heart) {
                    scope.launch {
                        runCatching { api.forgotten() }
                            .onSuccess { if (it.tracks.isEmpty()) msg = "No forgotten favorites yet." else play(it.tracks, 0, it.title) }
                            .onFailure { msg = "Could not reach the server: ${it.message}" }
                    }
                }
                if (player.current != null) TvButton("Now playing", big = true) { onNowPlaying() }
            }
            if (msg.isNotEmpty()) Text(msg, color = MaterialTheme.colorScheme.error, modifier = Modifier.padding(bottom = 8.dp))
        }
        if (days.isNotEmpty()) {
            item { Text("Saved for today", fontSize = 22.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(vertical = 10.dp)) }
            item { LazyRow { items(days.size) { i -> val d = days[i]; TvTile(d.tracks.firstOrNull()?.thumb, d.title, "${d.tracks.size} songs") { play(d.tracks, 0, d.title) } } } }
        }
        item { AskAiCard(onReady = onNowPlaying) { tracks, title -> if (tracks.isNotEmpty()) play(tracks, 0, title) } }
        if (player.recent.isNotEmpty()) {
            item { Text("Recently played", fontSize = 22.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(vertical = 10.dp)) }
            item { LazyRow { items(player.recent.size) { i -> val t = player.recent[i]; TvTile(t.thumb, t.title, t.artist) { play(player.recent, i, "Recently played") } } } }
        }
        if (playlists.isNotEmpty()) {
            item { Text("Your playlists", fontSize = 22.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(vertical = 10.dp)) }
            item { LazyRow { items(playlists.size) { i -> val p = playlists[i]; TvTile(p.thumb, p.title, "${p.count} songs") { onPlaylist(p) } } } }
        }
        if (albums.isNotEmpty()) {
            item { Text("Recently added", fontSize = 22.sp, fontWeight = FontWeight.Bold, modifier = Modifier.padding(vertical = 10.dp)) }
            item { LazyRow { items(albums.size) { i -> val a = albums[i]; TvTile(a.thumb, a.title, a.artist) { onAlbum(a) } } } }
        }
    }
}

@Composable
fun TvNowPlaying(onQueue: () -> Unit = {}) {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val t = player.current
    LaunchedEffect(Unit) { while (true) { player.tick(); delay(500) } }
    if (t == null) { Text("Nothing playing yet. Pick something from Home.", fontSize = 22.sp, color = cs.onSurfaceVariant); return }
    val rank = player.ranks[t.id]
    val isLike = rank?.manual == "like"
    val isNever = rank?.manual == "never"
    Row(Modifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
        Art(t.thumb, 300.dp, 16.dp)
        Spacer(Modifier.width(32.dp))
        Column(Modifier.weight(1f)) {
            Text(player.source.uppercase(), fontSize = 14.sp, color = cs.onSurfaceVariant)
            Text(t.title, fontSize = 32.sp, lineHeight = 38.sp, fontWeight = FontWeight.Bold, maxLines = 2, overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(vertical = 6.dp))
            Text(t.artist ?: "", fontSize = 22.sp, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(t.album ?: "", fontSize = 16.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, color = cs.onSurfaceVariant)
            Spacer(Modifier.height(24.dp))
            val dur = if (player.durationMs > 0) player.durationMs else (t.duration_s * 1000).toLong()
            LinearProgressIndicator(progress = { if (dur > 0) (player.positionMs.toFloat() / dur).coerceIn(0f, 1f) else 0f }, modifier = Modifier.fillMaxWidth().height(8.dp))
            Row(Modifier.fillMaxWidth().padding(top = 6.dp), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(fmt(player.positionMs / 1000.0), fontSize = 14.sp, color = cs.onSurfaceVariant)
                Text(fmt(dur / 1000.0), fontSize = 14.sp, color = cs.onSurfaceVariant)
            }
            Spacer(Modifier.height(24.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                TvIconButton(Ic.Prev, 56) { player.previous() }
                TvIconButton(if (player.isPlaying) Ic.Pause else Ic.Play, 76) { player.toggle() }
                TvIconButton(Ic.Next, 56) { player.next() }
            }
            Row(Modifier.padding(top = 12.dp), horizontalArrangement = Arrangement.spacedBy(14.dp), verticalAlignment = Alignment.CenterVertically) {
                TvIconButton(Ic.Heart, 56, active = isLike) { player.setFeedback(t, !isLike, false) }
                TvIconButton(Ic.Block, 56, active = isNever) { player.setFeedback(t, false, !isNever); if (!isNever) player.next() }
                TvButton("Queue", icon = Ic.List) { onQueue() }
            }
        }
    }
}

@Composable
fun TvQueue() {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val q = player.queue
    if (q.isEmpty()) { Text("The queue is empty.", fontSize = 22.sp, color = cs.onSurfaceVariant); return }
    val state = androidx.compose.foundation.lazy.rememberLazyListState(maxOf(0, player.index - 1))
    Column {
        Text("Queue", fontSize = 30.sp, fontWeight = FontWeight.Bold)
        Text("${q.size} songs. Press OK on one to jump to it. Now playing is highlighted.", fontSize = 14.sp, color = cs.onSurfaceVariant, modifier = Modifier.padding(bottom = 10.dp))
        LazyColumn(state = state) {
            itemsIndexed(q) { i, t ->
                Box(Modifier.background(if (i == player.index) cs.surfaceVariant else Color.Transparent, RoundedCornerShape(10.dp))) {
                    TvTrackRow(t, i + 1) { player.jumpTo(i) }
                }
            }
        }
    }
}
