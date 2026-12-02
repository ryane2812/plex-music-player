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
import androidx.compose.material3.Checkbox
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
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch

/** Library cleanup: suspicious artists with Keep / Fix / Skip, plus the change log with Undo. */
@Composable
fun CleanupScreen(onBack: () -> Unit, onFix: (SuspArtist) -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var tab by remember { mutableStateOf(0) }
    val hidden = remember { mutableStateListOf<String>() }

    Column(Modifier.fillMaxWidth()) {
        TopBar("Library cleanup", onBack)
        Row(Modifier.padding(horizontal = 16.dp), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PillChip("Review", tab == 0, Modifier.weight(1f)) { tab = 0 }
            PillChip("Changes", tab == 1, Modifier.weight(1f)) { tab = 1 }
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
        } else {
            ChangesTab()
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
    Loaded({ api.tagLog() }, tick) { log ->
        LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (msg.isNotEmpty()) item { Text(msg, color = LocalAccentText.current) }
            if (log.isEmpty()) item { Text("No changes yet.", color = cs.onSurfaceVariant) }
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
            val editable = rows.filter { it.found && it.writable }

            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text("${rows.size} tracks. ${editable.size} can be edited.", color = cs.onSurfaceVariant, fontSize = 13.sp)
                if (editable.size < rows.size) {
                    Text(
                        "Some files are not found or read-only. Check that MUSIC_HOST_PATH is set in Dockge and the music folder is mounted.",
                        color = cs.error, fontSize = 13.sp,
                    )
                }
                OutlinedTextField(artistName, { artistName = it }, label = { Text("Artist (also set as album artist)") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(
                    album, { album = it }, singleLine = true, modifier = Modifier.fillMaxWidth(),
                    label = { Text(if (albums.size > 1) "Album (blank = use each file's folder)" else "Album") },
                )
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Clean titles (remove track numbers from the name)", modifier = Modifier.weight(1f), fontSize = 14.sp)
                    Switch(clean, { clean = it })
                }
                Text("Preview", fontWeight = FontWeight.SemiBold)
                rows.take(12).forEach { r ->
                    val newTitle = if (clean) r.suggested.str("title") else null
                    Text(
                        "${r.current.str("title") ?: r.plex_title}  →  ${newTitle ?: r.current.str("title") ?: r.plex_title}",
                        fontSize = 12.sp, color = cs.onSurfaceVariant, maxLines = 1,
                    )
                }
                if (rows.size > 12) Text("…and ${rows.size - 12} more", fontSize = 12.sp, color = cs.onSurfaceVariant)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(backedUp, { backedUp = it })
                    Text("I have backed up my music folder", fontSize = 14.sp)
                }
                PillChip(if (busy) "Writing…" else "Apply to ${editable.size} files", backedUp && !busy && artistName.isNotBlank() && editable.isNotEmpty(), Modifier.fillMaxWidth()) {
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
        }
    }
}

/** Edit the tags of one song's file. */
@Composable
fun TagEditScreen(track: Track, onBack: () -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    Column(Modifier.fillMaxWidth()) {
        TopBar("Edit tags", onBack)
        Loaded({ listOf(api.trackTags(track.id)) }, track.id) { l ->
            val t = l[0]
            var title by remember { mutableStateOf(t.tags.str("title") ?: "") }
            var artist by remember { mutableStateOf(t.tags.str("artist") ?: "") }
            var albumArtist by remember { mutableStateOf(t.tags.str("albumartist") ?: "") }
            var album by remember { mutableStateOf(t.tags.str("album") ?: "") }
            var num by remember { mutableStateOf((t.tags.str("tracknumber") ?: "").substringBefore("/")) }
            var backedUp by remember { mutableStateOf(false) }
            var result by remember { mutableStateOf<String?>(null) }
            var batch by remember { mutableStateOf<String?>(null) }
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Text(t.path, fontSize = 11.sp, color = cs.onSurfaceVariant)
                if (!t.found) Text("This file is not visible to the backend. Mount the music folder and set MUSIC_HOST_PATH.", color = cs.error, fontSize = 13.sp)
                else if (!t.writable) Text("This file is read-only for the backend.", color = cs.error, fontSize = 13.sp)
                OutlinedTextField(title, { title = it }, label = { Text("Title") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(artist, { artist = it }, label = { Text("Artist") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(albumArtist, { albumArtist = it }, label = { Text("Album artist") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(album, { album = it }, label = { Text("Album") }, singleLine = true, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(num, { num = it.filter(Char::isDigit) }, label = { Text("Track number") }, singleLine = true, modifier = Modifier.fillMaxWidth())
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
                    Checkbox(backedUp, { backedUp = it })
                    Text("I have backed up my music folder", fontSize = 14.sp)
                }
                PillChip("Save to file", backedUp && t.found && t.writable, Modifier.fillMaxWidth()) {
                    val c = Change(track.id, artist.ifBlank { null }, albumArtist.ifBlank { null }, album.ifBlank { null },
                        title.ifBlank { null }, num.toIntOrNull())
                    scope.launch {
                        runCatching { api.applyTags(listOf(c), backedUp) }
                            .onSuccess { batch = it.batch_id; result = if (it.written > 0) "Saved. Plex is rescanning." else "Nothing to change." }
                            .onFailure { result = "Failed: ${it.message}" }
                    }
                }
                result?.let { Text(it, color = LocalAccentText.current, fontSize = 13.sp) }
                batch?.let { b ->
                    PillChip("Undo", false, Modifier.fillMaxWidth()) {
                        scope.launch {
                            result = runCatching { api.undoTags(b) }.map { "Restored." }.getOrElse { "Undo failed: ${it.message}" }
                            batch = null
                        }
                    }
                }
                Spacer(Modifier.height(24.dp))
            }
        }
    }
}
