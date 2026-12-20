package com.ryane.plexplayer

import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.SliderDefaults
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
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
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/** Outlives the search screen, so an AI search still starts if you navigate away while the model reads it. */
private val aiSearchScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

private val KIND_TEXT = mapOf(
    "artist_friends" to "Radio: the artist plus the artists they work with",
    "like" to "Radio: songs that sound like it",
    "mood" to "Radio: songs with that mood",
    "history" to "Radio: from your listening history",
)
private val PRESET_NAMES = mapOf("mostly_sound" to "Mostly sound", "sound_only" to "Sound only", "same_circle" to "Same circle")

/** Starts an AI search and returns a line to show (null when it simply started playing). */
fun launchAiSearch(player: PlayerHolder, text: String, onMsg: (String?) -> Unit) {
    onMsg("Reading \"$text\"…")
    aiSearchScope.launch {
        val r = runCatching { player.startAiRadio(text) }
        onMsg(r.fold({ when {
            it.offline -> it.message
            it.tracks.isEmpty() -> it.message ?: "Nothing in your library fits that request."
            else -> null
        } }, { "AI search failed: ${it.message}" }))
    }
}

/** "Play as AI search" row, shown above the normal results when the text reads like a request. */
@Composable
fun AiSearchRow(q: String, kind: String?, onClick: () -> Unit) {
    val cs = MaterialTheme.colorScheme
    val accent = LocalAccent.current
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
            .border(1.dp, accent.brush, RoundedCornerShape(14.dp)).clickable(onClick = onClick).padding(12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        PrexIcon(Ic.Wand, 36.dp)
        Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
            Text("Play as AI search: \"$q\"", fontWeight = FontWeight.SemiBold, fontSize = 15.sp, maxLines = 2, overflow = TextOverflow.Ellipsis)
            Text(KIND_TEXT[kind] ?: "Radio built from your library", fontSize = 12.sp, color = cs.onSurfaceVariant)
        }
        PrexIcon(Ic.Play, 36.dp)
    }
}

/** The recipe card for the AI radio playing now: presets, a slider per share (text only on the TV), notes and Save. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AiRecipeCard(modifier: Modifier = Modifier) {
    val player = LocalPlayer.current
    val c = player.aiCard ?: return
    val cs = MaterialTheme.colorScheme
    val accent = LocalAccent.current
    val scope = rememberCoroutineScope()
    var msg by remember { mutableStateOf<String?>(null) }
    Column(
        modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp)
            .border(1.dp, cs.outline, RoundedCornerShape(14.dp)).padding(12.dp),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            PrexIcon(Ic.Wand, 28.dp)
            Text("AI search playing: \"${c.label}\"", fontWeight = FontWeight.SemiBold, fontSize = 14.sp, maxLines = 2,
                overflow = TextOverflow.Ellipsis, modifier = Modifier.weight(1f).padding(start = 8.dp))
        }
        if (c.kind == "like" || c.kind == "artist_friends") {
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                c.presets.forEach { p -> PillChip(PRESET_NAMES[p] ?: p, c.preset == p) { player.aiChange(preset = p) } }
            }
        }
        val shares = c.shares.associate { it.bucket to it.pct.toDouble() }
        c.shares.forEach { s ->
            if (Relay.on) {
                Text("${s.label.replaceFirstChar { it.uppercase() }}: ${s.pct}%", fontSize = 13.sp)
            } else {
                var v by remember(s.bucket, s.pct) { mutableFloatStateOf(s.pct.toFloat()) }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(s.label.replaceFirstChar { it.uppercase() }, fontSize = 13.sp, maxLines = 1, overflow = TextOverflow.Ellipsis, modifier = Modifier.width(120.dp))
                    Slider(
                        value = v, onValueChange = { v = it }, valueRange = 0f..100f, modifier = Modifier.weight(1f),
                        onValueChangeFinished = { player.aiChange(shares = shares + (s.bucket to v.toDouble())) },
                        colors = SliderDefaults.colors(thumbColor = accent.from, activeTrackColor = accent.to),
                    )
                    Text("${v.toInt()}%", fontSize = 12.sp, modifier = Modifier.width(40.dp))
                }
            }
        }
        val lines = buildList {
            if (c.moods.isNotEmpty()) add("Moods: ${c.moods.joinToString()}")
            c.history?.let { h -> add("From your history: ${h.filter.replace('_', ' ')}" + (h.from?.let { " (${it.take(4)})" } ?: "")) }
            if (c.excluded.isNotEmpty()) add("Left out: ${c.excluded.joinToString()}")
            if (c.unmatched.isNotEmpty()) add("Not found in your library: ${c.unmatched.joinToString()}")
            addAll(c.notes)
        }
        lines.forEach { Text(it, fontSize = 12.sp, color = cs.onSurfaceVariant) }
        Text("Changes apply to the next songs added.", fontSize = 11.sp, color = cs.onSurfaceVariant)
        PillChip("Save as playlist", false, Modifier.fillMaxWidth(), icon = Ic.Playlist) {
            scope.launch { msg = runCatching { player.saveAiRadio() }.fold({ "Saved to Plex: ${it.title} (${it.songs} songs)" }, { "Save failed: ${it.message}" }) }
        }
        msg?.let { Text(it, fontSize = 12.sp, color = cs.primary) }
    }
}

/** A song's moods for AI search: where each came from, and your correction (kept for good). */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun MoodsDialog(t: Track, onDismiss: () -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var info by remember { mutableStateOf<TrackMoods?>(null) }
    var all by remember { mutableStateOf<MoodsInfo?>(null) }
    var chosen by remember { mutableStateOf(setOf<String>()) }
    var energy by remember { mutableStateOf<String?>(null) }
    var err by remember { mutableStateOf<String?>(null) }
    LaunchedEffect(t.id) {
        runCatching { api.trackMoods(t.id) to api.moodsInfo() }
            .onSuccess { (i, a) -> info = i; all = a; chosen = i.moods.map { it.mood }.toSet(); energy = i.energy }
            .onFailure { err = it.message }
    }
    val source = mapOf("plex" to "from Plex genres", "model" to "by your AI model", "user" to "set by you")
    Dialog(onDismissRequest = onDismiss) {
        Surface(shape = RoundedCornerShape(20.dp), color = cs.surface, contentColor = cs.onSurface) {
            Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(18.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Moods: ${t.title}", fontWeight = FontWeight.Bold, fontSize = 16.sp, maxLines = 2)
                val i = info
                val a = all
                if (err != null) Text("Could not load: $err", color = cs.error, fontSize = 13.sp)
                if (i != null && a != null) {
                    Text(
                        if (i.moods.isNotEmpty()) "Now: " + i.moods.joinToString { "${it.mood} (${source[it.source] ?: it.source})" }
                        else if (i.tagged) "Tagged, no moods matched." else "Not tagged yet. Tagging runs overnight after the Daily Mix.",
                        fontSize = 12.sp, color = cs.onSurfaceVariant,
                    )
                    Text("Pick up to 3 moods:", fontSize = 13.sp)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        a.all.forEach { m ->
                            PillChip(m, m in chosen) { chosen = if (m in chosen) chosen - m else if (chosen.size < 3) chosen + m else chosen }
                        }
                    }
                    Text("Energy:", fontSize = 13.sp)
                    Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        (listOf<String?>(null) + a.energy).forEach { e -> PillChip(e ?: "not set", energy == e) { energy = e } }
                    }
                    Spacer(Modifier.height(4.dp))
                    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        PillChip("Cancel", false, Modifier.weight(1f)) { onDismiss() }
                        PillChip("Save", true, Modifier.weight(1f)) {
                            scope.launch { runCatching { api.setTrackMoods(t.id, chosen.toList(), energy) }.onSuccess { onDismiss() }.onFailure { err = it.message } }
                        }
                    }
                }
            }
        }
    }
}

/** Runs a small suspend job on the long-lived AI search scope (used by the search box's Enter). */
fun aiSearchScopeLaunch(block: suspend () -> Unit) { aiSearchScope.launch { block() } }
