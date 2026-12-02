package com.ryane.plexplayer

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Checkbox
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private fun fmtS(s: Double): String {
    val t = s.coerceAtLeast(0.0)
    val m = (t / 60).toInt()
    return "%d:%04.1f".format(m, t - m * 60)
}

/** The parts of the song that remain after removing the cut ranges. */
fun keepRanges(dur: Double, cuts: List<Pair<Double, Double>>): List<Pair<Double, Double>> {
    val spans = cuts.map { maxOf(0.0, it.first) to minOf(dur, it.second) }.filter { it.second > it.first }.sortedBy { it.first }
    val merged = mutableListOf<Pair<Double, Double>>()
    for (s in spans) {
        if (merged.isNotEmpty() && s.first <= merged.last().second) merged[merged.size - 1] = merged.last().first to maxOf(merged.last().second, s.second)
        else merged.add(s)
    }
    val keep = mutableListOf<Pair<Double, Double>>()
    var pos = 0.0
    for ((a, b) in merged) {
        if (a - pos >= 0.2) keep.add(pos to a)
        pos = maxOf(pos, b)
    }
    if (dur - pos >= 0.2) keep.add(pos to dur)
    return keep
}

/** Trim a song: select a range on the waveform, remove it, preview the result, then save it to the file. */
@Composable
fun AudioEditScreen(track: Track, onBack: () -> Unit) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var analysis by remember { mutableStateOf<Analysis?>(null) }
    var wave by remember { mutableStateOf<List<Float>>(emptyList()) }
    var loadErr by remember { mutableStateOf<String?>(null) }
    var sel by remember { mutableStateOf<Pair<Double, Double>?>(null) }
    val cuts = remember { mutableStateListOf<Pair<Double, Double>>() }
    var backedUp by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf("") }
    var editId by remember { mutableStateOf<Int?>(null) }

    LaunchedEffect(track.id) {
        if (player.current?.id != track.id || player.previewing) player.playQueue(listOf(track), 0, "Trim")
        runCatching { api.audioAnalyze(track.id) }.onSuccess { analysis = it }.onFailure { loadErr = it.message }
        wave = runCatching { api.waveform(track.id, 400) }.getOrDefault(emptyList())
    }
    LaunchedEffect(Unit) { while (true) { player.tick(); delay(250) } }

    Column(Modifier.fillMaxWidth()) {
        TopBar("Trim: ${track.title}", onBack)
        val an = analysis
        if (an == null) {
            Text(loadErr?.let { "Could not analyse the file: $it" } ?: "Analysing the song… this takes a few seconds.",
                color = cs.onSurfaceVariant, modifier = Modifier.padding(16.dp))
            return@Column
        }
        val dur = an.duration_s
        val mids = an.silences.map { (it.start + it.end) / 2 }
        val playhead: Double? = if (player.previewing) null else player.positionMs / 1000.0
        fun setSel(a: Double, b: Double) {
            val lo = minOf(a, b).coerceIn(0.0, dur)
            val hi = maxOf(a, b).coerceIn(0.0, dur)
            sel = if (hi - lo >= 0.1) lo to hi else null
        }
        fun snap(x: Double): Double = mids.minByOrNull { kotlin.math.abs(it - x) }?.takeIf { kotlin.math.abs(it - x) <= 2.5 } ?: x
        val keep = keepRanges(dur, cuts.toList())
        val newDur = keep.sumOf { it.second - it.first }

        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Drag across the waveform to select a part. Tap to jump there. Red parts will be removed.", fontSize = 12.sp, color = cs.onSurfaceVariant)
            EditWave(
                if (wave.size > 8) wave else List(200) { 0.3f }, dur, cuts.toList(), sel, playhead,
                onTap = { s ->
                    if (player.previewing) player.playQueue(listOf(track), 0, "Trim")
                    player.seekTo((s * 1000).toLong().coerceAtLeast(0))
                },
                onSelect = { a, b -> setSel(a, b) },
            )
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(fmtS(playhead ?: 0.0), fontSize = 12.sp, color = cs.onSurfaceVariant)
                Text(sel?.let { "Selected ${fmtS(it.first)} – ${fmtS(it.second)} (${"%.1f".format(it.second - it.first)}s)" } ?: "Nothing selected", fontSize = 12.sp)
                Text(fmtS(dur), fontSize = 12.sp, color = cs.onSurfaceVariant)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillChip("Start → here", false, Modifier.weight(1f)) { setSel(0.0, playhead ?: 0.0) }
                PillChip("Here → end", false, Modifier.weight(1f)) { setSel(playhead ?: 0.0, dur) }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillChip("Listen to selection", false, Modifier.weight(1f), enabled = sel != null) {
                    sel?.let { player.previewRanges(track, listOf(it), dur) }
                }
                PillChip("Snap to gaps", false, Modifier.weight(1f), enabled = sel != null) {
                    sel?.let { setSel(snap(it.first), snap(it.second)) }
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                PillChip("Start −", false, Modifier.weight(1f), enabled = sel != null) { sel?.let { setSel(it.first - 0.25, it.second) } }
                PillChip("Start +", false, Modifier.weight(1f), enabled = sel != null) { sel?.let { setSel(it.first + 0.25, it.second) } }
                PillChip("End −", false, Modifier.weight(1f), enabled = sel != null) { sel?.let { setSel(it.first, it.second - 0.25) } }
                PillChip("End +", false, Modifier.weight(1f), enabled = sel != null) { sel?.let { setSel(it.first, it.second + 0.25) } }
            }
            PillChip("Remove selection", true, Modifier.fillMaxWidth(), enabled = sel != null) {
                sel?.let { cuts.add(it) }
                sel = null
            }

            if (an.suggestions.isNotEmpty()) {
                Text("Suggestions (check by ear)", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 6.dp))
                Text("Guessed from silences and your skips. I can't hear speech, so listen before removing.", fontSize = 12.sp, color = cs.onSurfaceVariant)
                an.suggestions.forEach { s ->
                    Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(12.dp)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Text("${fmtS(s.start)} – ${fmtS(s.end)}", fontWeight = FontWeight.SemiBold, fontSize = 14.sp)
                        Text(s.reason, fontSize = 12.sp, color = cs.onSurfaceVariant)
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            PillChip("Listen", false, Modifier.weight(1f)) { player.previewRanges(track, listOf(s.start to s.end), dur) }
                            PillChip("Select", false, Modifier.weight(1f)) { setSel(s.start, s.end) }
                        }
                    }
                }
            }

            if (cuts.isNotEmpty()) {
                Text("Will be removed", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 6.dp))
                cuts.toList().forEachIndexed { i, c ->
                    Row(Modifier.fillMaxWidth().height(40.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("${fmtS(c.first)} – ${fmtS(c.second)}  (${"%.1f".format(c.second - c.first)}s)", modifier = Modifier.weight(1f), fontSize = 14.sp)
                        Box(Modifier.size(40.dp).clickable { cuts.removeAt(i) }, contentAlignment = Alignment.Center) { Text("✕", fontSize = 16.sp) }
                    }
                }
                Text("Result: ${fmtS(newDur)} (was ${fmtS(dur)})", fontWeight = FontWeight.SemiBold)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PillChip("Preview result", false, Modifier.weight(1f), enabled = keep.isNotEmpty()) { player.previewRanges(track, keep, dur) }
                    PillChip("Back to song", false, Modifier.weight(1f)) { player.playQueue(listOf(track), 0, "Trim") }
                }
                Text("Applying replaces the file. The untouched original is kept in the cleanup trash, and Undo (Library cleanup, Changes) restores it.", fontSize = 12.sp, color = cs.onSurfaceVariant)
                if (!an.writable) Text("This file is read-only for the backend, so it can't be edited.", color = cs.error, fontSize = 12.sp)
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(backedUp, { backedUp = it })
                    Text("I have backed up my music folder", fontSize = 14.sp)
                }
                PillChip(if (busy) "Editing…" else "Apply to file", true, Modifier.fillMaxWidth(), enabled = backedUp && !busy && an.writable && keep.isNotEmpty()) {
                    busy = true; result = ""
                    scope.launch {
                        runCatching { api.audioEdit(track.id, keep, backedUp) }
                            .onSuccess {
                                result = "Saved. ${fmtS(it.old_duration)} → ${fmtS(it.new_duration)}. Plex is rescanning."
                                editId = it.edit_id
                                cuts.clear(); sel = null
                                player.playQueue(listOf(track), 0, "Trim")
                            }
                            .onFailure { result = "Failed: ${it.message}" }
                        busy = false
                    }
                }
            }
            if (result.isNotEmpty()) Text(result, color = LocalAccentText.current, fontSize = 13.sp)
            editId?.let { id ->
                PillChip("Undo this edit", false, Modifier.fillMaxWidth()) {
                    scope.launch {
                        result = runCatching { api.audioUndo(id) }.map { "Original restored. Plex is rescanning." }.getOrElse { "Undo failed: ${it.message}" }
                        editId = null
                    }
                }
            }
            Spacer(Modifier.height(32.dp))
        }
    }
}

@Composable
private fun EditWave(
    points: List<Float>, dur: Double, cuts: List<Pair<Double, Double>>, sel: Pair<Double, Double>?, playhead: Double?,
    onTap: (Double) -> Unit, onSelect: (Double, Double) -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    val played = cs.primary
    val rest = cs.onSurfaceVariant.copy(alpha = 0.4f)
    val cutColor = cs.error
    val selBg = cs.primary.copy(alpha = 0.25f)
    val line = cs.onSurface
    var dragStart by remember { mutableStateOf<Float?>(null) }
    Canvas(
        Modifier.fillMaxWidth().height(120.dp)
            .pointerInput(dur) { detectTapGestures { o -> onTap(o.x / size.width * dur) } }
            .pointerInput(dur) {
                detectHorizontalDragGestures(
                    onDragStart = { o -> dragStart = o.x },
                    onDragEnd = { dragStart = null },
                    onDragCancel = { dragStart = null },
                    onHorizontalDrag = { change, _ ->
                        val s = dragStart ?: change.position.x
                        onSelect(s / size.width * dur, change.position.x / size.width * dur)
                    },
                )
            },
    ) {
        val n = points.size.coerceAtLeast(1)
        val w = size.width / n
        val mid = size.height / 2
        val maxH = size.height / 2 - 2.dp.toPx()
        sel?.let { (a, b) ->
            val x1 = (a / dur * size.width).toFloat()
            val x2 = (b / dur * size.width).toFloat()
            drawRect(selBg, topLeft = Offset(x1, 0f), size = Size(x2 - x1, size.height))
        }
        points.forEachIndexed { i, p ->
            val t = (i + 0.5) / n * dur
            val h = (p.coerceIn(0f, 1f) * maxH).coerceAtLeast(1.dp.toPx())
            val x = i * w + w / 2
            val c = when {
                cuts.any { t >= it.first && t <= it.second } -> cutColor
                playhead != null && t <= playhead -> played
                else -> rest
            }
            drawLine(c, Offset(x, mid - h), Offset(x, mid + h), strokeWidth = (w * 0.8f).coerceAtLeast(1f))
        }
        sel?.let { (a, b) ->
            for (v in listOf(a, b)) {
                val x = (v / dur * size.width).toFloat()
                drawLine(played, Offset(x, 0f), Offset(x, size.height), strokeWidth = 2.dp.toPx())
            }
        }
        if (playhead != null) {
            val x = (playhead / dur * size.width).toFloat()
            drawLine(line, Offset(x, 0f), Offset(x, size.height), strokeWidth = 1.5.dp.toPx())
        }
    }
}
