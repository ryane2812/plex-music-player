package com.ryane.plexplayer

import androidx.compose.foundation.ExperimentalFoundationApi
import androidx.compose.foundation.clickable
import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.compositionLocalOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.window.Dialog
import kotlinx.coroutines.launch

/** What was long-pressed. */
sealed interface MenuTarget {
    data class TrackT(val t: Track) : MenuTarget
    data class AlbumT(val a: Album) : MenuTarget
    data class ArtistT(val a: Artist) : MenuTarget
    data class PlaylistT(val p: Playlist) : MenuTarget
}

val LocalMenu = compositionLocalOf<(MenuTarget) -> Unit> { {} }

/** Opens another page from anywhere, for tappable artist and album names. */
val LocalNav = compositionLocalOf<(Dest) -> Unit> { {} }

@OptIn(ExperimentalFoundationApi::class)
fun Modifier.tapOrHold(onClick: () -> Unit, onHold: () -> Unit): Modifier =
    this.combinedClickable(onClick = onClick, onLongClick = onHold)

private class Act(val ic: Ic, val label: String, val danger: Boolean = false, val run: () -> Unit)

/** The full-controls menu shown when you hold a song, album, artist or playlist. */
@Composable
fun ContextMenuHost(target: MenuTarget?, onDismiss: () -> Unit, push: (Dest) -> Unit) {
    if (target == null) return
    val api = LocalApi.current
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var confirmDelete by remember { mutableStateOf<Track?>(null) }
    var note by remember { mutableStateOf("") }
    var moodsFor by remember { mutableStateOf<Track?>(null) }

    fun withTracks(load: suspend () -> List<Track>, then: (List<Track>) -> Unit) {
        scope.launch {
            runCatching { load() }.onSuccess { then(it); onDismiss() }.onFailure { note = "Failed: ${it.message}" }
        }
    }

    fun radio(kind: String, id: String) {
        note = "Starting radio…"
        scope.launch { runCatching { player.startRadio(kind, id) }.onSuccess { onDismiss() }.onFailure { note = "Radio failed: ${it.message}" } }
    }

    val title: String
    val acts = mutableListOf<Act>()
    when (target) {
        is MenuTarget.TrackT -> {
            val t = target.t
            title = t.title
            val m = player.ranks[t.id]?.manual
            acts += Act(Ic.Play, "Play now") { player.playQueue(listOf(t), 0, "Song"); onDismiss() }
            acts += Act(Ic.PlayNext, "Play next") { player.playNext(listOf(t)); onDismiss() }
            acts += Act(Ic.QueueAdd, "Add to queue") { player.addToQueue(listOf(t)); onDismiss() }
            acts += Act(Ic.Radio, "Start radio from this song") { radio("track", t.id) }
            if (Downloads.group(Downloads.SONGS)?.tracks?.any { it.id == t.id } == true) acts += Act(Ic.Download, "Remove download") { Downloads.removeSong(t.id); onDismiss() }
            else if (t.id !in Downloads.have) acts += Act(Ic.Download, "Download") { Downloads.addSong(t); onDismiss() }
            acts += Act(Ic.Heart, if (m == "like") "Remove Really like" else "Really like") { player.setFeedback(t, m != "like", false); onDismiss() }
            acts += Act(Ic.Block, if (m == "never") "Remove Never again" else "Never again") { player.setFeedback(t, false, m != "never"); onDismiss() }
            if (t.artist_id != null && t.artist != null) acts += Act(Ic.Artist, "Go to artist  ·  ${t.artist}") { push(Dest.ArtistD(Artist(t.artist_id, t.artist, null))); onDismiss() }
            if (t.album_id != null && t.album != null) acts += Act(Ic.Album, "Go to album  ·  ${t.album}") { push(Dest.AlbumD(Album(t.album_id, t.album, t.artist, t.artist_id, null, t.thumb))); onDismiss() }
            acts += Act(Ic.Edit, "Edit tags") { push(Dest.TagEditD(t)); onDismiss() }
            acts += Act(Ic.Trim, "Trim / cut skits") { push(Dest.AudioEditD(t)); onDismiss() }
            acts += Act(Ic.Flag, "Mark for removal") { scope.launch { runCatching { api.setFlag(t.id, "removal") } }; onDismiss() }
            acts += Act(Ic.NeedsExplicit, "Needs explicit version") { scope.launch { runCatching { api.setFlag(t.id, "explicit") } }; onDismiss() }
            acts += Act(Ic.Broken, "File is broken") { scope.launch { runCatching { api.setFlag(t.id, "broken") } }; onDismiss() }
            acts += Act(Ic.Wand, "Moods (for AI search)") { moodsFor = t }
            acts += Act(Ic.Trash, "Delete file", danger = true) { confirmDelete = t }
        }
        is MenuTarget.AlbumT -> {
            val a = target.a
            title = a.title
            acts += Act(Ic.Play, "Play") { withTracks({ api.albumTracks(a.id) }) { player.playQueue(it, 0, a.title) } }
            acts += Act(Ic.Shuffle, "Shuffle") { withTracks({ api.albumTracks(a.id) }) { player.playQueue(it.shuffled(), 0, a.title) } }
            acts += Act(Ic.PlayNext, "Play next") { withTracks({ api.albumTracks(a.id) }) { player.playNext(it) } }
            acts += Act(Ic.QueueAdd, "Add to queue") { withTracks({ api.albumTracks(a.id) }) { player.addToQueue(it) } }
            acts += Act(Ic.Radio, "Start radio from this album") { radio("album", a.id) }
            if (Downloads.group("album:${a.id}") != null) acts += Act(Ic.Download, "Remove download") { Downloads.remove("album:${a.id}"); onDismiss() }
            else acts += Act(Ic.Download, "Download album") { withTracks({ api.albumTracks(a.id) }) { Downloads.add("album:${a.id}", a.title, it) } }
            if (a.artist_id != null && a.artist != null) acts += Act(Ic.Artist, "Go to artist  ·  ${a.artist}") { push(Dest.ArtistD(Artist(a.artist_id, a.artist, null))); onDismiss() }
            acts += Act(Ic.Album, "Open album") { push(Dest.AlbumD(a)); onDismiss() }
            acts += Act(Ic.Rename, "Rename files…") { push(Dest.RenameD("album", a.id, a.title)); onDismiss() }
            acts += Act(Ic.Edit, "Bulk edit songs…") { push(Dest.BulkD("album", a.id, a.title)); onDismiss() }
        }
        is MenuTarget.PlaylistT -> {
            val p = target.p
            title = p.title
            acts += Act(Ic.Play, "Play") { withTracks({ api.playlistTracks(p.id) }) { player.playQueue(it, 0, p.title) } }
            acts += Act(Ic.Shuffle, "Shuffle") { withTracks({ api.playlistTracks(p.id) }) { player.playQueue(it.shuffled(), 0, p.title) } }
            acts += Act(Ic.PlayNext, "Play next") { withTracks({ api.playlistTracks(p.id) }) { player.playNext(it) } }
            acts += Act(Ic.QueueAdd, "Add to queue") { withTracks({ api.playlistTracks(p.id) }) { player.addToQueue(it) } }
            if (Downloads.group("playlist:${p.id}") != null) acts += Act(Ic.Download, "Remove download") { Downloads.remove("playlist:${p.id}"); onDismiss() }
            else acts += Act(Ic.Download, "Download playlist") { withTracks({ api.playlistTracks(p.id) }) { Downloads.add("playlist:${p.id}", p.title, it) } }
            acts += Act(Ic.Playlist, "Open playlist") { push(Dest.PlaylistD(p)); onDismiss() }
        }
        is MenuTarget.ArtistT -> {
            val a = target.a
            title = a.name
            val all: suspend () -> List<Track> = { api.artistAlbums(a.id).flatMap { api.albumTracks(it.id) } }
            acts += Act(Ic.Shuffle, "Shuffle all songs") { withTracks({ api.artistShuffle(a.id) }) { player.playQueue(it, 0, a.name) } }
            acts += Act(Ic.QueueAdd, "Add all to queue") { withTracks(all) { player.addToQueue(it) } }
            acts += Act(Ic.Radio, "Start radio from this artist") { radio("artist", a.id) }
            if (Downloads.group("artist:${a.id}") != null) acts += Act(Ic.Download, "Remove download") { Downloads.remove("artist:${a.id}"); onDismiss() }
            else acts += Act(Ic.Download, "Download all songs") { withTracks(all) { Downloads.add("artist:${a.id}", a.name, it) } }
            acts += Act(Ic.Artist, "Open artist") { push(Dest.ArtistD(a)); onDismiss() }
            acts += Act(Ic.Edit, "Bulk edit songs…") { push(Dest.BulkD("artist", a.id, a.name)); onDismiss() }
        }
    }

    Dialog(onDismissRequest = onDismiss) {
        Surface(shape = RoundedCornerShape(20.dp), color = cs.surface, contentColor = cs.onSurface) {
            Column(Modifier.fillMaxWidth().heightIn(max = 560.dp).verticalScroll(rememberScrollState()).padding(vertical = 8.dp)) {
                Text(title, fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 2, overflow = TextOverflow.Ellipsis,
                    modifier = Modifier.padding(horizontal = 20.dp, vertical = 12.dp))
                acts.forEach { a ->
                    Row(
                        Modifier.fillMaxWidth().height(48.dp).clickable(onClick = a.run).padding(horizontal = 20.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        PrexIcon(a.ic, 30.dp, danger = a.danger)
                        Text(a.label, fontSize = 15.sp, color = if (a.danger) cs.error else cs.onSurface, maxLines = 1,
                            overflow = TextOverflow.Ellipsis, modifier = Modifier.padding(start = 14.dp))
                    }
                }
                if (note.isNotEmpty()) Text(note, color = cs.error, fontSize = 12.sp, modifier = Modifier.padding(horizontal = 20.dp))
            }
        }
    }
    moodsFor?.let { t -> MoodsDialog(t) { moodsFor = null; onDismiss() } }
    confirmDelete?.let { t ->
        ConfirmDialog("Delete this file?", "${t.title} will be moved to the cleanup trash. You can restore it from Library cleanup, Trash.", "Delete",
            { confirmDelete = null }) {
            confirmDelete = null
            scope.launch { runCatching { api.deleteFiles(listOf(t.id)) }.onSuccess { if (it.moved > 0) Downloads.forget(t.id) } }
            onDismiss()
        }
    }
}
