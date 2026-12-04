package com.ryane.plexplayer

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Edit the tags of every song in one album or by one artist at once, with a live before/after list. */
@Composable
fun BulkScreen(kind: String, id: String, name: String, onBack: () -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var artist by remember { mutableStateOf("") }
    var albumArtist by remember { mutableStateOf("") }
    var album by remember { mutableStateOf("") }
    var disc by remember { mutableStateOf("") }
    var numFromTitle by remember { mutableStateOf(false) }
    var stripArtist by remember { mutableStateOf(false) }
    var move by remember { mutableStateOf(true) }
    var backedUp by rememberBackup()
    val excluded = remember { mutableStateListOf<String>() }
    var preview by remember { mutableStateOf<BulkPreview?>(null) }
    var loading by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf("") }
    var undo by remember { mutableStateOf<BulkResult?>(null) }
    var confirm by remember { mutableStateOf(false) }

    fun body(confirmBackup: Boolean) = BulkBody(
        items = listOf(BulkItem(kind, id)),
        artist = artist.trim().ifEmpty { null },
        albumartist = albumArtist.trim().ifEmpty { null },
        album = album.trim().ifEmpty { null },
        discnumber = disc.trim().toIntOrNull(),
        number_from_title = numFromTitle,
        strip_artist_from_title = stripArtist,
        exclude = excluded.toList(),
        move = move,
        confirm_backup = confirmBackup,
    )

    LaunchedEffect(artist, albumArtist, album, disc, numFromTitle, stripArtist, move, excluded.size) {
        delay(400)
        loading = true
        runCatching { api.bulkPreview(body(false)) }
            .onSuccess { preview = it; msg = "" }
            .onFailure { msg = "Could not build the preview: ${it.message}" }
        loading = false
    }

    val rows = preview?.rows ?: emptyList()
    val active = rows.filter { !it.excluded && it.status == "ok" }

    Column(Modifier.fillMaxWidth()) {
        TopBar("Bulk edit", onBack)
        LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item { Text(name, fontWeight = FontWeight.SemiBold, fontSize = 16.sp) }
            item {
                Text("Fill in only what you want to change. Empty fields stay as they are. Every song is listed below with how it will end up. Untick a song to leave it out.",
                    fontSize = 12.sp, color = cs.onSurfaceVariant)
            }
            item { OutlinedTextField(artist, { artist = it }, label = { Text("Artist (all songs)") }, singleLine = true, modifier = Modifier.fillMaxWidth()) }
            item { OutlinedTextField(albumArtist, { albumArtist = it }, label = { Text("Album artist (all songs)") }, singleLine = true, modifier = Modifier.fillMaxWidth()) }
            item { OutlinedTextField(album, { album = it }, label = { Text("Album (all songs)") }, singleLine = true, modifier = Modifier.fillMaxWidth()) }
            item { OutlinedTextField(disc, { disc = it.filter(Char::isDigit) }, label = { Text("Disc number") }, singleLine = true, modifier = Modifier.fillMaxWidth()) }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(numFromTitle, { numFromTitle = it })
                    Text("Take the track number from the title (\"4. Name\" → track 4)", fontSize = 13.sp)
                }
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(stripArtist, { stripArtist = it })
                    Text("Remove the artist from the title (\"Name - Artist\" → \"Name\")", fontSize = 13.sp)
                }
            }
            item {
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(move, { move = it })
                    Text("Also move and rename the files to match", fontSize = 13.sp)
                }
            }
            item {
                Text(if (loading) "Updating the list…" else "${active.size} song(s) will change · ${rows.size} in total",
                    fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp))
            }
            items(rows, key = { it.track_id }) { r ->
                val off = r.excluded
                Row(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(10.dp)).padding(8.dp), verticalAlignment = Alignment.Top) {
                    Checkbox(!off, { on -> if (on) excluded.remove(r.track_id) else excluded.add(r.track_id) })
                    Column(Modifier.weight(1f)) {
                        Text(r.title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                        if (r.status != "ok" && r.status != "no change") {
                            Text(r.status, fontSize = 12.sp, color = if (r.status == "left alone") cs.onSurfaceVariant else cs.error)
                        } else {
                            val keys = listOf("title", "artist", "albumartist", "album", "tracknumber", "discnumber")
                            val diff = keys.filter { r.now[it] != r.after[it] }
                            if (diff.isEmpty()) Text("no tag change", fontSize = 12.sp, color = cs.onSurfaceVariant)
                            diff.forEach { k ->
                                Text("$k: ${r.now[k] ?: "—"}  →  ${r.after[k] ?: "—"}", fontSize = 12.sp)
                            }
                            if (r.to_full != null && r.to_full != r.from_full) {
                                Text(r.from_full ?: "", fontSize = 11.sp, color = cs.onSurfaceVariant)
                                Text("→ ${r.to_full}", fontSize = 11.sp)
                            }
                        }
                    }
                }
            }
            if (active.isNotEmpty()) item {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 8.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Checkbox(backedUp, { backedUp = it })
                        Text("I have backed up my music folder", fontSize = 14.sp)
                    }
                    PillChip(if (busy) "Saving…" else "Save ${active.size} song(s)", true, Modifier.fillMaxWidth(), enabled = backedUp && !busy) { confirm = true }
                }
            }
            if (msg.isNotEmpty()) item { Text(msg, color = LocalAccentText.current, fontSize = 13.sp) }
            undo?.let { u ->
                item {
                    PillChip("Undo this edit", false) {
                        scope.launch {
                            msg = runCatching { api.bulkUndo(u.tag_batch, u.rename_batch) }.map { "Put back the way it was. Plex is rescanning." }
                                .getOrElse { "Undo failed: ${it.message}" }
                            undo = null
                        }
                    }
                }
            }
            item { Spacer(Modifier.height(32.dp)) }
        }
    }
    if (confirm) {
        ConfirmDialog("Save changes", "Write the new tags to ${active.size} song(s)" + (if (move) " and move their files" else "") + "? You can undo this.", "Save",
            { confirm = false }) {
            confirm = false
            busy = true; msg = ""
            scope.launch {
                runCatching { api.bulkApply(body(true)) }
                    .onSuccess {
                        msg = "Saved ${it.written} song(s)" + (if (it.moved > 0) ", moved ${it.moved} file(s)" else "") + "." +
                            (if (it.errors.isNotEmpty()) " ${it.errors.size} failed: ${it.errors.first().error}" else "")
                        undo = it
                        backedUp = false
                    }
                    .onFailure { msg = "Failed: ${it.message}" }
                busy = false
            }
        }
    }
}
