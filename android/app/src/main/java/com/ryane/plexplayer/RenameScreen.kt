package com.ryane.plexplayer

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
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

/** Step 3 of the library cleanup: rename files and folders from their tags, one album or artist at a time. */
@Composable
fun RenameScreen(scope0: String, id0: String?, name0: String?, onBack: () -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var kind by remember { mutableStateOf(scope0) }
    var pick by remember { mutableStateOf(if (id0 != null) id0 to (name0 ?: "") else null) }
    var query by remember { mutableStateOf("") }
    var results by remember { mutableStateOf<List<Pair<String, String>>>(emptyList()) }
    var preview by remember { mutableStateOf<RenamePreview?>(null) }
    var loading by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf("") }
    var backedUp by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var msg by remember { mutableStateOf("") }
    var confirm by remember { mutableStateOf(false) }
    var log by remember { mutableStateOf<List<RenameLogItem>>(emptyList()) }
    var tick by remember { mutableStateOf(0) }

    LaunchedEffect(tick) { log = runCatching { api.renameLog() }.getOrDefault(emptyList()) }
    LaunchedEffect(query, kind) {
        val q = query.trim()
        if (q.length < 2) { results = emptyList(); return@LaunchedEffect }
        delay(250)
        results = runCatching {
            val r = api.search(q)
            if (kind == "album") r.albums.map { it.id to (it.title + (it.artist?.let { a -> " · $a" } ?: "")) }
            else r.artists.map { it.id to it.name }
        }.getOrDefault(emptyList())
    }
    LaunchedEffect(pick, kind, tick) {
        val p = pick
        preview = null; error = ""
        if (p == null) return@LaunchedEffect
        loading = true
        runCatching { api.renamePreview(kind, p.first) }.onSuccess { preview = it }.onFailure { error = "Could not plan the rename: ${it.message}" }
        loading = false
    }

    Column(Modifier.fillMaxWidth()) {
        TopBar("Rename files", onBack)
        LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item {
                Text("Files become Artist/Album/01 - Title using the tags (album artist first). Songs with missing tags are skipped, so run the cleanup checks and fix tags first. Nothing happens until you approve, and each batch can be undone.",
                    fontSize = 12.sp, color = cs.onSurfaceVariant)
            }
            item {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PillChip("One album", kind == "album", Modifier.weight(1f)) { if (kind != "album") { kind = "album"; pick = null; query = ""; msg = "" } }
                    PillChip("A whole artist", kind == "artist", Modifier.weight(1f)) { if (kind != "artist") { kind = "artist"; pick = null; query = ""; msg = "" } }
                }
            }
            if (pick == null) {
                item {
                    OutlinedTextField(query, { query = it }, label = { Text(if (kind == "album") "Search for an album" else "Search for an artist") },
                        singleLine = true, modifier = Modifier.fillMaxWidth())
                }
                items(results, key = { it.first }) { r ->
                    Text(r.second, modifier = Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(12.dp))
                        .clickable { pick = r; msg = ""; backedUp = false }.padding(14.dp))
                }
            } else {
                item {
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text(pick!!.second, fontWeight = FontWeight.SemiBold, modifier = Modifier.weight(1f))
                        PillChip("Change", false) { pick = null; msg = "" }
                    }
                }
                if (loading) item { Text("Planning…", color = cs.onSurfaceVariant) }
                if (error.isNotEmpty()) item { Text(error, color = cs.error) }
                preview?.let { p ->
                    val ok = p.rows.filter { it.status == "ok" }
                    val same = p.rows.count { it.status == "no change" }
                    val skipped = p.rows.filter { it.status != "ok" && it.status != "no change" }
                    item {
                        Text("${ok.size} to rename · $same already correct · ${skipped.size} skipped" + if (p.sidecars > 0) " · ${p.sidecars} cover/lyrics file(s) will move along" else "",
                            fontWeight = FontWeight.SemiBold)
                    }
                    if (ok.isNotEmpty()) {
                        item { Text("Will be renamed", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp)) }
                        items(ok, key = { "ok" + it.track_id }) { r ->
                            Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(10.dp)).padding(10.dp)) {
                                Text(r.old ?: "", fontSize = 11.sp, color = cs.onSurfaceVariant)
                                Text("→ " + (r.new ?: ""), fontSize = 12.sp)
                            }
                        }
                    }
                    if (skipped.isNotEmpty()) {
                        item { Text("Skipped", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 4.dp)) }
                        items(skipped, key = { "sk" + it.track_id }) { r ->
                            Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(10.dp)).padding(10.dp)) {
                                Text(r.title, fontSize = 13.sp, fontWeight = FontWeight.SemiBold)
                                Text(r.old ?: "", fontSize = 11.sp, color = cs.onSurfaceVariant)
                                Text(r.status, fontSize = 12.sp, color = cs.error)
                            }
                        }
                    }
                    if (ok.isNotEmpty()) item {
                        Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.padding(top = 8.dp)) {
                            Text("Your play history and ranks are kept: after Plex rescans, the app links them to the songs' new Plex entries automatically (can take a few minutes).",
                                fontSize = 12.sp, color = cs.onSurfaceVariant)
                            Row(verticalAlignment = Alignment.CenterVertically) {
                                Checkbox(backedUp, { backedUp = it })
                                Text("I have backed up my music folder", fontSize = 14.sp)
                            }
                            PillChip(if (busy) "Renaming…" else "Rename ${ok.size} file(s)", true, Modifier.fillMaxWidth(), enabled = backedUp && !busy) { confirm = true }
                        }
                    }
                }
            }
            if (msg.isNotEmpty()) item { Text(msg, color = LocalAccentText.current, fontSize = 13.sp) }
            if (log.isNotEmpty()) {
                item { Text("Recent renames", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 12.dp)) }
                items(log, key = { "log" + it.batch_id }) { b ->
                    Row(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(12.dp)).padding(14.dp), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(b.name ?: "Batch", fontWeight = FontWeight.SemiBold, maxLines = 1)
                            Text("${b.files} file(s) · " + b.at.take(16).replace('T', ' ') + if (b.undone) " · undone" else "", fontSize = 12.sp, color = cs.onSurfaceVariant)
                        }
                        if (!b.undone) PillChip("Undo", false) {
                            scope.launch {
                                msg = runCatching { api.renameUndo(b.batch_id) }.map { "Files put back. Plex is rescanning." }.getOrElse { "Undo failed: ${it.message}" }
                                tick++
                            }
                        }
                    }
                }
            }
            item { Spacer(Modifier.height(32.dp)) }
        }
    }
    if (confirm) {
        ConfirmDialog("Rename files", "Move and rename the files for \"${pick?.second}\"? Plex will rescan afterwards. You can undo this batch.", "Rename",
            { confirm = false }) {
            confirm = false
            val p = pick ?: return@ConfirmDialog
            busy = true; msg = ""
            scope.launch {
                runCatching { api.renameApply(kind, p.first, backedUp) }
                    .onSuccess {
                        msg = if (it.moved > 0) "Renamed ${it.moved} file(s). Plex is rescanning." + (if (it.errors.isNotEmpty()) " ${it.errors.size} failed: ${it.errors.first().error}" else "")
                        else (it.message ?: "Nothing was renamed.") + (it.errors.firstOrNull()?.let { e -> " " + e.error } ?: "")
                        backedUp = false
                    }
                    .onFailure { msg = "Failed: ${it.message}" }
                busy = false
                tick++
            }
        }
    }
}
