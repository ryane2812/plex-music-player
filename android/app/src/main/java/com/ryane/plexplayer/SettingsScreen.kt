package com.ryane.plexplayer

import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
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
import androidx.compose.ui.draw.clip
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.sp
import kotlinx.coroutines.launch

private val tiers = listOf(
    "loved" to "Loved", "liked" to "Liked", "neutral" to "Neutral", "skipped" to "Skipped", "avoid" to "Avoid",
)

@Composable
fun SettingsScreen(
    prefs: Prefs,
    light: Boolean,
    accentIndex: Int,
    backgroundIndex: Int,
    onLight: (Boolean) -> Unit,
    onAccent: (Int) -> Unit,
    onBackground: (Int) -> Unit,
    onConnect: (String, String) -> Unit,
    onBack: (() -> Unit)?,
    onCleanup: () -> Unit,
    onChecks: () -> Unit,
    onRename: () -> Unit,
    onFlags: () -> Unit,
) {
    val api = LocalApi.current
    val cs = MaterialTheme.colorScheme
    val scope = rememberCoroutineScope()
    var url by remember { mutableStateOf(prefs.baseUrl) }
    var key by remember { mutableStateOf(prefs.apiKey) }
    var status by remember { mutableStateOf("") }
    val emojis = remember { mutableStateMapOf<String, String>() }
    var emojiMsg by remember { mutableStateOf("") }

    fun loadEmojis() {
        scope.launch { runCatching { api.emojis() }.onSuccess { emojis.clear(); emojis.putAll(it) } }
    }
    LaunchedEffect(api) { loadEmojis() }

    Column(Modifier.fillMaxWidth().verticalScroll(rememberScrollState())) {
        TopBar("Settings", onBack)
        Text("Prex ${Updater.installedVersion(LocalContext.current)} (build ${Updater.installedBuild(LocalContext.current)})", fontSize = 13.sp, color = MaterialTheme.colorScheme.onSurfaceVariant, modifier = Modifier.padding(horizontal = 16.dp, vertical = 4.dp))

        SectionTitle("Appearance")
        Row(Modifier.padding(horizontal = 16.dp).fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Text("Light background", modifier = Modifier.weight(1f))
            Switch(checked = light, onCheckedChange = onLight)
        }
        Spacer(Modifier.height(12.dp))
        Text("Colour", fontSize = 13.sp, color = cs.onSurfaceVariant, modifier = Modifier.padding(start = 16.dp, bottom = 8.dp))
        Swatches(AccentOptions.map { it.name to it.brush }, accentIndex, onAccent)
        Spacer(Modifier.height(14.dp))
        Text(if (light) "Background (used when Light background is off)" else "Background", fontSize = 13.sp, color = cs.onSurfaceVariant,
            modifier = Modifier.padding(start = 16.dp, bottom = 8.dp))
        Swatches(BackgroundOptions.map { it.name to it.brush }, backgroundIndex, onBackground)

        SectionTitle("Backend")
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            PrexTextField(url, { url = it }, label = "Address, e.g. http://192.168.1.90:8020", singleLine = true, modifier = Modifier.fillMaxWidth())
            PrexTextField(key, { key = it }, label = "API key", singleLine = true, modifier = Modifier.fillMaxWidth())
            PillChip("Save and test", true, Modifier.fillMaxWidth()) {
                val u = url.trim(); val k = key.trim()
                prefs.baseUrl = u; prefs.apiKey = k
                onConnect(u, k)
                status = "Testing…"
                scope.launch {
                    val test = Api(u, k)
                    status = runCatching { test.status() }
                        .map { "Connected: ${it.library} · ${it.artists} artists, ${it.albums} albums, ${it.tracks} songs" }
                        .getOrElse { "Could not connect (${it.message}). Check the address and key." }
                }
            }
            if (status.isNotEmpty()) Text(status, fontSize = 13.sp, color = cs.onSurfaceVariant)
        }

        SectionTitle("Daily Mix")
        var mixLen by remember { mutableStateOf("") }
        var mixModel by remember { mutableStateOf("") }
        var mixInfo by remember { mutableStateOf("") }
        LaunchedEffect(api) {
            runCatching { api.mixSettings() }.onSuccess {
                mixLen = it.length.toString(); mixModel = it.model
                mixInfo = (if (it.endpoint_reachable) "Model endpoint reachable" else "Model endpoint not reachable") + " (" + it.endpoint + ")"
            }
        }
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            PrexTextField(mixLen, { mixLen = it.filter(Char::isDigit) }, label = "Mix length (tracks)", singleLine = true, modifier = Modifier.fillMaxWidth())
            PrexTextField(mixModel, { mixModel = it }, label = "Model name", singleLine = true, modifier = Modifier.fillMaxWidth())
            if (mixInfo.isNotEmpty()) Text(mixInfo, fontSize = 12.sp, color = cs.onSurfaceVariant)
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillChip("Save", true, Modifier.weight(1f)) {
                    scope.launch { runCatching { api.putMixSettings(MixPut(length = mixLen.toIntOrNull(), model = mixModel)) } }
                }
                PillChip("Generate now", false, Modifier.weight(1f)) { scope.launch { runCatching { api.mixGenerate() } } }
            }
        }

        SectionTitle("Artist page")
        var singleMax by remember { mutableStateOf("") }
        var epMax by remember { mutableStateOf("") }
        var epTitle by remember { mutableStateOf(true) }
        var relMsg by remember { mutableStateOf("") }
        fun show(r: ReleaseRules) { singleMax = r.single_max.toString(); epMax = r.ep_max.toString(); epTitle = r.ep_title }
        LaunchedEffect(api) { runCatching { api.releaseRules() }.onSuccess { show(it) } }
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Counts the songs you have. Anything bigger than an EP is an album.", fontSize = 12.sp, color = cs.onSurfaceVariant)
            PrexTextField(singleMax, { singleMax = it.filter(Char::isDigit) }, label = "A single has at most (songs)", singleLine = true, modifier = Modifier.fillMaxWidth())
            PrexTextField(epMax, { epMax = it.filter(Char::isDigit) }, label = "An EP has at most (songs)", singleLine = true, modifier = Modifier.fillMaxWidth())
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("A title with \"EP\" is always an EP", modifier = Modifier.weight(1f))
                Switch(checked = epTitle, onCheckedChange = { epTitle = it })
            }
            PillChip("Save", true, Modifier.fillMaxWidth()) {
                val s = singleMax.toIntOrNull()
                val e = epMax.toIntOrNull()
                if (s == null || e == null) relMsg = "Fill in both numbers"
                else scope.launch {
                    relMsg = runCatching { api.saveReleaseRules(ReleaseRules(s, e, epTitle)) }
                        .map { show(it); "Saved" }.getOrElse { "Failed: ${it.message}" }
                }
            }
            if (relMsg.isNotEmpty()) Text(relMsg, fontSize = 13.sp, color = cs.onSurfaceVariant)
        }

        SectionTitle("Playback")
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            var keepOver by remember { mutableStateOf(prefs.keepPlayingOverOthers) }
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Keep playing when a game or app takes the audio", modifier = Modifier.weight(1f))
                Switch(checked = keepOver, onCheckedChange = { keepOver = it; prefs.keepPlayingOverOthers = it })
            }
            Text("Prex starts again by itself 2 seconds after another app takes the audio. Not during phone calls. Turn off if another music app should win.",
                fontSize = 12.sp, color = cs.onSurfaceVariant)
            val ctx = androidx.compose.ui.platform.LocalContext.current
            Text("If music stutters with the screen off, set this app to Unrestricted (or \"Not optimized\") in battery settings so Android doesn't throttle it.",
                fontSize = 12.sp, color = cs.onSurfaceVariant)
            PillChip("Open battery settings", false, Modifier.fillMaxWidth()) {
                runCatching {
                    ctx.startActivity(android.content.Intent(android.provider.Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS).addFlags(android.content.Intent.FLAG_ACTIVITY_NEW_TASK))
                }
            }
        }

        SectionTitle("Library cleanup")
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Find artists with messy tags and fix them in the files.", fontSize = 12.sp, color = cs.onSurfaceVariant)
            PillChip("Open library cleanup", false, Modifier.fillMaxWidth()) { onCleanup() }
            Text("Find duplicates, songs that won't play and songs with missing tags.", fontSize = 12.sp, color = cs.onSurfaceVariant)
            PillChip("Cleanup checks", false, Modifier.fillMaxWidth()) { onChecks() }
            Text("Rename files and folders to Artist/Album/01 - Title from the tags. Do this last.", fontSize = 12.sp, color = cs.onSurfaceVariant)
            PillChip("Rename files", false, Modifier.fillMaxWidth()) { onRename() }
            Text("Songs you flagged: needs explicit version, remove, broken file.", fontSize = 12.sp, color = cs.onSurfaceVariant)
            PillChip("Flagged songs", false, Modifier.fillMaxWidth()) { onFlags() }
            var refreshMsg by remember { mutableStateOf("") }
            PillChip("Refresh library lists", false, Modifier.fillMaxWidth()) {
                scope.launch {
                    refreshMsg = runCatching { api.refreshLibrary() }.map { "Cleared. Open Library to load the latest from Plex." }.getOrElse { "Failed: ${it.message}" }
                }
            }
            if (refreshMsg.isNotEmpty()) Text(refreshMsg, fontSize = 12.sp, color = cs.onSurfaceVariant)
        }

        SectionTitle("Playback log")
        val ctx = androidx.compose.ui.platform.LocalContext.current
        var logText by remember { mutableStateOf(PlayLog.text(ctx)) }
        val clip = androidx.compose.ui.platform.LocalClipboardManager.current
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("If playback pauses by itself, open this right after and it shows what the player was told and why. Copy it and send it over.",
                fontSize = 12.sp, color = cs.onSurfaceVariant)
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillChip("Refresh", false, Modifier.weight(1f)) { logText = PlayLog.text(ctx) }
                PillChip("Copy", false, Modifier.weight(1f)) { clip.setText(androidx.compose.ui.text.AnnotatedString(logText)) }
                PillChip("Clear", false, Modifier.weight(1f)) { PlayLog.clear(ctx); logText = "" }
            }
            Text(logText.split('\n').takeLast(40).joinToString("\n").ifEmpty { "Nothing logged yet." }, fontSize = 10.sp, color = cs.onSurfaceVariant)
        }
        SectionTitle("Ranking emojis for Android Auto")
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("The car can only show text, so it uses these. The app shows the Prex icons.", fontSize = 12.sp, color = cs.onSurfaceVariant)
            tiers.forEach { (k, label) ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text(label, fontWeight = FontWeight.Medium, modifier = Modifier.width(90.dp))
                    OutlinedTextField(
                        emojis[k] ?: "", { emojis[k] = it.take(4) }, singleLine = true, modifier = Modifier.width(110.dp),
                    )
                }
            }
            Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                PillChip("Save", true, Modifier.weight(1f)) {
                    scope.launch {
                        emojiMsg = runCatching { api.saveEmojis(emojis.toMap()) }.map { "Saved" }.getOrElse { "Failed: ${it.message}" }
                    }
                }
                PillChip("Reset", false, Modifier.weight(1f)) {
                    scope.launch {
                        runCatching { api.resetEmojis() }
                        loadEmojis(); emojiMsg = "Reset to defaults"
                    }
                }
            }
            if (emojiMsg.isNotEmpty()) Text(emojiMsg, fontSize = 13.sp, color = cs.onSurfaceVariant)
        }
        Spacer(Modifier.height(32.dp))
    }
}

/** Round colour or background choices, five to a row so they fit a phone. */
@Composable
private fun Swatches(options: List<Pair<String, androidx.compose.ui.graphics.Brush>>, selected: Int, onPick: (Int) -> Unit) {
    val cs = MaterialTheme.colorScheme
    Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        options.withIndex().chunked(5).forEach { row ->
            Row(horizontalArrangement = Arrangement.spacedBy(14.dp)) {
                row.forEach { (i, option) ->
                    Box(
                        Modifier.size(40.dp).clip(CircleShape).background(option.second)
                            .border(if (i == selected) 3.dp else 1.dp, if (i == selected) cs.onSurface else cs.outline, CircleShape)
                            .semantics { contentDescription = option.first }
                            .clickable { onPick(i) },
                    )
                }
            }
        }
    }
}
