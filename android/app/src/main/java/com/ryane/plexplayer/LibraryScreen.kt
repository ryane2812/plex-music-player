package com.ryane.plexplayer

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import kotlinx.coroutines.launch
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateListOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val tabs = listOf("Artists", "Albums", "Songs", "Playlists")

@Composable
fun LibraryScreen(
    tab: Int,
    onTab: (Int) -> Unit,
    onArtist: (Artist) -> Unit,
    onAlbum: (Album) -> Unit,
    onPlaylist: (Playlist) -> Unit,
    onPlayTracks: (List<Track>, Int, String) -> Unit,
) {
    val api = LocalApi.current
    val menu = LocalMenu.current
    val player = LocalPlayer.current
    Column(Modifier.fillMaxWidth()) {
        TopBar("Library")
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            tabs.forEachIndexed { i, name -> PillChip(name, tab == i, Modifier.weight(1f)) { onTab(i) } }
        }
        Column(Modifier.padding(top = 8.dp)) {
            when (tab) {
                0 -> Loaded({ api.artists() }, "artists") { list ->
                    val sorted = list.sortedBy { it.name.lowercase() }
                    val listState = rememberLazyListState()
                    LaunchedEffect(listState.firstVisibleItemIndex, sorted) {
                        val i = listState.firstVisibleItemIndex.coerceAtMost(sorted.size)
                        player.loadGroupRanks("artist", sorted.drop(i).take(60).map { it.id })
                    }
                    val scope = rememberCoroutineScope()
                    val firstIndex = remember(sorted) {
                        val m = LinkedHashMap<Char, Int>(); var idx = 0; var last = ' '
                        sorted.forEach { a ->
                            val c = a.name.firstOrNull()?.uppercaseChar()?.let { if (it.isLetter()) it else '#' } ?: '#'
                            if (c != last) { last = c; m[c] = idx; idx++ }
                            idx++
                        }
                        m
                    }
                    Box(Modifier.fillMaxSize()) {
                    LazyColumn(state = listState) {
                        var last = ' '
                        sorted.forEach { a ->
                            val c = a.name.firstOrNull()?.uppercaseChar()?.let { if (it.isLetter()) it else '#' } ?: '#'
                            if (c != last) {
                                last = c
                                item(key = "h$c") {
                                    Text(c.toString(), fontSize = 13.sp, fontWeight = FontWeight.Bold, color = LocalAccentText.current,
                                        modifier = Modifier.padding(start = 16.dp, top = 12.dp, bottom = 4.dp))
                                }
                            }
                            item(key = a.id) {
                                Row(Modifier.fillMaxWidth().height(60.dp).tapOrHold({ onArtist(a) }) { menu(MenuTarget.ArtistT(a)) }.padding(horizontal = 16.dp),
                                    verticalAlignment = Alignment.CenterVertically) {
                                    Art(a.thumb, 44.dp, 22.dp)
                                    Text(groupEmoji("artist", a.id) + a.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1,
                                        overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = 12.dp))
                                }
                            }
                        }
                    }
                    LetterRail(firstIndex.keys.toList(), Modifier.align(Alignment.CenterEnd)) { c -> firstIndex[c]?.let { scope.launch { listState.scrollToItem(it) } } }
                    }
                }
                1 -> Loaded({ api.albums() }, "albums") { list ->
                    val sorted = list.sortedBy { it.title.lowercase() }
                    val listState = rememberLazyListState()
                    LaunchedEffect(listState.firstVisibleItemIndex, sorted) {
                        val i = listState.firstVisibleItemIndex.coerceAtMost(sorted.size)
                        player.loadGroupRanks("album", sorted.drop(i).take(60).map { it.id })
                    }
                    val scope = rememberCoroutineScope()
                    val firstIndex = remember(sorted) {
                        val m = LinkedHashMap<Char, Int>()
                        sorted.forEachIndexed { i, a -> m.getOrPut(a.title.firstOrNull()?.uppercaseChar()?.let { if (it.isLetter()) it else '#' } ?: '#') { i } }
                        m
                    }
                    Box(Modifier.fillMaxSize()) {
                    LazyColumn(state = listState) {
                        items(sorted, key = { it.id }) { a ->
                            Row(Modifier.fillMaxWidth().height(68.dp).tapOrHold({ onAlbum(a) }) { menu(MenuTarget.AlbumT(a)) }.padding(horizontal = 16.dp),
                                verticalAlignment = Alignment.CenterVertically) {
                                Art(a.thumb, 52.dp, 8.dp)
                                Column(Modifier.padding(start = 12.dp)) {
                                    Text(groupEmoji("album", a.id) + a.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                                    Text(a.artist ?: "", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                                }
                            }
                        }
                    }
                    LetterRail(firstIndex.keys.toList(), Modifier.align(Alignment.CenterEnd)) { c -> firstIndex[c]?.let { scope.launch { listState.scrollToItem(it) } } }
                    }
                }
                2 -> SongsTab(onPlayTracks)
                else -> Loaded({ api.playlists() }, "playlists") { list ->
                    LazyColumn {
                        items(list, key = { it.id }) { p ->
                            Row(Modifier.fillMaxWidth().height(68.dp).tapOrHold({ onPlaylist(p) }) { menu(MenuTarget.PlaylistT(p)) }.padding(horizontal = 16.dp),
                                verticalAlignment = Alignment.CenterVertically) {
                                Art(p.thumb, 52.dp, 8.dp)
                                Column(Modifier.padding(start = 12.dp)) {
                                    Text(p.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                                    Text("${p.count} songs", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

/** All songs, loaded 200 at a time as you scroll. */
@Composable
private fun SongsTab(onPlayTracks: (List<Track>, Int, String) -> Unit) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val songs = remember { mutableStateListOf<Track>() }
    var done by remember { mutableStateOf(false) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    suspend fun more() {
        if (loading || done) return
        loading = true
        runCatching { api.tracksPage(songs.size) }
            .onSuccess { page ->
                songs.addAll(page)
                player.loadRanks(page.map { it.id })
                if (page.size < 200) done = true
            }
            .onFailure { error = it.message }
        loading = false
    }
    LaunchedEffect(Unit) { if (songs.isEmpty()) more() }
    error?.let { Text("Could not load: $it", modifier = Modifier.padding(16.dp)) }
    LazyColumn {
        itemsIndexed(songs, key = { i, t -> "$i-${t.id}" }) { i, t ->
            if (i >= songs.size - 15) LaunchedEffect(songs.size) { more() }
            TrackRow(t, showNumber = false, showArt = true) { onPlayTracks(songs.toList(), i, "All songs") }
        }
    }
}
