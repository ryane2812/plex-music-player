package com.ryane.plexplayer

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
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
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlin.math.roundToInt
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private fun fmtS(s: Double): String {
    val t = s.coerceAtLeast(0.0)
    val m = (t / 60).toInt()
    return "%d:%05.2f".format(m, t - m * 60)
}

data class CutSpan(val s: Double, val e: Double)

/** The parts of the song that remain after removing the cut ranges. */
fun keepRanges(dur: Double, cuts: List<CutSpan>): List<Pair<Double, Double>> {
    val spans = cuts.map { maxOf(0.0, it.s) to minOf(dur, it.e) }.filter { it.second > it.first }.sortedBy { it.first }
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

/** Only the stretches around each cut in the edited result: [around] seconds either side of every join. */
fun joinRanges(keep: List<Pair<Double, Double>>, around: Double = 2.5): List<Pair<Double, Double>> {
    if (keep.isEmpty()) return emptyList()
    val out = mutableListOf<Pair<Double, Double>>()
    for (i in 0 until keep.size - 1) {
        out.add(maxOf(keep[i].first, keep[i].second - around) to keep[i].second)
        out.add(keep[i + 1].first to minOf(keep[i + 1].second, keep[i + 1].first + around))
    }
    if (out.isEmpty()) out.add(keep[0].first to minOf(keep[0].second, keep[0].first + around * 2)) // a single cut at the very start or end
    val merged = mutableListOf<Pair<Double, Double>>()
    for (r in out) {
        if (merged.isNotEmpty() && r.first <= merged.last().second + 0.05) merged[merged.size - 1] = merged.last().first to maxOf(merged.last().second, r.second)
        else merged.add(r)
    }
    return merged
}

/** Trim a song: add cuts, drag their handles, zoom in to place them exactly, preview, then save to the file. */
@Composable
fun AudioEditScreen(track: Track, onBack: () -> Unit) {
    val api = LocalApi.current
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var analysis by remember { mutableStateOf<Analysis?>(null) }
    var loadErr by remember { mutableStateOf<String?>(null) }
    var peaks by remember { mutableStateOf<Peaks?>(null) }
    var viewStart by remember { mutableStateOf(0.0) }
    var viewSpan by remember { mutableStateOf(1.0) }
    var widthPx by remember { mutableStateOf(1f) }
    var autoSnap by remember { mutableStateOf(true) }
    val cuts = remember { mutableStateListOf<CutSpan>() }
    var backedUp by rememberBackup()
    var busy by remember { mutableStateOf(false) }
    var result by remember { mutableStateOf("") }
    var editId by remember { mutableStateOf<Int?>(null) }
    val dur = analysis?.duration_s ?: 1.0

    fun setView(start: Double, span: Double) {
        val sp = span.coerceIn(minOf(0.5, dur), dur)
        viewSpan = sp
        viewStart = start.coerceIn(0.0, dur - sp)
    }
    fun zoomAround(center: Double, span: Double) = setView(center - span / 2, span)

    LaunchedEffect(track.id) {
        if (player.current?.id != track.id || player.previewing) player.playQueue(listOf(track), 0, "Trim")
        runCatching { api.audioAnalyze(track.id) }
            .onSuccess { analysis = it; viewStart = 0.0; viewSpan = it.duration_s }
            .onFailure { loadErr = it.message }
    }
    LaunchedEffect(Unit) { while (true) { player.tick(); delay(250) } }
    // real waveform detail for whatever part is on screen
    LaunchedEffect(analysis, viewStart, viewSpan) {
        if (analysis == null) return@LaunchedEffect
        delay(200)
        runCatching { api.audioPeaks(track.id, viewStart, viewStart + viewSpan, 700) }.onSuccess { peaks = it }
    }

    Column(Modifier.fillMaxWidth()) {
        TopBar("Trim: ${track.title}", onBack)
        val an = analysis
        if (an == null) {
            Text(loadErr?.let { "Could not analyse the file: $it" } ?: "Analysing the song… this takes a few seconds.",
                color = cs.onSurfaceVariant, modifier = Modifier.padding(16.dp))
            return@Column
        }
        val playhead: Double = if (player.previewing) -1.0 else player.positionMs / 1000.0
        val keep = keepRanges(dur, cuts.toList())
        val newDur = keep.sumOf { it.second - it.first }
        val snapWindow = (viewSpan * 0.03).coerceIn(0.05, 1.5)

        fun snapCut(i: Int, which: Int) {
            scope.launch {
                val c = cuts.getOrNull(i) ?: return@launch
                val t = if (which == 0) c.s else c.e
                // let go close to either end of the song: take the end itself, not a quiet spot short of it
                val r = when {
                    t <= snapWindow -> 0.0
                    t >= dur - snapWindow -> dur
                    else -> runCatching { api.audioSnap(track.id, t, snapWindow) }.getOrNull() ?: return@launch
                }
                val cur = cuts.getOrNull(i) ?: return@launch
                cuts[i] = if (which == 0) cur.copy(s = minOf(r, cur.e - 0.05)) else cur.copy(e = maxOf(r, cur.s + 0.05))
            }
        }
        fun addCut(s: Double, e: Double) {
            val a = s.coerceIn(0.0, dur)
            val b = e.coerceIn(0.0, dur)
            if (b - a >= 0.1) {
                cuts.add(CutSpan(minOf(a, b), maxOf(a, b)))
                val i = cuts.size - 1
                if (autoSnap) { snapCut(i, 0); snapCut(i, 1) }
            }
        }

        Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Text("Pinch or use the buttons to zoom, drag the waveform to move along it. Drag a red handle to place a cut. Tap to jump there.", fontSize = 12.sp, color = cs.onSurfaceVariant)

            Box(Modifier.fillMaxWidth().height(170.dp).onSizeChanged { widthPx = it.width.toFloat().coerceAtLeast(1f) }) {
                WaveCanvas(
                    peaks, viewStart, viewSpan, cuts.toList(), playhead,
                    onTap = { t ->
                        if (player.previewing) player.playQueue(listOf(track), 0, "Trim")
                        player.seekTo((t * 1000).toLong().coerceAtLeast(0))
                    },
                    onTransform = { centroidFrac, panFrac, zoom ->
                        val newSpan = (viewSpan / zoom).coerceIn(minOf(0.5, dur), dur)
                        val anchor = viewStart + centroidFrac * viewSpan
                        setView(anchor - centroidFrac * newSpan - panFrac * newSpan, newSpan)
                    },
                )
                cuts.toList().forEachIndexed { i, c ->
                    for (which in 0..1) {
                        val t = if (which == 0) c.s else c.e
                        if (t >= viewStart - viewSpan * 0.05 && t <= viewStart + viewSpan * 1.05) {
                            val x = ((t - viewStart) / viewSpan * widthPx).toFloat()
                            CutHandle(
                                x,
                                onDrag = { dx ->
                                    val dt = dx / widthPx * viewSpan
                                    val cur = cuts.getOrNull(i) ?: return@CutHandle
                                    cuts[i] = if (which == 0) cur.copy(s = (cur.s + dt).coerceIn(0.0, cur.e - 0.05))
                                    else cur.copy(e = (cur.e + dt).coerceIn(cur.s + 0.05, dur))
                                },
                                onEnd = { if (autoSnap) snapCut(i, which) },
                            )
                        }
                    }
                }
            }
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                Text(fmtS(viewStart), fontSize = 12.sp, color = cs.onSurfaceVariant)
                Text("Showing ${"%.1f".format(viewSpan)}s of ${fmtS(dur)}", fontSize = 12.sp, color = cs.onSurfaceVariant)
                Text(fmtS(viewStart + viewSpan), fontSize = 12.sp, color = cs.onSurfaceVariant)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                PillChip("− Zoom", false, Modifier.weight(1f)) { zoomAround(viewStart + viewSpan / 2, viewSpan * 2) }
                PillChip("+ Zoom", false, Modifier.weight(1f)) {
                    val centre = if (playhead in viewStart..(viewStart + viewSpan)) playhead else viewStart + viewSpan / 2
                    zoomAround(centre, viewSpan / 2)
                }
                PillChip("Whole song", false, Modifier.weight(1f)) { setView(0.0, dur) }
                PillChip("To playhead", false, Modifier.weight(1f), enabled = playhead >= 0) { zoomAround(playhead, minOf(viewSpan, 6.0)) }
            }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(autoSnap, { autoSnap = it })
                Text("Auto-snap cut edges to the quietest spot nearby", fontSize = 13.sp)
            }

            Text("Add a cut", fontWeight = FontWeight.SemiBold)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                PillChip("Start → playhead", false, Modifier.weight(1f), enabled = playhead > 0.2) { addCut(0.0, playhead) }
                PillChip("Playhead → end", false, Modifier.weight(1f), enabled = playhead >= 0) { addCut(playhead, dur) }
            }
            PillChip("Add a cut at the playhead (then drag its handles)", true, Modifier.fillMaxWidth(), enabled = playhead >= 0) {
                val len = maxOf(1.0, viewSpan / 4)
                addCut(playhead, minOf(dur, playhead + len))
                if (playhead + len > dur) addCut(0.0, 0.0)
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
                            PillChip("Add as cut", false, Modifier.weight(1f)) { addCut(s.start, s.end); zoomAround((s.start + s.end) / 2, maxOf(8.0, (s.end - s.start) * 1.6)) }
                        }
                    }
                }
            }

            if (cuts.isNotEmpty()) {
                Text("Will be removed", fontWeight = FontWeight.SemiBold, modifier = Modifier.padding(top = 6.dp))
                cuts.toList().forEachIndexed { i, c ->
                    Column(Modifier.fillMaxWidth().background(cs.surface, RoundedCornerShape(12.dp)).padding(12.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Text("${fmtS(c.s)} – ${fmtS(c.e)}  (${"%.1f".format(c.e - c.s)}s)", modifier = Modifier.weight(1f), fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
                            Box(Modifier.size(40.dp).clickable { cuts.removeAt(i) }, contentAlignment = Alignment.Center) { PrexIcon(Ic.Close, 28.dp) }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            PillChip("Start", false, Modifier.weight(1f), icon = Ic.Search) { zoomAround(c.s, 3.0) }
                            PillChip("End", false, Modifier.weight(1f), icon = Ic.Search) { zoomAround(c.e, 3.0) }
                            PillChip("Whole cut", false, Modifier.weight(1f)) { zoomAround((c.s + c.e) / 2, maxOf(2.0, (c.e - c.s) * 1.4)) }
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                            PillChip("Snap both", false, Modifier.weight(1f)) { snapCut(i, 0); snapCut(i, 1) }
                            PillChip("Hear removed part", false, Modifier.weight(1f)) { player.previewRanges(track, listOf(c.s to c.e), dur) }
                        }
                        PillChip("Hear the join (2s before + 2s after)", false, Modifier.fillMaxWidth()) {
                            val r = listOfNotNull(
                                if (c.s > 0.05) maxOf(0.0, c.s - 2.0) to c.s else null,
                                if (c.e < dur - 0.05) c.e to minOf(dur, c.e + 2.0) else null,
                            )
                            player.previewRanges(track, r, dur)
                        }
                    }
                }
                Text("Result: ${fmtS(newDur)} (was ${fmtS(dur)})", fontWeight = FontWeight.SemiBold)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    PillChip("Preview around cuts", true, Modifier.weight(1f), enabled = keep.isNotEmpty()) { player.previewRanges(track, joinRanges(keep), dur) }
                    PillChip("Play full result", false, Modifier.weight(1f), enabled = keep.isNotEmpty()) { player.previewRanges(track, keep, dur) }
                }
                PillChip("Back to song", false, Modifier.fillMaxWidth()) { player.playQueue(listOf(track), 0, "Trim") }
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
                                Downloads.invalidate(track.id)
                                cuts.clear()
                                setView(0.0, it.new_duration)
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
                        result = runCatching { api.audioUndo(id) }.map { Downloads.invalidate(track.id); "Original restored. Plex is rescanning." }.getOrElse { "Undo failed: ${it.message}" }
                        editId = null
                    }
                }
            }
            Spacer(Modifier.height(32.dp))
        }
    }
}

/** A draggable edge of a cut: a line with a grip at the top. x is in pixels from the left of the waveform. */
@Composable
private fun CutHandle(x: Float, onDrag: (Float) -> Unit, onEnd: () -> Unit) {
    val color = MaterialTheme.colorScheme.error
    val drag by rememberUpdatedState(onDrag)
    val end by rememberUpdatedState(onEnd)
    Box(
        Modifier
            .offset { IntOffset((x - 22.dp.toPx()).roundToInt(), 0) }
            .width(44.dp).height(170.dp)
            .pointerInput(Unit) {
                detectDragGestures(
                    onDragEnd = { end() },
                    onDragCancel = { end() },
                ) { change, amount -> change.consume(); drag(amount.x) }
            },
    ) {
        Box(Modifier.align(Alignment.Center).width(3.dp).fillMaxHeight().background(color))
        Box(Modifier.align(Alignment.TopCenter).size(20.dp).background(color, CircleShape))
        Box(Modifier.align(Alignment.BottomCenter).size(20.dp).background(color, CircleShape))
    }
}

@Composable
private fun WaveCanvas(
    peaks: Peaks?, viewStart: Double, viewSpan: Double, cuts: List<CutSpan>, playhead: Double,
    onTap: (Double) -> Unit, onTransform: (centroidFrac: Double, panFrac: Double, zoom: Double) -> Unit,
) {
    val cs = MaterialTheme.colorScheme
    val played = cs.primary
    val rest = cs.onSurfaceVariant.copy(alpha = 0.45f)
    val cutColor = cs.error
    val line = cs.onSurface
    val tap by rememberUpdatedState(onTap)
    val xf by rememberUpdatedState(onTransform)
    val vs by rememberUpdatedState(viewStart)
    val sp by rememberUpdatedState(viewSpan)
    Canvas(
        Modifier.fillMaxWidth().height(170.dp)
            .pointerInput(Unit) { detectTapGestures { o -> tap(vs + o.x / size.width * sp) } }
            .pointerInput(Unit) {
                detectTransformGestures { centroid, pan, zoom, _ ->
                    xf((centroid.x / size.width).toDouble(), (pan.x / size.width).toDouble(), zoom.toDouble())
                }
            },
    ) {
        val mid = size.height / 2
        val maxH = size.height / 2 - 2.dp.toPx()
        fun xOf(t: Double) = ((t - viewStart) / viewSpan * size.width).toFloat()
        for (c in cuts) {
            val x1 = xOf(c.s)
            val x2 = xOf(c.e)
            drawRect(cutColor.copy(alpha = 0.15f), topLeft = Offset(x1, 0f), size = Size(x2 - x1, size.height))
        }
        val pk = peaks
        if (pk != null && pk.points.isNotEmpty()) {
            val n = pk.points.size
            val win = (pk.end - pk.start).coerceAtLeast(0.001)
            val barW = (win / n / viewSpan * size.width).toFloat()
            pk.points.forEachIndexed { i, p ->
                val t = pk.start + (i + 0.5) / n * win
                val x = xOf(t)
                if (x >= -2f && x <= size.width + 2f) {
                    val h = (p.coerceIn(0f, 1f) * maxH).coerceAtLeast(1.dp.toPx())
                    val col = when {
                        cuts.any { t >= it.s && t <= it.e } -> cutColor
                        playhead >= 0 && t <= playhead -> played
                        else -> rest
                    }
                    drawLine(col, Offset(x, mid - h), Offset(x, mid + h), strokeWidth = (barW * 0.8f).coerceIn(1f, 12f))
                }
            }
        }
        if (playhead >= 0) {
            val x = xOf(playhead)
            if (x in 0f..size.width) drawLine(line, Offset(x, 0f), Offset(x, size.height), strokeWidth = 1.5.dp.toPx())
        }
    }
}
