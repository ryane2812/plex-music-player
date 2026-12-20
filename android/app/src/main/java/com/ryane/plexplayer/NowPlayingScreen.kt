package com.ryane.plexplayer

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.clickable
import androidx.compose.foundation.verticalScroll
import androidx.compose.foundation.background
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.alpha
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.zIndex
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

@Composable
fun NowPlayingScreen(onBack: () -> Unit, onEditTags: (Track) -> Unit, onTrim: (Track) -> Unit, onArtist: (Track) -> Unit, onAlbum: (Track) -> Unit) {
    val api = LocalApi.current
    val scope = androidx.compose.runtime.rememberCoroutineScope()
    var confirmDelete by remember { mutableStateOf(false) }
    var delMsg by remember { mutableStateOf("") }
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val t = player.current
    LaunchedEffect(Unit) { while (true) { player.tick(); delay(500) } }
    var dragging by remember { mutableStateOf<Float?>(null) }

    Column(Modifier.fillMaxWidth().verticalScroll(androidx.compose.foundation.rememberScrollState()).padding(horizontal = 24.dp), horizontalAlignment = Alignment.CenterHorizontally) {
        val openMenu = LocalMenu.current
        TopBar("Now Playing", onBack) {
            androidx.compose.foundation.layout.Box(
                Modifier.size(44.dp).clickable(enabled = t != null) { t?.let { openMenu(MenuTarget.TrackT(it)) } },
                contentAlignment = Alignment.Center,
            ) { PrexIcon(Ic.More, 34.dp) }
        }
        if (t == null) {
            Text("Nothing playing", color = cs.onSurfaceVariant, modifier = Modifier.padding(32.dp))
            return@Column
        }
        Text(player.source.uppercase(), fontSize = 11.sp, color = cs.onSurfaceVariant, modifier = Modifier.padding(bottom = 12.dp))
        Art(t.thumb ?: player.queue.firstOrNull()?.thumb, 300.dp, 20.dp)
        Spacer(Modifier.height(20.dp))
        val rank = player.ranks[t.id]
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(t.title, fontSize = 22.sp, fontWeight = FontWeight.Bold, textAlign = TextAlign.Center, maxLines = 2, modifier = Modifier.weight(1f, fill = false))
            if (rank != null && (rank.plays > 0 || rank.manual != null)) {
                RankIcon(rank, 26.dp, Modifier.padding(start = 8.dp))
            }
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.Center, verticalAlignment = Alignment.CenterVertically) {
            if (t.artist != null) Text(t.artist, color = cs.primary, fontSize = 14.sp, maxLines = 1, modifier = Modifier.weight(1f, fill = false)
                .clickable(enabled = t.artist_id != null) { onArtist(t) }.padding(vertical = 8.dp, horizontal = 4.dp))
            if (t.artist != null && t.album != null) Text("·", color = cs.onSurfaceVariant, fontSize = 14.sp)
            if (t.album != null) Text(t.album, color = cs.primary, fontSize = 14.sp, maxLines = 1, modifier = Modifier.weight(1f, fill = false)
                .clickable(enabled = t.album_id != null) { onAlbum(t) }.padding(vertical = 8.dp, horizontal = 4.dp))
        }
        Spacer(Modifier.height(12.dp))
        val dur = player.durationMs.coerceAtLeast(1L).toFloat()
        var wave by remember(t.id) { mutableStateOf<List<Float>>(emptyList()) }
        LaunchedEffect(t.id) { wave = runCatching { api.waveform(t.id) }.getOrDefault(emptyList()) }
        val shown = dragging ?: (player.positionMs / dur).coerceIn(0f, 1f)
        if (wave.size > 8) {
            WaveformSeek(wave, shown, { dragging = it }, { dragging?.let { player.seekTo((it * dur).toLong()) }; dragging = null })
        } else {
            Slider(
                value = shown,
                onValueChange = { dragging = it },
                onValueChangeFinished = { dragging?.let { player.seekTo((it * dur).toLong()) }; dragging = null },
            )
        }
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text(fmt(player.positionMs / 1000.0), fontSize = 12.sp, color = cs.onSurfaceVariant)
            Text(fmt(player.durationMs / 1000.0), fontSize = 12.sp, color = cs.onSurfaceVariant)
        }
        Spacer(Modifier.height(8.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(24.dp), verticalAlignment = Alignment.CenterVertically) {
            PrexIcon(Ic.Prev, 56.dp, Modifier.clip(RoundedCornerShape(28.dp)).clickable { player.previous() })
            PrexIcon(if (player.isPlaying) Ic.Pause else Ic.Play, 76.dp, Modifier.clip(RoundedCornerShape(38.dp)).clickable { player.toggle() })
            PrexIcon(Ic.Next, 56.dp, Modifier.clip(RoundedCornerShape(28.dp)).clickable { player.next() })
        }
        Spacer(Modifier.height(20.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            val isLike = rank?.manual == "like"
            val isNever = rank?.manual == "never"
            PillChip("Really like", isLike, icon = Ic.Heart) { player.setFeedback(t, !isLike, false) }
            PillChip("Never again", isNever, icon = Ic.Block) { player.setFeedback(t, false, !isNever); if (!isNever) player.next() }
        }
        Spacer(Modifier.height(10.dp))
        Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            PillChip("Edit tags", false, icon = Ic.Edit) { onEditTags(t) }
            PillChip("Trim", false, icon = Ic.Trim) { onTrim(t) }
            PillChip("Delete", false, icon = Ic.Trash, danger = true) { confirmDelete = true }
        }
        if (delMsg.isNotEmpty()) Text(delMsg, fontSize = 12.sp, color = cs.onSurfaceVariant, modifier = Modifier.padding(top = 6.dp))
        Spacer(Modifier.height(20.dp))
        if (player.aiCard != null) { AiRecipeCard(); Spacer(Modifier.height(12.dp)) }
        Text("Up next", fontSize = 16.sp, fontWeight = FontWeight.SemiBold, modifier = Modifier.fillMaxWidth())
        val upcoming = player.queue.withIndex().drop(player.index + 1).take(80)
        if (upcoming.isEmpty()) Text("Nothing queued", fontSize = 13.sp, color = cs.onSurfaceVariant, modifier = Modifier.fillMaxWidth().padding(vertical = 8.dp))
        val rowPx = with(androidx.compose.ui.platform.LocalDensity.current) { 56.dp.toPx() }
        var dragFrom by remember { mutableStateOf(-1) }
        var dragY by remember { mutableStateOf(0f) }
        val first = player.index + 1
        LaunchedEffect(player.queue.size, player.index) { player.loadRanks(player.queue.drop(player.index + 1).take(80).map { it.id }) }
        val last = player.queue.size - 1
        val dragTo = if (dragFrom < 0) -1 else (dragFrom + Math.round(dragY / rowPx)).coerceIn(first, last)
        upcoming.forEach { (i, q) ->
            // while dragging: the dragged row follows the finger, the rows it passes slide one step out of the way
            val shift = when {
                dragFrom < 0 -> 0f
                i == dragFrom -> dragY
                dragFrom < dragTo && i in (dragFrom + 1)..dragTo -> -rowPx
                dragFrom > dragTo && i in dragTo until dragFrom -> rowPx
                else -> 0f
            }
            Row(Modifier.fillMaxWidth().height(56.dp)
                .graphicsLayer { translationY = shift }
                .zIndex(if (i == dragFrom) 1f else 0f)
                .background(if (i == dragFrom) cs.surfaceVariant else androidx.compose.ui.graphics.Color.Transparent),
                verticalAlignment = Alignment.CenterVertically) {
                Row(Modifier.weight(1f).clickable { player.jumpTo(i) }, verticalAlignment = Alignment.CenterVertically) {
                    Art(q.thumb, 40.dp, 8.dp)
                    Column(Modifier.padding(start = 10.dp)) {
                        Text(q.title, fontSize = 14.sp, fontWeight = FontWeight.Medium, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
                        Text(q.artist ?: "", fontSize = 12.sp, color = cs.onSurfaceVariant, maxLines = 1)
                    }
                }
                player.ranks[q.id]?.let { r -> if (r.plays > 0 || r.manual != null) RankIcon(r, 22.dp, Modifier.padding(horizontal = 6.dp)) }
                Box(Modifier.size(width = 40.dp, height = 56.dp).pointerInput(i) {
                    detectDragGestures(
                        onDragStart = { dragFrom = i; dragY = 0f },
                        onDragEnd = {
                            val to = (i + Math.round(dragY / rowPx)).coerceIn(first, last)
                            if (dragFrom >= 0 && to != i) player.moveItem(i, to)
                            dragFrom = -1; dragY = 0f
                        },
                        onDragCancel = { dragFrom = -1; dragY = 0f },
                    ) { change, drag -> change.consume(); dragY += drag.y }
                }, contentAlignment = Alignment.Center) { Text("≡", fontSize = 22.sp, color = cs.onSurfaceVariant) }
                Box(Modifier.size(36.dp).clickable { player.removeAt(i) }, contentAlignment = Alignment.Center) { PrexIcon(Ic.Close, 26.dp) }
            }
        }
        Spacer(Modifier.height(24.dp))
        if (confirmDelete) {
            ConfirmDialog("Delete this file?", "${t.title} will be moved to the cleanup trash. You can restore it from Library cleanup, Trash.", "Delete", { confirmDelete = false }) {
                confirmDelete = false
                scope.launch {
                    runCatching { api.deleteFiles(listOf(t.id)) }
                        .onSuccess { if (it.moved > 0) { delMsg = "Moved to trash"; Downloads.forget(t.id); player.next() } else delMsg = "Could not delete: ${it.errors.firstOrNull()}" }
                        .onFailure { delMsg = "Delete failed: ${it.message}" }
                }
            }
        }
    }
}

@Composable
private fun Glyph(text: String, size: Int, onClick: () -> Unit) {
    Box(Modifier.size(size.dp).clip(RoundedCornerShape(size.dp)).clickable(onClick = onClick), contentAlignment = Alignment.Center) {
        Text(text, fontSize = 26.sp)
    }
}
