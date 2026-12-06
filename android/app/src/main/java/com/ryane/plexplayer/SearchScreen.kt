package com.ryane.plexplayer

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay

@Composable
fun SearchScreen(
    onArtist: (Artist) -> Unit,
    onAlbum: (Album) -> Unit,
    onPlayTracks: (List<Track>, Int, String) -> Unit,
) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val menu = LocalMenu.current
    var q by remember { mutableStateOf("") }
    var res by remember { mutableStateOf(SearchResult()) }
    var err by remember { mutableStateOf<String?>(null) }
    var submitted by remember { mutableStateOf("") }
    // On the phone it searches as you type and at once on Enter. On the TV it searches when you press Enter (the search key).
    val live = if (Relay.on) "" else q
    LaunchedEffect(live, submitted) {
        val term = if (submitted.isNotEmpty() && submitted == q.trim()) submitted else live
        if (term.trim().length < 2) { if (!Relay.on || q.isBlank()) res = SearchResult(); return@LaunchedEffect }
        if (term != submitted) delay(350)
        runCatching { api.search(term.trim()) }
            .onSuccess { res = it; err = null; player.loadRanks(it.tracks.map { t -> t.id }) }
            .onFailure { err = it.message }
    }
    Column(Modifier.fillMaxWidth()) {
        TopBar("Search")
        PrexTextField(
            q, { q = it; if (it.trim() != submitted) submitted = "" }, singleLine = true,
            imeAction = androidx.compose.ui.text.input.ImeAction.Search, onAction = { submitted = q.trim() },
            placeholder = "Artists, albums, songs",
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp),
        )
        err?.let { Text("Search failed: $it", modifier = Modifier.padding(16.dp)) }
        LazyColumn {
            if (res.artists.isNotEmpty()) item { SectionTitle("Artists") }
            items(res.artists, key = { "ar" + it.id }) { a ->
                Row(Modifier.fillMaxWidth().height(60.dp).tapOrHold({ onArtist(a) }) { menu(MenuTarget.ArtistT(a)) }.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Art(a.thumb, 44.dp, 22.dp)
                    Text(a.name, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(start = 12.dp), maxLines = 1)
                }
            }
            if (res.albums.isNotEmpty()) item { SectionTitle("Albums") }
            items(res.albums, key = { "al" + it.id }) { a ->
                Row(Modifier.fillMaxWidth().height(64.dp).tapOrHold({ onAlbum(a) }) { menu(MenuTarget.AlbumT(a)) }.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Art(a.thumb, 48.dp, 8.dp)
                    Column(Modifier.padding(start = 12.dp)) {
                        Text(a.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                        Text(a.artist ?: "", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1)
                    }
                }
            }
            if (res.tracks.isNotEmpty()) item { SectionTitle("Songs") }
            items(res.tracks.size) { i ->
                TrackRow(res.tracks[i], showNumber = false, showArt = true) { onPlayTracks(res.tracks, i, "Search") }
            }
        }
    }
}
