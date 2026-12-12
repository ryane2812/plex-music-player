package com.ryane.plexplayer

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyGridItemSpanScope
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items as gridItems
import androidx.compose.foundation.lazy.grid.itemsIndexed as gridItemsIndexed
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.remember
import androidx.compose.runtime.getValue
import androidx.compose.runtime.setValue
import kotlinx.coroutines.launch
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Starts endless songs that sound like an album or artist. */
@Composable
fun RadioPill(kind: String, id: String, modifier: Modifier = Modifier) {
    val player = LocalPlayer.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var note by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf("") }
    Column(modifier) {
        PillChip(if (note == "…") "Starting…" else "Radio", false, Modifier.fillMaxWidth(), icon = Ic.Music) {
            note = "…"
            scope.launch { note = runCatching { player.startRadio(kind, id) }.fold({ "" }, { "Radio failed: ${it.message}" }) }
        }
        if (note.isNotEmpty() && note != "…") Text(note, fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
    }
}

/** Artist Shuffle: all of an artist's songs (features and shared albums too) in random order. */
@Composable
fun ArtistShufflePill(artistId: String, name: String, modifier: Modifier = Modifier) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var note by androidx.compose.runtime.remember { androidx.compose.runtime.mutableStateOf("") }
    Column(modifier) {
        PillChip(if (note == "…") "Mixing…" else "Shuffle", false, Modifier.fillMaxWidth(), icon = Ic.Shuffle) {
            note = "…"
            scope.launch { note = runCatching { player.playQueue(api.artistShuffle(artistId), 0, name) }.fold({ "" }, { "Shuffle failed: ${it.message}" }) }
        }
        if (note.isNotEmpty() && note != "…") Text(note, fontSize = 12.sp, color = MaterialTheme.colorScheme.error)
    }
}

/** Album or playlist page: header, Play / Shuffle, and the track list with ranking icons. */
@Composable
fun TrackListScreen(
    title: String,
    subtitle: String?,
    thumb: String?,
    from: String,
    showNumbers: Boolean,
    load: suspend () -> List<Track>,
    onBack: () -> Unit,
    reloadKey: Any = Unit,
    extraHeader: (@Composable () -> Unit)? = null,
    albumId: String? = null,
    radio: Pair<String, String>? = null,
    dlKey: String? = null,
    artistLink: Artist? = null,
) {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    Column(Modifier.fillMaxWidth()) {
        TopBar(title, onBack)
        Loaded(load, listOf(title, reloadKey)) { tracks ->
            LaunchedEffect(tracks) { player.loadRanks(tracks.map { it.id }.take(500)) }
            LazyColumn {
                item {
                    Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                        if (thumb == null) Collage(tracks.map { it.thumb }, 120.dp, 14.dp) else Art(thumb, 120.dp, 14.dp)
                        Column(Modifier.padding(start = 16.dp)) {
                            if (albumId != null) Row(Modifier.padding(bottom = 4.dp)) { GroupMarks("album", albumId, 24.dp) }
                            Text(title, fontSize = 18.sp, fontWeight = FontWeight.Bold, maxLines = 2)
                            if (artistLink != null) {
                                val nav = LocalNav.current
                                Row(Modifier.height(40.dp).clickable { nav(Dest.ArtistD(artistLink)) }, verticalAlignment = Alignment.CenterVertically) {
                                    PrexIcon(Ic.Artist, 28.dp)
                                    Text(artistLink.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, color = LocalAccentText.current,
                                        maxLines = 1, modifier = Modifier.padding(start = 8.dp))
                                }
                            }
                            if (!subtitle.isNullOrBlank()) Text(subtitle, fontSize = 13.sp, color = cs.onSurfaceVariant)
                            Text("${tracks.size} songs", fontSize = 12.sp, color = cs.onSurfaceVariant)
                        }
                    }
                }
                if (extraHeader != null) item { extraHeader() }
                item {
                    Row(Modifier.padding(horizontal = 16.dp, vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        PillChip("Play", true, Modifier.weight(1f), icon = Ic.Play) { player.playQueue(tracks, 0, from) }
                        PillChip("Shuffle", false, Modifier.weight(1f)) { player.playQueue(tracks.shuffled(), 0, from) }
                        if (radio != null) RadioPill(radio.first, radio.second, Modifier.weight(1f))
                    }
                }
                if (dlKey != null) item {
                    // a saved Daily Mix is a snapshot of these songs, so tomorrow's mix gets its own Download button
                    val mixCopy = dlKey == "savedmix"
                    DownloadPill(
                        if (mixCopy) "savedmix:${tracks.map { it.id }.hashCode()}" else dlKey,
                        if (mixCopy) "$title, saved ${java.time.LocalDate.now()}" else title,
                        tracks, Modifier.padding(horizontal = 16.dp, vertical = 4.dp).fillMaxWidth(),
                    )
                }
                itemsIndexed(tracks, key = { i, t -> "$i-${t.id}" }) { i, t ->
                    TrackRow(t, showNumber = showNumbers, showArt = !showNumbers) { player.playQueue(tracks, i, from) }
                }
            }
        }
    }
}

@Composable
fun AlbumScreen(album: Album, onBack: () -> Unit) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    LaunchedEffect(album.id) { player.loadGroupRanks("album", listOf(album.id)) }
    TrackListScreen(
        albumId = album.id,
        title = album.title,
        // the artist is its own tappable line; it is only plain text when there is no artist page to open
        subtitle = listOfNotNull(album.artist.takeIf { album.artist_id == null }, album.year?.toString()).joinToString(" · "),
        artistLink = album.artist_id?.let { id -> album.artist?.let { name -> Artist(id, name, null) } },
        thumb = album.thumb, from = album.title, showNumbers = true,
        load = { runCatching { api.albumTracks(album.id) }.getOrElse { Downloads.group("album:${album.id}")?.tracks ?: throw it } },
        onBack = onBack, radio = "album" to album.id, dlKey = "album:${album.id}",
    )
}

@Composable
fun PlaylistScreen(p: Playlist, onBack: () -> Unit) {
    val api = LocalApi.current
    TrackListScreen(
        title = p.title, subtitle = null, thumb = p.thumb, from = p.title, showNumbers = false,
        load = { runCatching { api.playlistTracks(p.id) }.getOrElse { Downloads.group("playlist:${p.id}")?.tracks ?: throw it } },
        onBack = onBack, dlKey = "playlist:${p.id}",
    )
}

/** Albums, EPs or singles, judged by how many songs are in the library (or "EP" in the title). Same rule as the web. */
private fun releaseKind(a: Album, rules: ReleaseRules): String {
    val n = a.tracks
    return when {
        rules.ep_title && Regex("\\bEP\\b").containsMatchIn(a.title) -> "EPs"
        n == null || n > rules.ep_max -> "Albums"
        n > rules.single_max -> "EPs"
        else -> "Singles"
    }
}

/** One release on the artist page: the cover as wide as its column, then the title and year. */
@Composable
private fun AlbumCell(a: Album, sub: String, onClick: () -> Unit, onHold: () -> Unit) {
    Column(Modifier.fillMaxWidth().tapOrHold(onClick, onHold).padding(horizontal = 8.dp, vertical = 8.dp)) {
        BoxWithConstraints(Modifier.fillMaxWidth()) { Art(a.thumb, maxWidth, 10.dp) }
        MarkedName("album", a.id, a.title, Modifier.padding(top = 6.dp), fontSize = 14.sp, maxLines = 2)
        if (sub.isNotEmpty()) Text(sub, fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1,
            overflow = TextOverflow.Ellipsis)
    }
}

@Composable
fun ArtistScreen(artist: Artist, onBack: () -> Unit, onAlbum: (Album) -> Unit) {
    val api = LocalApi.current
    val menu = LocalMenu.current
    val player = LocalPlayer.current
    var rules by remember { androidx.compose.runtime.mutableStateOf(ReleaseRules()) }
    LaunchedEffect(api) { runCatching { api.releaseRules() }.onSuccess { rules = it } }
    Column(Modifier.fillMaxWidth()) {
        LaunchedEffect(artist.id) { player.loadGroupRanks("artist", listOf(artist.id)) }
        TopBar(artist.name, onBack) { GroupMarks("artist", artist.id, 26.dp) }
        Loaded({ listOf(api.artistAlbums(artist.id) to runCatching { api.credits(artist.id) }.getOrNull()) }, artist.id) { l ->
            val (own, cr) = l[0]
            // albums credited to several artists (e.g. by two of them) show under each of them
            val albums = (own + (cr?.shared_albums ?: emptyList())).sortedWith(compareBy({ it.year ?: 9999 }, { it.title.lowercase() }))
            val features = cr?.features ?: emptyList()
            LaunchedEffect(albums) { player.loadGroupRanks("album", albums.map { it.id }) }
            // a cover grid like the web: two across on a phone held upright, more when there is room
            LazyVerticalGrid(
                columns = GridCells.Adaptive(140.dp),
                modifier = Modifier.fillMaxSize(),
            ) {
                val full: LazyGridItemSpanScope.() -> GridItemSpan = { GridItemSpan(maxLineSpan) }
                item(key = "artist-radio", span = full) {
                    Row(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        ArtistShufflePill(artist.id, artist.name, Modifier.weight(1f))
                        RadioPill("artist", artist.id, Modifier.weight(1f))
                    }
                }
                listOf("Albums", "EPs", "Singles").forEach { kind ->
                    val group = albums.filter { releaseKind(it, rules) == kind }
                    if (group.isNotEmpty()) item(key = "head-$kind", span = full) {
                        Text("$kind (${group.size})", fontSize = 18.sp, fontWeight = FontWeight.Bold,
                            modifier = Modifier.padding(start = 16.dp, end = 16.dp, top = 12.dp, bottom = 4.dp))
                    }
                    gridItems(group, key = { "a" + it.id }) { a ->
                        // shared albums also say whose they are
                        val other = a.artist.takeIf { a.artist_id != artist.id && !it.isNullOrBlank() }
                        AlbumCell(a, listOfNotNull(a.year?.toString(), other).joinToString(" · "), { onAlbum(a) }) { menu(MenuTarget.AlbumT(a)) }
                    }
                }
                if (features.isNotEmpty()) {
                    item(key = "features-head", span = full) {
                        Column(Modifier.padding(horizontal = 16.dp, vertical = 12.dp)) {
                            Text("Features (${features.size})", fontSize = 18.sp, fontWeight = FontWeight.Bold)
                            Text("Songs where ${artist.name} is a guest or collaborator", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                    gridItemsIndexed(features, key = { _, t -> "t" + t.id }, span = { _, _ -> GridItemSpan(maxLineSpan) }) { i, t ->
                        TrackRow(t, false, true) { player.playQueue(features, i, "${artist.name}: features") }
                    }
                }
            }
        }
    }
}

@Composable
fun MixScreen(onBack: () -> Unit) {
    val api = LocalApi.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var style by remember { androidx.compose.runtime.mutableStateOf("balanced") }
    var tick by remember { androidx.compose.runtime.mutableStateOf(0) }
    var busy by remember { androidx.compose.runtime.mutableStateOf(false) }
    var msg by remember { androidx.compose.runtime.mutableStateOf("") }
    LaunchedEffect(Unit) { runCatching { api.mixSettings() }.onSuccess { style = it.style } }
    fun pick(s: String) { style = s; scope.launch { runCatching { api.putMixSettings(MixPut(style = s)) } } }
    TrackListScreen(
        title = "Daily Mix", subtitle = "Preview, then press Play", thumb = null, from = "Daily Mix", showNumbers = false,
        load = { runCatching { api.mixLatest().mix?.tracks ?: emptyList() }.getOrElse { Downloads.group(Downloads.AUTO_MIX)?.tracks ?: throw it } },
        onBack = onBack, reloadKey = tick, dlKey = "savedmix",
        extraHeader = {
            Column(Modifier.padding(horizontal = 16.dp, vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PillChip("Mostly familiar", style == "familiar", Modifier.weight(1f)) { pick("familiar") }
                    PillChip("Balanced", style == "balanced", Modifier.weight(1f)) { pick("balanced") }
                    PillChip("Exploratory", style == "exploratory", Modifier.weight(1f)) { pick("exploratory") }
                }
                PillChip(if (busy) "Generating…" else "Generate new ${styleName(style).lowercase()} mix", !busy, Modifier.fillMaxWidth()) {
                    busy = true; msg = ""
                    scope.launch {
                        runCatching { api.mixGenerate() }
                        kotlinx.coroutines.delay(2000)
                        while (true) {
                            val r = runCatching { api.mixLatest() }.getOrNull()
                            if (r == null || !r.generating) {
                                if (r?.last_run?.ok == false) msg = "Model failed: ${r.last_run.error}"
                                break
                            }
                            kotlinx.coroutines.delay(3000)
                        }
                        busy = false; tick++
                    }
                }
                if (msg.isNotEmpty()) Text(msg, color = MaterialTheme.colorScheme.error, fontSize = 12.sp)
            }
        },
    )
}
