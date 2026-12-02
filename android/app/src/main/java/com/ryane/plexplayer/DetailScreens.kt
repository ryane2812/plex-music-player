package com.ryane.plexplayer

import androidx.compose.foundation.clickable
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
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

/** Album or playlist page: header, Play / Shuffle, and the track list with ranking emoji. */
@Composable
fun TrackListScreen(
    title: String,
    subtitle: String?,
    thumb: String?,
    from: String,
    showNumbers: Boolean,
    load: suspend () -> List<Track>,
    onBack: () -> Unit,
) {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    Column(Modifier.fillMaxWidth()) {
        TopBar(title, onBack)
        Loaded(load, title) { tracks ->
            LaunchedEffect(tracks) { player.loadRanks(tracks.map { it.id }.take(500)) }
            LazyColumn {
                item {
                    Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically) {
                        Art(thumb ?: tracks.firstOrNull()?.thumb, 120.dp, 14.dp)
                        Column(Modifier.padding(start = 16.dp)) {
                            Text(title, fontSize = 18.sp, fontWeight = FontWeight.Bold, maxLines = 2)
                            if (subtitle != null) Text(subtitle, fontSize = 13.sp, color = cs.onSurfaceVariant)
                            Text("${tracks.size} songs", fontSize = 12.sp, color = cs.onSurfaceVariant)
                        }
                    }
                }
                item {
                    Row(Modifier.padding(horizontal = 16.dp, vertical = 4.dp), horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        PillChip("▶\uFE0E  Play", true, Modifier.weight(1f)) { player.playQueue(tracks, 0, from) }
                        PillChip("Shuffle", false, Modifier.weight(1f)) { player.playQueue(tracks.shuffled(), 0, from) }
                    }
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
    TrackListScreen(
        title = album.title,
        subtitle = listOfNotNull(album.artist, album.year?.toString()).joinToString(" · "),
        thumb = album.thumb, from = album.title, showNumbers = true,
        load = { api.albumTracks(album.id) }, onBack = onBack,
    )
}

@Composable
fun PlaylistScreen(p: Playlist, onBack: () -> Unit) {
    val api = LocalApi.current
    TrackListScreen(
        title = p.title, subtitle = null, thumb = p.thumb, from = p.title, showNumbers = false,
        load = { api.playlistTracks(p.id) }, onBack = onBack,
    )
}

@Composable
fun ArtistScreen(artist: Artist, onBack: () -> Unit, onAlbum: (Album) -> Unit) {
    val api = LocalApi.current
    val menu = LocalMenu.current
    Column(Modifier.fillMaxWidth()) {
        TopBar(artist.name, onBack)
        Loaded({ api.artistAlbums(artist.id) }, artist.id) { albums ->
            LazyColumn {
                items(albums, key = { it.id }) { a ->
                    Row(
                        Modifier.fillMaxWidth().height(72.dp).tapOrHold({ onAlbum(a) }) { menu(MenuTarget.AlbumT(a)) }.padding(horizontal = 16.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Art(a.thumb, 56.dp, 8.dp)
                        Column(Modifier.padding(start = 12.dp)) {
                            Text(a.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1)
                            Text(a.year?.toString() ?: "", fontSize = 12.sp, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
            }
        }
    }
}

@Composable
fun MixScreen(onBack: () -> Unit) {
    val api = LocalApi.current
    TrackListScreen(
        title = "Daily Mix", subtitle = "Preview, then press Play", thumb = null, from = "Daily Mix", showNumbers = false,
        load = { api.mixLatest().mix?.tracks ?: emptyList() }, onBack = onBack,
    )
}
