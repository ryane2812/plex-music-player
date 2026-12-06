package com.ryane.plexplayer

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.Checkbox
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** Outlives the card, so a mix still starts playing if you scroll or navigate away while it builds. */
private val aiScope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

/** Ask the AI what to play, e.g. "mostly Logic and Eminem plus similar". Plays it; saving to Plex is optional. */
@Composable
fun AskAiCard(onReady: () -> Unit = {}, onPlay: (List<Track>, String) -> Unit) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var prompt by remember { mutableStateOf("") }
    var save by remember { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var status by remember { mutableStateOf<AiStatus?>(null) }
    var msg by remember { mutableStateOf("") }
    var last by remember { mutableStateOf<AiResult?>(null) }

    suspend fun poll() {
        while (true) {
            val s = runCatching { api.aiStatus() }.getOrNull()
            if (s == null) { msg = "Lost contact with the server."; busy = false; return }
            status = s
            if (!s.running) {
                busy = false
                if (s.error != null) { msg = s.error; return }
                val r = s.result
                if (r != null) { last = r; msg = "Ready: ${r.tracks.size} songs" + if (r.saved) ", saved to Plex." else "."; onPlay(r.tracks, r.title); onReady() }
                return
            }
            delay(1500)
        }
    }

    Column(Modifier.padding(horizontal = 16.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text("Ask the AI what to play", fontWeight = FontWeight.SemiBold, fontSize = 16.sp, modifier = Modifier.weight(1f))
            // once there is a result (or a message), a ✕ clears it away
            if (!busy && (last != null || msg.isNotEmpty()))
                androidx.compose.foundation.layout.Box(Modifier.size(36.dp).clickable { last = null; msg = ""; status = null }, contentAlignment = Alignment.Center) { PrexIcon(Ic.Close, 26.dp) }
        }
        PrexTextField(
            prompt, { prompt = it }, modifier = Modifier.fillMaxWidth(), minLines = 2,
            placeholder = "mostly Logic and Eminem, plus songs like those",
        )
        Row(verticalAlignment = Alignment.CenterVertically) {
            Checkbox(save, { save = it })
            Text("Also save as a Plex playlist", fontSize = 13.sp)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            PillChip(if (busy) "Working…" else "Play", true, Modifier.weight(1f), enabled = !busy && prompt.trim().length >= 3) {
                busy = true; msg = ""; last = null
                aiScope.launch {
                    val ok = runCatching { api.aiStart(prompt.trim(), 40, 50, save) }
                    if (ok.isFailure) { msg = "Could not start: ${ok.exceptionOrNull()?.message}"; busy = false } else poll()
                }
            }
            if (busy) PillChip("Cancel", false, Modifier.weight(1f)) { scope.launch { runCatching { api.aiCancel() } } }
        }
        val s = status
        if (busy && s != null) {
            LinearProgressIndicator(progress = { (s.step.coerceAtLeast(1)).toFloat() / s.steps }, modifier = Modifier.fillMaxWidth())
            Text("Step ${s.step} of ${s.steps}: ${s.stage} (${s.elapsed_s}s)" + if (s.elapsed_s > 90) ". The model is slow. Check Ollama, or cancel." else "",
                fontSize = 12.sp, color = cs.onSurfaceVariant)
        }
        if (msg.isNotEmpty()) Text(msg, fontSize = 13.sp, color = if (msg.startsWith("Ready")) cs.primary else cs.error)
        val l = last
        if (l != null && !l.saved) {
            PillChip("Save this as a Plex playlist", false, Modifier.fillMaxWidth()) {
                scope.launch { msg = runCatching { api.aiSave(); "Saved to Plex as ${l.title}." }.getOrElse { "Save failed: ${it.message}" }; last = l.copy(saved = true) }
            }
        }
    }
}
