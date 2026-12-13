package com.ryane.plexplayer

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import kotlinx.coroutines.launch
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

@Composable
fun HomeScreen(
    recent: List<Track>,
    mixStyle: String,
    onMixStyle: (String) -> Unit,
    onSettings: () -> Unit,
    onOpenMix: () -> Unit,
    onAlbum: (Album) -> Unit,
    onPlaylist: (Playlist) -> Unit,
    onPlayTracks: (List<Track>, Int) -> Unit,
    onDownloads: () -> Unit,
) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    var playlists by remember { mutableStateOf<List<Playlist>>(emptyList()) }
    var albums by remember { mutableStateOf<List<Album>>(emptyList()) }
    val player = LocalPlayer.current
    val menu = LocalMenu.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var mixResp by remember { mutableStateOf<MixResp?>(null) }
    var reloadTick by remember { mutableStateOf(0) }
    var days by remember { mutableStateOf<List<DayList>>(emptyList()) }
    LaunchedEffect(api) {   // checked again now and then, so one saved on the computer appears without reopening Home
        while (true) {
            runCatching { days = api.dayPlaylists() }
            kotlinx.coroutines.delay(30_000)
        }
    }
    LaunchedEffect(api) {
        runCatching { playlists = api.playlists() }
        runCatching { albums = api.recentAlbums() }
    }
    var mixOffline by remember { mutableStateOf(false) }
    LaunchedEffect(api, reloadTick) {
        // Keeps checking while Home is open: fast while a mix is being made, every 10 s while the server can't be
        // reached (Tailscale off, no signal), and every 30 s otherwise so a mix made overnight or on the computer appears.
        if (reloadTick > 0) kotlinx.coroutines.delay(1500)
        while (true) {
            val got = runCatching { api.mixLatest() }
            got.onSuccess { mixResp = it; mixOffline = false }.onFailure { mixOffline = true }   // keep the last mix we had
            val r = got.getOrNull()
            kotlinx.coroutines.delay(
                when {
                    r == null -> 10_000L
                    r.generating -> 4_000L
                    else -> 30_000L
                }
            )
        }
    }
    val ink = DarkInk

    LazyColumn(Modifier.fillMaxWidth()) {
        item {
            TopBar("Home", trailing = {
                PrexIcon(Ic.Settings, 44.dp, Modifier.clip(RoundedCornerShape(22.dp)).clickable(onClick = onSettings))
            })
        }
        item {
            val mix = mixResp?.mix
            val busy = mixResp?.generating == true
            val subtitle = when {
                busy -> "Generating your mix…"
                mix == null && mixOffline -> "Can't reach the server. Check Tailscale; retrying…"
                mix == null && mixResp == null -> "Loading…"
                mix == null -> "Not generated yet"
                else -> "${mix.tracks.size} tracks · ${styleName(mix.style)}" +
                    (if (mix.source == "fallback") (if (mix.note?.contains("ranked picks") == true) " · best-ranked songs (model failed)" else " · reused from yesterday") else "") + " · ${mix.day}" + (if (mixOffline) " · offline" else "")
            }
            var shuffling by remember { mutableStateOf(false) }
            Row(Modifier.padding(horizontal = 16.dp).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Box(
                Modifier.weight(0.8f).height(184.dp).clip(RoundedCornerShape(22.dp)).background(cs.surface)
                    .border(1.dp, cs.outlineVariant, RoundedCornerShape(22.dp))
                    .clickable(enabled = !shuffling) {
                        shuffling = true
                        scope.launch {
                            runCatching { api.randomTracks() }.onSuccess { if (it.isNotEmpty()) player.playQueue(it, 0, "Shuffle library") }
                            shuffling = false
                        }
                    }.padding(16.dp),
            ) {
                Column(Modifier.align(Alignment.TopStart)) {
                    Text("EVERYTHING", fontSize = 12.sp, fontWeight = FontWeight.SemiBold, color = cs.onSurfaceVariant)
                    Text("Shuffle library", fontSize = 24.sp, fontWeight = FontWeight.Bold)
                    Text(if (shuffling) "Picking songs…" else "A random mix of all your music", fontSize = 12.sp, color = cs.onSurfaceVariant)
                }
                PrexIcon(Ic.Shuffle, 56.dp, Modifier.align(Alignment.BottomStart))
            }
            Box(
                Modifier.weight(1.2f).height(184.dp)
                    .clip(RoundedCornerShape(22.dp)).background(LocalAccent.current.brush).clickable(enabled = mix != null, onClick = onOpenMix).padding(16.dp),
            ) {
                Column(Modifier.align(Alignment.TopStart).fillMaxWidth()) {
                    Text("MADE FOR YOU", color = ink, fontSize = 12.sp, fontWeight = FontWeight.SemiBold)
                    Text("Daily Mix", color = ink, fontSize = 26.sp, fontWeight = FontWeight.Bold)
                    Text(subtitle, color = ink, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                }
                val playable = mix != null && mix.tracks.isNotEmpty()
                Row(Modifier.align(Alignment.BottomStart), verticalAlignment = Alignment.CenterVertically) {
                    PrexIcon(
                        Ic.Play, 48.dp,
                        Modifier.alpha(if (playable) 1f else 0.45f).clip(RoundedCornerShape(24.dp))
                            .clickable(enabled = playable) { mix?.let { player.playQueue(it.tracks, 0, "Daily Mix") } },
                    )
                    Spacer(Modifier.width(10.dp))
                    Box(
                        Modifier.height(44.dp).alpha(if (playable || (!busy && !mixOffline && mixResp != null)) 1f else 0.45f).clip(RoundedCornerShape(22.dp))
                            .border(2.dp, ink, RoundedCornerShape(22.dp))
                            .clickable(enabled = playable || (!busy && !mixOffline && mixResp != null)) {
                                if (playable) mix?.let { player.playQueue(it.tracks.shuffled(), 0, "Daily Mix") }
                                else scope.launch { runCatching { api.mixGenerate() }; reloadTick++ }
                            }
                            .padding(horizontal = 12.dp),
                        contentAlignment = Alignment.Center,
                    ) { Text(if (playable) "Shuffle" else "Generate now", color = ink, fontSize = 14.sp, fontWeight = FontWeight.SemiBold) }
                }
            }
            }
        }
        item {
            val n = Downloads.have.size
            PillChip(if (n == 0) "Downloads" else "Downloads · $n songs", false,
                Modifier.padding(start = 16.dp, end = 16.dp, top = 12.dp).fillMaxWidth(), icon = Ic.Download, onClick = onDownloads)
        }
        if (days.isNotEmpty()) {
            item { SectionTitle("Saved for today") }
            item {
                LazyRow(contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(days.size) { i ->
                        val d = days[i]
                        Tile(d.tracks.firstOrNull()?.thumb, d.title, "${d.tracks.size} songs") { player.playQueue(d.tracks, 0, d.title) }
                    }
                }
            }
        }
        item {
            val lr = mixResp?.last_run
            if (lr != null && !lr.ok && mixResp?.generating != true) {
                Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp)) {
                    Text("Last Daily Mix run failed: ${lr.error ?: "unknown error"}", color = cs.error, fontSize = 12.sp)
                    if (!lr.reply.isNullOrBlank()) {
                        Text("Model replied: ${lr.reply.take(160)}", color = cs.onSurfaceVariant, fontSize = 11.sp)
                    }
                }
            }
            Row(Modifier.padding(horizontal = 16.dp, vertical = 14.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillChip("Mostly familiar", mixStyle == "familiar", Modifier.weight(1f)) { onMixStyle("familiar") }
                PillChip("Balanced", mixStyle == "balanced", Modifier.weight(1f)) { onMixStyle("balanced") }
                PillChip("Exploratory", mixStyle == "exploratory", Modifier.weight(1f)) { onMixStyle("exploratory") }
            }
            PillChip(
                if (mixResp?.generating == true) "Generating…" else "Generate new ${styleName(mixStyle).lowercase()} mix",
                false, Modifier.padding(horizontal = 16.dp).fillMaxWidth(),
            ) {
                if (mixResp?.generating != true) scope.launch { runCatching { api.mixGenerate() }; reloadTick++ }
            }
            ForgottenPill(Modifier.padding(horizontal = 16.dp, vertical = 8.dp).fillMaxWidth()) { tracks, title -> player.playQueue(tracks, 0, title) }
            AskAiCard { tracks, title -> if (tracks.isNotEmpty()) player.playQueue(tracks, 0, title) }
        }
        if (recent.isNotEmpty()) {
            item { SectionTitle("Recently played") }
            item {
                LazyRow(contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(recent.size) { i ->
                        val t = recent[i]
                        Tile(t.thumb, t.title, t.artist, { menu(MenuTarget.TrackT(t)) }) { onPlayTracks(recent, i) }
                    }
                }
            }
        }
        if (playlists.isNotEmpty()) {
            item { SectionTitle("Your playlists") }
            item {
                LazyRow(contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(playlists, key = { it.id }) { p ->
                        Tile(p.thumb, p.title, "${p.count} songs", { menu(MenuTarget.PlaylistT(p)) }) { onPlaylist(p) }
                    }
                }
            }
        }
        if (albums.isNotEmpty()) {
            item { LaunchedEffect(albums) { player.loadGroupRanks("album", albums.map { it.id }) }; SectionTitle("Recently added") }
            item {
                LazyRow(contentPadding = androidx.compose.foundation.layout.PaddingValues(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    items(albums, key = { it.id }) { a ->
                        Tile(a.thumb, a.title, a.artist, { menu(MenuTarget.AlbumT(a)) }, a.id) { onAlbum(a) }
                    }
                }
            }
        }
        item { Spacer(Modifier.height(16.dp)) }
    }
}

fun styleName(s: String) = when (s) {
    "familiar" -> "Mostly familiar"
    "exploratory" -> "Exploratory"
    else -> "Balanced"
}


/** Songs you loved or played a lot but have not played in months. */
@Composable
fun ForgottenPill(modifier: Modifier = Modifier, onPlay: (List<Track>, String) -> Unit) {
    val api = LocalApi.current
    val scope = rememberCoroutineScope()
    var note by remember { mutableStateOf("") }
    Column(modifier) {
        PillChip(if (note == "…") "Finding songs…" else "Forgotten favorites", false, Modifier.fillMaxWidth(), icon = Ic.Heart) {
            note = "…"
            scope.launch {
                note = runCatching { api.forgotten() }.fold(
                    { if (it.tracks.isEmpty()) "No forgotten favorites yet. It needs songs you played a lot or liked, not played for 6 months." else { onPlay(it.tracks, it.title); "" } },
                    { "Failed: ${it.message}" },
                )
            }
        }
        if (note.isNotEmpty() && note != "…") Text(note, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
