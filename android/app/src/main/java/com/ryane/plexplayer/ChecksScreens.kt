package com.ryane.plexplayer

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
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

private fun mb(bytes: Long?): String = if (bytes == null || bytes <= 0) "" else "%.1f MB".format(bytes / 1048576.0)

/** Step 2 of the library cleanup: runs the checks in the background and lists what they found. Nothing is changed here. */
@Composable
fun ChecksScreen(onBack: () -> Unit, onOpen: (String) -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var st by remember { mutableStateOf<CheckStatus?>(null) }
    var err by remember { mutableStateOf("") }
    LaunchedEffect(Unit) {
        while (true) {
            runCatching { api.checkStatus() }.onSuccess { st = it; err = "" }.onFailure { err = "Could not reach the backend: ${it.message}" }
            delay(2000)
        }
    }
    Column(Modifier.fillMaxWidth()) {
        TopBar("Cleanup checks", onBack)
        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Reads your library and decodes every file to find problems. It never changes or moves anything. You decide what to do with each result.",
                fontSize = 13.sp, color = cs.onSurfaceVariant)
            val s = st
            if (err.isNotEmpty()) Text(err, color = cs.error, fontSize = 13.sp)
            if (s != null) {
                Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(14.dp)).padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    if (s.running) {
                        Text(s.phase, fontWeight = FontWeight.SemiBold)
                        val frac = if (s.total > 0) (s.done.toFloat() / s.total).coerceIn(0f, 1f) else 0f
                        LinearProgressIndicator(progress = { frac }, modifier = Modifier.fillMaxWidth())
                        Text("${s.done} of ${s.total}", fontSize = 12.sp, color = cs.onSurfaceVariant)
                        PillChip("Stop", false, Modifier.fillMaxWidth()) { scope.launch { runCatching { api.checkCancel() } } }
                        Text("It keeps running on the server if you close the app, and carries on after a restart.", fontSize = 12.sp, color = cs.onSurfaceVariant)
                    } else {
                        Text(
                            if (s.have_results) "Last scan finished " + s.finished_at.take(16).replace('T', ' ') else "No scan yet",
                            fontWeight = FontWeight.SemiBold,
                        )
                        if (s.error.isNotEmpty()) Text(s.error, color = cs.error, fontSize = 13.sp)
                        PillChip(if (s.have_results) "Scan again" else "Start scan", true, Modifier.fillMaxWidth()) {
                            scope.launch { runCatching { api.checkStart() } }
                        }
                        if (s.have_results) Text("Files that were already checked and have not changed are skipped, so a second scan is faster.", fontSize = 12.sp, color = cs.onSurfaceVariant)
                    }
                }
                if (s.have_results) {
                    CheckRow("Duplicates", "Same song more than once", s.duplicates) { onOpen("duplicates") }
                    CheckRow("Won't play", "Missing, empty or damaged files", s.unplayable) { onOpen("unplayable") }
                    CheckRow("Missing tags", "No album, artist or track number", s.missing_tags) { onOpen("missing") }
                    if (s.running) Text("Counts for the won't-play check grow while the scan runs.", fontSize = 12.sp, color = cs.onSurfaceVariant)
                }
            }
            Spacer(Modifier.height(24.dp))
        }
    }
}

@Composable
private fun CheckRow(title: String, sub: String, count: Int, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    Row(
        Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(14.dp)).clickable(onClick = onClick).padding(16.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(title, fontWeight = FontWeight.SemiBold)
            Text(sub, fontSize = 12.sp, color = cs.onSurfaceVariant)
        }
        Text(count.toString(), fontSize = 20.sp, fontWeight = FontWeight.Bold, color = if (count > 0) cs.primary else cs.onSurfaceVariant)
        Text("  ›", fontSize = 20.sp, color = cs.onSurfaceVariant)
    }
}

@Composable
fun CheckListScreen(kind: String, onBack: () -> Unit, onEditTags: (Track) -> Unit) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var tick by remember { mutableStateOf(0) }
    var items by remember { mutableStateOf<List<CheckItem>>(emptyList()) }
    var groups by remember { mutableStateOf<List<DupGroup>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var msg by remember { mutableStateOf("") }
    var filter by remember { mutableStateOf("All") }
    var confirm by remember { mutableStateOf<Pair<String, () -> Unit>?>(null) }
    val keepPick = remember { mutableStateMapOf<String, String>() }
    val waves = remember { mutableStateMapOf<String, List<Float>>() }
    val ignoreKind = when (kind) { "duplicates" -> "duplicate"; "missing" -> "missing"; else -> "unplayable" }

    LaunchedEffect(kind, tick) {
        loading = true
        runCatching {
            if (kind == "duplicates") groups = api.checkDuplicates()
            else items = if (kind == "missing") api.checkMissing() else api.checkUnplayable()
        }.onFailure { error = it.message ?: "failed" }
        loading = false
    }
    fun listen(it: CheckItem) = player.playQueue(listOf(it.toTrack()), 0, "Check")
    fun trash(ids: List<String>) {
        scope.launch {
            msg = runCatching { api.deleteFiles(ids) }.map { "Moved ${it.moved} file(s) to the trash. Plex is rescanning." }.getOrElse { "Failed: ${it.message}" }
            tick++
        }
    }

    val title = when (kind) { "duplicates" -> "Duplicates"; "missing" -> "Missing tags"; else -> "Won't play" }
    Column(Modifier.fillMaxWidth()) {
        TopBar(title, onBack)
        if (kind == "missing") {
            Row(Modifier.padding(horizontal = 16.dp).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                for (f in listOf("All", "No album", "No artist", "No track number"))
                    PillChip(f.removePrefix("No ").replaceFirstChar { it.uppercase() }.let { if (f == "All") "All" else "No $it".lowercase().replaceFirstChar { c -> c.uppercase() } },
                        filter == f, Modifier.weight(1f)) { filter = f }
            }
        }
        if (msg.isNotEmpty()) Text(msg, color = LocalAccentText.current, fontSize = 13.sp, modifier = Modifier.padding(16.dp, 8.dp))
        if (error.isNotEmpty()) Text(error, color = cs.error, modifier = Modifier.padding(16.dp))
        if (loading && items.isEmpty() && groups.isEmpty()) Text("Loading…", color = cs.onSurfaceVariant, modifier = Modifier.padding(16.dp))
        LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (!loading && items.isEmpty() && groups.isEmpty()) item { Text("Nothing found.", color = cs.onSurfaceVariant) }
            if (kind == "duplicates") {
                items(groups, key = { it.key }) { g ->
                    val keepId = keepPick[g.key] ?: g.items.firstOrNull { it.keep }?.id ?: g.items.first().id
                    Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(14.dp)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text("${g.items.first().artist ?: ""} — ${g.items.first().title}", fontWeight = FontWeight.SemiBold)
                        g.items.forEach { it ->
                            val keepThis = it.id == keepId
                            Column(Modifier.fillMaxWidth().background(if (keepThis) cs.primary.copy(alpha = 0.12f) else cs.background, RoundedCornerShape(10.dp)).padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                                val keepItem = g.items.firstOrNull { x -> x.id == keepId }
                                val delta = if (keepItem != null && !keepThis) it.duration_s - keepItem.duration_s else 0.0
                                Row(verticalAlignment = Alignment.CenterVertically) {
                                    Text(dupTime(it.duration_s), fontSize = 18.sp, fontWeight = FontWeight.Bold)
                                    if (kotlin.math.abs(delta) >= 0.5) Text("  " + (if (delta > 0) "+" else "−") + "%.1fs vs the kept one".format(kotlin.math.abs(delta)), fontSize = 12.sp, color = cs.error)
                                }
                                DupWave(it, g.items.maxOf { x -> x.duration_s }, waves, keepThis)
                                Text(listOfNotNull(it.album, (it.codec ?: "").uppercase().ifEmpty { null }, it.bitrate?.let { b -> "$b kbps" }, mb(it.size).ifEmpty { null }, "${it.plays} plays").joinToString(" · "), fontSize = 13.sp)
                                if (it.keep) Text("Suggested to keep (best quality, tags, plays)", fontSize = 11.sp, color = cs.primary)
                                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                    PillChip("Listen", false, Modifier.weight(1f)) { listen(it) }
                                    PillChip(if (keepThis) "Keeping" else "Keep this", keepThis, Modifier.weight(1f)) { keepPick[g.key] = it.id }
                                }
                            }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            PillChip("Trash the others", true, Modifier.weight(1f)) {
                                val others = g.items.filter { it.id != keepId }.map { it.id }
                                confirm = "Move ${others.size} file(s) to the cleanup trash? You can restore them from the trash." to { trash(others) }
                            }
                            PillChip("Keep both", false, Modifier.weight(1f)) {
                                scope.launch { runCatching { api.checkIgnore("duplicate", g.key) }; tick++ }
                            }
                        }
                    }
                }
            } else {
                val shown = if (kind == "missing" && filter != "All") items.filter { (it.detail ?: "").contains(filter) } else items
                items(shown, key = { it.id }) { it ->
                    Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(14.dp)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                            Art(it.thumb, 48.dp, 8.dp)
                            Column(Modifier.weight(1f)) {
                                Text(it.title, fontWeight = FontWeight.SemiBold, maxLines = 1)
                                Text(listOfNotNull(it.artist, it.album).joinToString(" · "), fontSize = 12.sp, color = cs.onSurfaceVariant, maxLines = 1)
                            }
                        }
                        Text(it.detail ?: "", fontSize = 12.sp, color = if (kind == "unplayable") cs.error else cs.onSurfaceVariant)
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            PillChip("Listen", false, Modifier.weight(1f)) { listen(it) }
                            PillChip("Edit tags", false, Modifier.weight(1f)) { onEditTags(it.toTrack()) }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            PillChip("Delete", false, Modifier.weight(1f)) {
                                confirm = "Move \"${it.title}\" to the cleanup trash? You can restore it from the trash." to { trash(listOf(it.id)) }
                            }
                            PillChip("Ignore", false, Modifier.weight(1f)) {
                                scope.launch { runCatching { api.checkIgnore(ignoreKind, it.id) }; tick++ }
                            }
                        }
                    }
                }
            }
        }
    }
    confirm?.let { (text, action) ->
        ConfirmDialog("Move to trash", text, "Move to trash", { confirm = null }) { confirm = null; action() }
    }
}


private fun dupTime(s: Double): String {
    val t = s.toInt()
    return "%d:%02d".format(t / 60, t % 60)
}

/** The song's waveform drawn as wide as its length compared with the longest copy, so differences are easy to see. */
@Composable
private fun DupWave(item: CheckItem, maxDur: Double, cache: androidx.compose.runtime.snapshots.SnapshotStateMap<String, List<Float>>, highlight: Boolean) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    LaunchedEffect(item.id) {
        if (cache[item.id] == null) cache[item.id] = runCatching { api.audioPeaks(item.id, 0.0, 0.0, 120).points }.getOrDefault(emptyList())
    }
    val pts = cache[item.id]
    val frac = if (maxDur > 0) (item.duration_s / maxDur).toFloat().coerceIn(0.05f, 1f) else 1f
    val color = if (highlight) cs.primary else cs.onSurfaceVariant
    Box(Modifier.fillMaxWidth().height(48.dp), contentAlignment = Alignment.CenterStart) {
        when {
            pts == null -> Text("Loading waveform…", fontSize = 11.sp, color = cs.onSurfaceVariant)
            pts.isEmpty() -> Text("Waveform not available for this file", fontSize = 11.sp, color = cs.onSurfaceVariant)
            else -> androidx.compose.foundation.Canvas(Modifier.fillMaxWidth(frac).height(48.dp)) {
                val w = size.width / pts.size
                val mid = size.height / 2
                pts.forEachIndexed { i, p ->
                    val h = (p.coerceIn(0f, 1f) * mid).coerceAtLeast(1f)
                    val x = i * w + w / 2
                    drawLine(color, androidx.compose.ui.geometry.Offset(x, mid - h), androidx.compose.ui.geometry.Offset(x, mid + h), strokeWidth = (w * 0.75f).coerceAtLeast(1f))
                }
            }
        }
    }
}

private val FLAG_LABELS = mapOf("explicit" to "Needs explicit version", "removal" to "Remove", "broken" to "Broken file", "attention" to "Needs attention")

/** Every song you marked from the long-press menu: needs explicit version, remove, broken file or needs attention. */
@Composable
fun FlagsScreen(onBack: () -> Unit, onEditTags: (Track) -> Unit, onAlbum: (CheckItem) -> Unit = {}) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var tick by remember { mutableStateOf(0) }
    var items by remember { mutableStateOf<List<CheckItem>>(emptyList()) }
    var loading by remember { mutableStateOf(true) }
    var error by remember { mutableStateOf("") }
    var msg by remember { mutableStateOf("") }
    var filter by remember { mutableStateOf("all") }
    var confirm by remember { mutableStateOf<Pair<String, () -> Unit>?>(null) }
    LaunchedEffect(tick) {
        loading = true
        runCatching { api.flagsDetail() }.onSuccess { items = it; error = "" }.onFailure { error = it.message ?: "failed" }
        loading = false
    }
    Column(Modifier.fillMaxWidth()) {
        TopBar("Flagged songs", onBack)
        Row(Modifier.padding(horizontal = 16.dp).fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            for ((k, label) in listOf("all" to "All", "explicit" to "Explicit", "removal" to "Remove", "broken" to "Broken"))
                PillChip(label, filter == k, Modifier.weight(1f)) { filter = k }
        }
        if (msg.isNotEmpty()) Text(msg, color = LocalAccentText.current, fontSize = 13.sp, modifier = Modifier.padding(16.dp, 8.dp))
        if (error.isNotEmpty()) Text(error, color = cs.error, modifier = Modifier.padding(16.dp))
        if (loading && items.isEmpty()) Text("Loading…", color = cs.onSurfaceVariant, modifier = Modifier.padding(16.dp))
        val shown = if (filter == "all") items else items.filter { it.detail == filter }
        LazyColumn(contentPadding = androidx.compose.foundation.layout.PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            if (!loading && shown.isEmpty()) item { Text("No flagged songs.", color = cs.onSurfaceVariant) }
            items(shown, key = { it.id }) { it ->
                Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(14.dp)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        Art(it.thumb, 48.dp, 8.dp)
                        Column(Modifier.weight(1f)) {
                            Text(it.title, fontWeight = FontWeight.SemiBold, maxLines = 1)
                            Text(listOfNotNull(it.artist, it.album).joinToString(" · "), fontSize = 12.sp, color = cs.onSurfaceVariant, maxLines = 1)
                        }
                    }
                    Text(FLAG_LABELS[it.detail] ?: (it.detail ?: ""), fontSize = 12.sp, color = cs.primary)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        PillChip("Listen", false, Modifier.weight(1f)) { player.playQueue(listOf(it.toTrack()), 0, "Flagged") }
                        PillChip("Edit tags", false, Modifier.weight(1f)) { onEditTags(it.toTrack()) }
                        if (it.album_id != null) PillChip("Go to album", false, Modifier.weight(1f)) { onAlbum(it) }
                    }
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        PillChip("Clear flag", false, Modifier.weight(1f)) { scope.launch { runCatching { api.clearFlag(it.id) }; tick++ } }
                        PillChip("Delete", false, Modifier.weight(1f)) {
                            confirm = "Move \"${it.title}\" to the cleanup trash? You can restore it from the trash." to {
                                scope.launch {
                                    msg = runCatching { api.deleteFiles(listOf(it.id)) }.map { r -> "Moved ${r.moved} file(s) to the trash. Plex is rescanning." }.getOrElse { e -> "Failed: ${e.message}" }
                                    runCatching { api.clearFlag(it.id) }
                                    tick++
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    confirm?.let { (text, action) ->
        ConfirmDialog("Move to trash", text, "Move to trash", { confirm = null }) { confirm = null; action() }
    }
}
