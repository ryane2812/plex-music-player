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
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Checkbox
import androidx.compose.material3.TextButton
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.size
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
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
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.width
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/** Library cleanup: suspicious artists with Keep / Fix / Skip, plus the change log with Undo. */
@Composable
fun CleanupScreen(onBack: () -> Unit, onFix: (SuspArtist) -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    val hidden = remember { mutableStateListOf<String>() }
    val player = LocalPlayer.current

    Column(Modifier.fillMaxWidth()) {
        TopBar("Library cleanup", onBack)
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PillChip("Review", tab == 0, Modifier.weight(1f)) { tab = 0 }
            PillChip("Changes", tab == 1, Modifier.weight(1f)) { tab = 1 }
            PillChip("Trash", tab == 2, Modifier.weight(1f)) { tab = 2 }
        }
        if (tab == 0) {
            var resp by remember { mutableStateOf<Result<SuspResp>?>(null) }
            LaunchedEffect(Unit) { if (resp == null) resp = runCatching { api.suspicious() } }
            val r = resp
            when {
                r == null -> Column(Modifier.padding(16.dp)) {
                    Text("Scanning your library… this can take a minute the first time.", color = cs.onSurfaceVariant)
                }
                r.isFailure -> Text("Could not scan: ${r.exceptionOrNull()?.message}", modifier = Modifier.padding(16.dp))
                else -> {
                    val list = r.getOrThrow().artists.filter { it.artist_id !in hidden }
                    LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                        item {
                            Text("${list.size} artists look wrong. Nothing changes until you approve a fix. Back up your music folder before fixing.",
                                fontSize = 13.sp, color = cs.onSurfaceVariant)
                        }
                        items(list, key = { it.artist_id }) { a ->
                            Column(
                                Modifier.fillMaxWidth().background2(cs.surface).padding(14.dp),
                                verticalArrangement = Arrangement.spacedBy(6.dp),
                            ) {
                                Text(a.name, fontSize = 16.sp, fontWeight = FontWeight.Bold)
                                Text(a.reasons.joinToString(" · "), fontSize = 12.sp, color = cs.onSurfaceVariant)
                                val g = a.tracks.firstOrNull()
                                if (g?.suggested_artist != null) {
                                    Text("Folder says: ${g.suggested_artist} / ${g.suggested_album ?: "?"}", fontSize = 12.sp, color = LocalAccentText.current)
                                }
                                Text("${a.tracks.size}${if (a.tracks.size >= 20) "+" else ""} tracks", fontSize = 12.sp, color = cs.onSurfaceVariant)
                                PillChip("▶\uFE0E  Listen", false, Modifier.fillMaxWidth()) {
                                    val q = a.tracks.map { Track(id = it.track_id, title = it.title, artist = a.name) }
                                    player.playQueue(q, 0, "Cleanup: ${a.name}")
                                }
                                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                    PillChip("Keep", false, Modifier.weight(1f)) {
                                        scope.launch { runCatching { api.keepArtist(a.name) }.onSuccess { hidden.add(a.artist_id) } }
                                    }
                                    PillChip("Fix", true, Modifier.weight(1f)) { onFix(a) }
                                    PillChip("Skip", false, Modifier.weight(1f)) { hidden.add(a.artist_id) }
                                }
                            }
                        }
                    }
                }
            }
        } else if (tab == 1) {
            ChangesTab()
        } else {
            TrashTab()
        }
    }
}

@Composable
private fun ChangesTab() {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var tick by remember { mutableStateOf(0) }
    var msg by remember { mutableStateOf("") }
    var edits by remember { mutableStateOf<List<AudioEditItem>>(emptyList()) }
    var arts by remember { mutableStateOf<List<ArtLogItem>>(emptyList()) }
    LaunchedEffect(tick) {
        edits = runCatching { api.audioEdits() }.getOrDefault(emptyList())
        arts = runCatching { api.artLog() }.getOrDefault(emptyList())
    }
    Loaded({ api.tagLog() }, tick) { log ->
        LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (msg.isNotEmpty()) item { Text(msg, color = LocalAccentText.current) }
            if (log.isEmpty() && edits.isEmpty() && arts.isEmpty()) item { Text("No changes yet.", color = cs.onSurfaceVariant) }
            if (arts.isNotEmpty()) item { Text("Cover changes", fontWeight = FontWeight.SemiBold) }
            items(arts, key = { "art" + it.batch_id }) { e ->
                Row(Modifier.fillMaxWidth().background2(cs.surface).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(e.title ?: "Cover", fontWeight = FontWeight.SemiBold, maxLines = 1)
                        Text("${e.tracks} file(s) · " + e.at.take(16).replace('T', ' ') + if (e.undone) " · undone" else "", fontSize = 12.sp, color = cs.onSurfaceVariant)
                    }
                    if (!e.undone) {
                        PillChip("Undo", false) {
                            scope.launch {
                                msg = runCatching { api.artUndo(e.batch_id) }.map { "Original cover restored." }.getOrElse { "Undo failed: ${it.message}" }
                                tick++
                            }
                        }
                    }
                }
            }
            if (edits.isNotEmpty()) item { Text("Audio edits (trim / cut)", fontWeight = FontWeight.SemiBold) }
            items(edits, key = { "edit" + it.id }) { e ->
                Row(Modifier.fillMaxWidth().background2(cs.surface).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(e.title ?: "Song", fontWeight = FontWeight.SemiBold, maxLines = 1)
                        Text(
                            "${fmt(e.old_duration ?: 0.0)} → ${fmt(e.new_duration ?: 0.0)} · " + e.created_at.take(16).replace('T', ' ') + if (e.undone) " · undone" else "",
                            fontSize = 12.sp, color = cs.onSurfaceVariant,
                        )
                    }
                    if (!e.undone) {
                        PillChip("Undo", false) {
                            scope.launch {
                                msg = runCatching { api.audioUndo(e.id) }.map { "Original restored. Plex is rescanning." }.getOrElse { "Undo failed: ${it.message}" }
                                tick++
                            }
                        }
                    }
                }
            }
            if (log.isNotEmpty()) item { Text("Tag changes", fontWeight = FontWeight.SemiBold) }
            items(log, key = { it.batch_id }) { e ->
                Row(Modifier.fillMaxWidth().background2(cs.surface).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text("${e.files} files", fontWeight = FontWeight.SemiBold)
                        Text(e.at.take(16).replace('T', ' ') + if (e.undone) " · undone" else "", fontSize = 12.sp, color = cs.onSurfaceVariant)
                    }
                    if (!e.undone) {
                        PillChip("Undo", false) {
                            scope.launch {
                                msg = runCatching { api.undoTags(e.batch_id) }
                                    .map { "Restored ${it.restored} files. Plex is rescanning." }
                                    .getOrElse { "Undo failed: ${it.message}" }
                                tick++
                            }
                        }
                    }
                }
            }
        }
    }
}

private fun Modifier.background2(c: androidx.compose.ui.graphics.Color) =
    this.then(Modifier.background(c, androidx.compose.foundation.shape.RoundedCornerShape(14.dp)))

private fun mostCommon(vals: List<String?>): String = vals.filterNotNull().groupingBy { it }.eachCount().maxByOrNull { it.value }?.key ?: ""

/** Fix one junk artist: choose the right artist and album, then write the tags. */
@Composable
fun FixArtistScreen(artist: SuspArtist, onBack: () -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    val player = LocalPlayer.current
    Column(Modifier.fillMaxWidth()) {
        TopBar("Fix: ${artist.name}", onBack)
        Loaded({ api.artistSuggest(artist.artist_id) }, artist.artist_id) { rows ->
            var artistName by remember { mutableStateOf(mostCommon(rows.map { it.suggested.str("artist") })) }
            val albums = rows.map { it.suggested.str("album") }.filterNotNull().distinct()
            var album by remember { mutableStateOf(if (albums.size == 1) albums[0] else "") }
            var clean by remember { mutableStateOf(true) }
            var backedUp by remember { mutableStateOf(false) }
            var result by remember { mutableStateOf<String?>(null) }
            var batch by remember { mutableStateOf<String?>(null) }
            var busy by remember { mutableStateOf(false) }
            val deleted = remember { mutableStateListOf<String>() }
            var confirmDelete by remember { mutableStateOf<FileSuggest?>(null) }
            val live = rows.filter { it.track_id !in deleted }
            val editable = live.filter { it.found && it.writable }

            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("${live.size} tracks. ${editable.size} can be edited.", color = cs.onSurfaceVariant, fontSize = 13.sp)
                if (editable.size < live.size) {
                    Text(
                        "Some files are not found or read-only. Check that MUSIC_HOST_PATH is set in Dockge and the music folder is mounted.",
                        color = cs.error, fontSize = 13.sp,
                    )
                }
                SuggestField(artistName, { artistName = it }, "Artist (also set as album artist)", "artist")
                SuggestField(
                    album, { album = it }, if (albums.size > 1) "Album (blank = use each file's folder)" else "Album", "album",
                ) { picked, by -> album = picked; if (by != null) artistName = by }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Clean titles (remove track numbers from the name)", modifier = Modifier.weight(1f), fontSize = 14.sp)
                    Switch(clean, { clean = it })
                }
                Text("Tracks (tap ▶ to listen, 🗑 to delete the file)", fontWeight = FontWeight.SemiBold)
                live.forEachIndexed { i, r ->
                    val oldTitle = r.current.str("title") ?: r.plex_title
                    val newTitle = (if (clean) r.suggested.str("title") else null) ?: oldTitle
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Box(Modifier.size(44.dp).clickable {
                            val q = live.map { Track(id = it.track_id, title = it.current.str("title") ?: it.plex_title, artist = artist.name) }
                            player.playQueue(q, i, "Cleanup: ${artist.name}")
                        }, contentAlignment = Alignment.Center) { Text("▶\uFE0E", fontSize = 18.sp) }
                        Column(Modifier.weight(1f)) {
                            Text(if (newTitle != oldTitle) "$oldTitle  →  $newTitle" else oldTitle, fontSize = 13.sp, maxLines = 1)
                            Text(r.path.substringAfterLast('/'), fontSize = 11.sp, color = cs.onSurfaceVariant, maxLines = 1)
                        }
                        Box(Modifier.size(44.dp).clickable { confirmDelete = r }, contentAlignment = Alignment.Center) { Text("🗑", fontSize = 18.sp) }
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(backedUp, { backedUp = it })
                    Text("I have backed up my music folder", fontSize = 14.sp)
                }
                PillChip(if (busy) "Writing…" else "Apply to ${editable.size} files", true, Modifier.fillMaxWidth(), enabled = backedUp && !busy && artistName.isNotBlank() && editable.isNotEmpty()) {
                    busy = true
                    val changes = editable.map { r ->
                        Change(
                            r.track_id, artist = artistName.trim(), albumartist = artistName.trim(),
                            album = album.trim().ifBlank { r.suggested.str("album") },
                            title = if (clean) r.suggested.str("title") else null,
                            tracknumber = if (clean) r.suggested.str("tracknumber")?.toIntOrNull() else null,
                        )
                    }
                    scope.launch {
                        runCatching { api.applyTags(changes, backedUp) }
                            .onSuccess {
                                batch = it.batch_id
                                result = "Wrote ${it.written} files, skipped ${it.skipped}${if (it.errors.isNotEmpty()) ", ${it.errors.size} errors" else ""}. Plex is rescanning; it can take a few minutes to show."
                            }
                            .onFailure { result = "Failed: ${it.message}" }
                        busy = false
                    }
                }
                result?.let { Text(it, color = LocalAccentText.current, fontSize = 13.sp) }
                batch?.let { b ->
                    PillChip("Undo this change", false, Modifier.fillMaxWidth()) {
                        scope.launch {
                            result = runCatching { api.undoTags(b) }.map { "Restored ${it.restored} files." }.getOrElse { "Undo failed: ${it.message}" }
                            batch = null
                        }
                    }
                }
                Spacer(Modifier.height(24.dp))
            }
            confirmDelete?.let { r ->
                ConfirmDialog(
                    "Delete this file?",
                    "${r.path.substringAfterLast('/')} will be moved to the cleanup trash. You can restore it from the Trash tab.",
                    "Delete", { confirmDelete = null },
                ) {
                    confirmDelete = null
                    scope.launch {
                        runCatching { api.deleteFiles(listOf(r.track_id)) }
                            .onSuccess { if (it.moved > 0) deleted.add(r.track_id) else result = "Could not delete: ${it.errors.firstOrNull()}" }
                            .onFailure { result = "Delete failed: ${it.message}" }
                    }
                }
            }
        }
    }
}

@Composable
fun ConfirmDialog(title: String, text: String, confirm: String, onDismiss: () -> Unit, onConfirm: () -> Unit) {
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(title) }, text = { Text(text) },
        confirmButton = { TextButton(onConfirm) { Text(confirm) } },
        dismissButton = { TextButton(onDismiss) { Text("Cancel") } },
    )
}

/** Files moved to the cleanup trash: restore them, or erase them for good. */
@Composable
private fun TrashTab() {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var tick by remember { mutableStateOf(0) }
    var msg by remember { mutableStateOf("") }
    var confirmEmpty by remember { mutableStateOf(false) }
    Loaded({ api.trash() }, tick) { items ->
        LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                Text("Deleted files wait here and are still on your server. Plex no longer shows them.", fontSize = 13.sp, color = cs.onSurfaceVariant)
            }
            if (msg.isNotEmpty()) item { Text(msg, color = LocalAccentText.current) }
            if (items.isNotEmpty()) item { PillChip("Empty trash (erase ${items.size} files for good)", false, Modifier.fillMaxWidth()) { confirmEmpty = true } }
            if (items.isEmpty()) item { Text("Trash is empty.", color = cs.onSurfaceVariant) }
            items(items, key = { it.id }) { t ->
                Row(Modifier.fillMaxWidth().background2(cs.surface).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(t.title ?: t.original_path.substringAfterLast('/'), fontWeight = FontWeight.SemiBold, maxLines = 1)
                        Text(t.original_path.substringBeforeLast('/').substringAfterLast('/'), fontSize = 12.sp, color = cs.onSurfaceVariant, maxLines = 1)
                    }
                    PillChip("Restore", false) {
                        scope.launch {
                            msg = runCatching { api.restore(t.id) }.map { "Restored. Plex is rescanning." }.getOrElse { "Restore failed: ${it.message}" }
                            tick++
                        }
                    }
                }
            }
        }
    }
    if (confirmEmpty) {
        ConfirmDialog("Erase for good?", "Every file in the trash is permanently erased from your server. This cannot be undone.", "Erase", { confirmEmpty = false }) {
            confirmEmpty = false
            scope.launch {
                msg = runCatching { api.emptyTrash() }.map { "Trash emptied." }.getOrElse { "Failed: ${it.message}" }
                tick++
            }
        }
    }
}

/** Edit one song like Plex does: change the details, and the file moves to where they say it belongs. */
@Composable
fun TagEditScreen(track: Track, onBack: () -> Unit) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    Column(Modifier.fillMaxWidth()) {
        TopBar("Edit", onBack)
        Loaded({ listOf(api.trackTags(track.id)) }, track.id) { l ->
            val t = l[0]
            var title by remember { mutableStateOf(t.tags.str("title") ?: "") }
            var artist by remember { mutableStateOf(t.tags.str("artist") ?: "") }
            var albumArtist by remember { mutableStateOf(t.tags.str("albumartist") ?: "") }
            var album by remember { mutableStateOf(t.tags.str("album") ?: "") }
            var num by remember { mutableStateOf((t.tags.str("tracknumber") ?: "").substringBefore("/")) }
            var disc by remember { mutableStateOf((t.tags.str("discnumber") ?: "1").substringBefore("/")) }
            var move by remember { mutableStateOf(true) }
            var backedUp by remember { mutableStateOf(false) }
            var saving by remember { mutableStateOf(false) }
            var result by remember { mutableStateOf<String?>(null) }
            var undo by remember { mutableStateOf<Pair<String?, String?>?>(null) }
            var preview by remember { mutableStateOf<TrackEditPreview?>(null) }
            var curId by remember { mutableStateOf(track.id) }
            fun body() = TrackEditBody(track.id, artist.ifBlank { null }, albumArtist.ifBlank { null }, album.ifBlank { null },
                title.ifBlank { null }, num.toIntOrNull(), disc.toIntOrNull(), move, backedUp)
            LaunchedEffect(title, artist, albumArtist, album, num, disc, move) {
                kotlinx.coroutines.delay(400)
                preview = runCatching { api.editPreview(body()) }.getOrNull()
            }
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(t.path, fontSize = 11.sp, color = cs.onSurfaceVariant)
                if (!t.found) Text("This file is not visible to the backend. Mount the music folder and set MUSIC_HOST_PATH.", color = cs.error, fontSize = 13.sp)
                else if (!t.writable) Text("This file is read-only for the backend.", color = cs.error, fontSize = 13.sp)
                SuggestField(albumArtist, { albumArtist = it }, "Album artist", "artist")
                SuggestField(album, { album = it }, "Album", "album", forArtist = albumArtist.ifBlank { artist }) { picked, by -> album = picked; if (by != null) { artist = by; albumArtist = by } }
                OutlinedTextField(title, { title = it }, label = { Text("Title") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    OutlinedTextField(num, { num = it.filter(Char::isDigit) }, label = { Text("Track") }, singleLine = true, modifier = Modifier.weight(1f))
                    OutlinedTextField(disc, { disc = it.filter(Char::isDigit) }, label = { Text("Disc") }, singleLine = true, modifier = Modifier.weight(1f))
                }
                SuggestField(artist, { artist = it }, "Artist", "artist")
                if (t.suggested.isNotEmpty()) {
                    PillChip("Use folder / file name suggestion", false, Modifier.fillMaxWidth()) {
                        t.suggested.str("title")?.let { title = it }
                        t.suggested.str("artist")?.let { artist = it }
                        t.suggested.str("albumartist")?.let { albumArtist = it }
                        t.suggested.str("album")?.let { album = it }
                        t.suggested.str("tracknumber")?.let { num = it }
                    }
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(move, { move = it })
                    Text("Move the file to match (Artist / Album / 01 - Title)", fontSize = 14.sp)
                }
                preview?.let { p ->
                    Text(
                        if (p.to != null) "Moves to:\n${p.to}" else "The file stays where it is" + (p.move_status?.takeIf { it != "ok" }?.let { " ($it)" } ?: "") + ".",
                        fontSize = 12.sp, color = if (p.to != null) LocalAccentText.current else cs.onSurfaceVariant)
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(backedUp, { backedUp = it })
                    Text("I have backed up my music folder", fontSize = 14.sp)
                }
                PillChip(if (saving) "Saving…" else "Save", true, Modifier.fillMaxWidth(), enabled = backedUp && t.found && t.writable && !saving) {
                    saving = true
                    result = "Saving. If the file moves this can take up to a minute while Plex catches up."
                    scope.launch {
                        runCatching { api.editApply(body()) }
                            .onSuccess { r ->
                                val err = r.errors.firstOrNull()?.get("error")?.toString()?.trim('"')
                                if (err != null) { result = "Failed: $err" } else {
                                    undo = r.tag_batch to r.rename_batch
                                    result = (if (r.moved > 0) "Saved and moved to ${r.to}." else "Saved.") +
                                        (if (r.settled) "" else " Plex is still catching up; the song relinks itself shortly.")
                                    val nt = track.copy(id = r.track_id, title = title.ifBlank { track.title },
                                        artist = artist.ifBlank { null } ?: albumArtist.ifBlank { null } ?: track.artist,
                                        album = album.ifBlank { null } ?: track.album, number = num.toIntOrNull() ?: track.number)
                                    player.updateTrack(nt, track.id)
                                    curId = r.track_id
                                    player.refreshSoon(r.track_id, album.ifBlank { null })
                                    runCatching { api.refreshLibrary() }
                                }
                            }
                            .onFailure { result = "Failed: ${it.message}" }
                        saving = false
                    }
                }
                result?.let { Text(it, color = LocalAccentText.current, fontSize = 13.sp) }
                undo?.let { (tb, rb) ->
                    PillChip("Undo", false, Modifier.fillMaxWidth()) {
                        scope.launch {
                            result = runCatching { api.editUndo(tb, rb) }.map { "Put back the way it was." }.getOrElse { "Undo failed: ${it.message}" }
                            undo = null
                        }
                    }
                }
                CoverSection(track.copy(id = curId), backedUp)
                Spacer(Modifier.height(24.dp))
            }
        }
    }
}

private fun loadCover(ctx: android.content.Context, uri: android.net.Uri): ByteArray? {
    val src = ctx.contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: return null
    val bounds = android.graphics.BitmapFactory.Options().apply { inJustDecodeBounds = true }
    android.graphics.BitmapFactory.decodeByteArray(src, 0, src.size, bounds)
    var sample = 1
    while (maxOf(bounds.outWidth, bounds.outHeight) / sample > 2400) sample *= 2
    val bmp = android.graphics.BitmapFactory.decodeByteArray(src, 0, src.size,
        android.graphics.BitmapFactory.Options().apply { inSampleSize = sample }) ?: return null
    val scale = 1200f / maxOf(bmp.width, bmp.height)
    val out = if (scale < 1f) android.graphics.Bitmap.createScaledBitmap(bmp, (bmp.width * scale).toInt(), (bmp.height * scale).toInt(), true) else bmp
    val bos = java.io.ByteArrayOutputStream()
    out.compress(android.graphics.Bitmap.CompressFormat.JPEG, 92, bos)
    return bos.toByteArray()
}

/** Pick a picture from the phone and write it into the song's file (or the whole album) as the cover. */
@Composable
private fun CoverSection(track: Track, backedUp: Boolean) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val scope = rememberCoroutineScope()
    var bytes by remember { mutableStateOf<ByteArray?>(null) }
    var preview by remember { mutableStateOf<androidx.compose.ui.graphics.ImageBitmap?>(null) }
    var wholeAlbum by remember { mutableStateOf(true) }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf("") }
    var batch by remember { mutableStateOf<String?>(null) }
    val pick = androidx.activity.compose.rememberLauncherForActivityResult(androidx.activity.result.contract.ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) scope.launch {
            val b = withContext(Dispatchers.IO) { runCatching { loadCover(ctx, uri) }.getOrNull() }
            if (b == null) msg = "Could not read that image." else {
                bytes = b
                preview = withContext(Dispatchers.IO) { android.graphics.BitmapFactory.decodeByteArray(b, 0, b.size)?.asImageBitmap() }
                msg = ""
            }
        }
    }
    Text("Cover", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 10.dp))
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        Column {
            Text("Now", fontSize = 11.sp, color = cs.onSurfaceVariant)
            Art(track.thumb, 96.dp)
        }
        preview?.let { bm ->
            Column {
                Text("New", fontSize = 11.sp, color = cs.onSurfaceVariant)
                Image(bm, null, contentScale = ContentScale.Crop,
                    modifier = Modifier.size(96.dp).background(cs.surfaceVariant, androidx.compose.foundation.shape.RoundedCornerShape(12.dp)))
            }
        }
        PillChip("Choose image…", false, Modifier.weight(1f)) { pick.launch("image/*") }
    }
    if (bytes != null) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PillChip("Whole album", wholeAlbum, Modifier.weight(1f)) { wholeAlbum = true }
            PillChip("This song only", !wholeAlbum, Modifier.weight(1f)) { wholeAlbum = false }
        }
        Text(
            if (wholeAlbum) "Puts the cover into every song of this album and sets it in Plex."
            else "Only this file. Plex shows the album's cover, so it may not change in the app.",
            fontSize = 12.sp, color = cs.onSurfaceVariant,
        )
        PillChip(if (busy) "Saving…" else "Save cover to files", true, Modifier.fillMaxWidth(), enabled = backedUp && !busy) {
            busy = true; msg = ""
            scope.launch {
                runCatching { api.uploadArt(track.id, bytes!!, if (wholeAlbum) "album" else "track", backedUp) }
                    .onSuccess { r ->
                        batch = r.batch_id.ifEmpty { null }
                        msg = if (r.written > 0) "Saved to ${r.written} file(s)." + (if (r.poster) " Plex updated." else " Plex is rescanning.")
                        else "Nothing was written. " + (r.errors.firstOrNull()?.error ?: "")
                        if (r.written > 0) {
                            player.refreshSoon(track.id, null, listOf(1500, 8000, 30000))
                            runCatching { api.refreshLibrary() }
                        }
                    }
                    .onFailure { msg = "Failed: ${it.message}" }
                busy = false
            }
        }
        if (!backedUp) Text("Tick \"I have backed up my music folder\" above first.", fontSize = 12.sp, color = cs.onSurfaceVariant)
    }
    if (msg.isNotEmpty()) Text(msg, color = LocalAccentText.current, fontSize = 13.sp)
    batch?.let { b ->
        PillChip("Undo cover change", false, Modifier.fillMaxWidth()) {
            scope.launch {
                msg = runCatching { api.artUndo(b) }.map { "Original cover restored." }.getOrElse { "Undo failed: ${it.message}" }
                batch = null
                player.refreshSoon(track.id, null, listOf(1500, 8000))
                runCatching { api.refreshLibrary() }
            }
        }
    }
}

/**
 * A text field that matches what you type against artists or albums already in your library.
 * Tap a suggestion to use it. Picking an album also fills in its artist.
 */
@Composable
fun SuggestField(
    value: String, onValue: (String) -> Unit, label: String, kind: String,
    forArtist: String? = null,
    onPick: (String, String?) -> Unit = { _, _ -> },
) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    var sugg by remember { mutableStateOf<List<Pair<String, String?>>>(emptyList()) }
    var focused by remember { mutableStateOf(false) }
    var picked by remember { mutableStateOf<String?>(null) }
    // with an artist chosen, an empty album box offers that artist's albums
    var artistAlbums by remember { mutableStateOf<List<Pair<String, String?>>>(emptyList()) }
    LaunchedEffect(forArtist) {
        val n = forArtist?.trim().orEmpty()
        artistAlbums = if (kind != "album" || n.isEmpty()) emptyList() else runCatching {
            val a = api.search(n).artists.firstOrNull { it.name.equals(n, ignoreCase = true) }
            if (a == null) emptyList() else api.artistAlbums(a.id).map { it.title to n }
        }.getOrDefault(emptyList())
    }
    LaunchedEffect(value, artistAlbums) {
        val q = value.trim()
        if (q.length < 2 && artistAlbums.isNotEmpty()) {
            sugg = artistAlbums.filter { q.isEmpty() || it.first.contains(q, ignoreCase = true) }.take(12)
            return@LaunchedEffect
        }
        if (q.length < 2 || q == picked) { sugg = emptyList(); return@LaunchedEffect }
        kotlinx.coroutines.delay(250)
        sugg = runCatching {
            val r = api.search(q)
            if (kind == "artist") r.artists.map { it.name to null }.distinct().take(6)
            else r.albums.map { it.title to it.artist }.distinct().take(6)
        }.getOrDefault(emptyList())
    }
    val exact = sugg.any { it.first.equals(value.trim(), ignoreCase = true) } || (picked != null && picked == value.trim())
    Column {
        OutlinedTextField(
            value, onValue, label = { Text(label) }, singleLine = true,
            modifier = Modifier.fillMaxWidth().onFocusChanged { focused = it.isFocused },
        )
        if (exact) Text("✓ already in your library", fontSize = 11.sp, color = LocalAccentText.current, modifier = Modifier.padding(start = 4.dp, top = 2.dp))
        else if (value.trim().length >= 2 && sugg.isEmpty() && picked != value.trim()) {
            Text("New ${if (kind == "artist") "artist" else "album"}: not in your library yet", fontSize = 11.sp, color = cs.onSurfaceVariant, modifier = Modifier.padding(start = 4.dp, top = 2.dp))
        }
        if (focused && sugg.isNotEmpty() && !exact) {
            Column(Modifier.fillMaxWidth().background2(cs.surfaceVariant)) {
                sugg.forEach { (name, by) ->
                    Row(
                        Modifier.fillMaxWidth().height(44.dp).clickable {
                            picked = name; onValue(name); onPick(name, by); sugg = emptyList()
                        }.padding(horizontal = 14.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(name, fontSize = 14.sp, maxLines = 1, modifier = Modifier.weight(1f, fill = false))
                        if (by != null) Text("  ·  $by", fontSize = 12.sp, color = cs.onSurfaceVariant, maxLines = 1)
                    }
                }
            }
        }
    }
}
