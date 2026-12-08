package com.ryane.plexplayer

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private fun sizeText(b: Long): String =
    if (b >= 1_000_000_000L) "%.1f GB".format(b / 1e9) else "%d MB".format(b / 1_000_000L)

/** "Download" under an album or playlist; once asked for it shows progress, then offers to remove it. */
@Composable
fun DownloadPill(key: String, title: String, tracks: List<Track>, modifier: Modifier = Modifier) {
    var confirm by remember { mutableStateOf(false) }
    val g = Downloads.group(key)
    val done = g?.let { Downloads.ready(it).size } ?: 0
    val label = when {
        g == null -> "Download"
        done < g.tracks.size -> "Downloading $done of ${g.tracks.size} · tap to cancel"
        else -> "Downloaded · tap to remove"
    }
    PillChip(label, false, modifier, enabled = tracks.isNotEmpty(), icon = Ic.Download) {
        if (g == null) Downloads.add(key, title, tracks) else confirm = true
    }
    if (confirm) {
        ConfirmDialog("Remove download?", "$title will be removed from this phone. It stays in your library.", "Remove", { confirm = false }) {
            confirm = false
            Downloads.remove(key)
        }
    }
}

/** Everything kept on the phone. Works with no connection. */
@Composable
fun DownloadsScreen(onBack: () -> Unit, onOpen: (String) -> Unit) {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    var confirmAll by remember { mutableStateOf(false) }
    val index = Downloads.index
    val have = Downloads.have
    val all = Downloads.wanted().filter { it.id in have }
    val used = remember(have) { Downloads.bytes() }

    Column(Modifier.fillMaxWidth()) {
        TopBar("Downloads", onBack)
        LazyColumn {
            item {
                Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("${all.size} songs on this phone · ${sizeText(used)} used · ${sizeText(Downloads.freeBytes())} free", fontSize = 13.sp, color = cs.onSurfaceVariant)
                    if (Downloads.status.isNotEmpty()) Text(Downloads.status, fontSize = 13.sp, color = LocalAccentText.current)
                    Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                        PillChip("Play all", true, Modifier.weight(1f), enabled = all.isNotEmpty(), icon = Ic.Play) { player.playQueue(all, 0, "Downloads") }
                        PillChip("Shuffle", false, Modifier.weight(1f), enabled = all.isNotEmpty(), icon = Ic.Shuffle) { player.playQueue(all.shuffled(), 0, "Downloads") }
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("Download on Wi-Fi only", modifier = Modifier.weight(1f))
                        Switch(checked = index.wifiOnly, onCheckedChange = { Downloads.setWifiOnly(it) })
                    }
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Text("Keep the Daily Mix downloaded", modifier = Modifier.weight(1f))
                        Switch(checked = index.autoMix, onCheckedChange = { Downloads.setAutoMix(it) })
                    }
                    if (Downloads.missing() > 0) PillChip("Try now", false, Modifier.fillMaxWidth()) { Downloads.kick() }
                }
            }
            if (index.groups.isEmpty()) {
                item {
                    Text("Nothing downloaded yet. Open an album or playlist and press Download, or hold a song or artist.",
                        fontSize = 13.sp, color = cs.onSurfaceVariant, modifier = Modifier.padding(16.dp))
                }
            }
            items(index.groups, key = { it.key }) { g ->
                val ready = Downloads.ready(g)
                Row(Modifier.fillMaxWidth().height(68.dp).clickable { onOpen(g.key) }.padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                    Collage(g.tracks.map { it.thumb }, 52.dp, 8.dp)
                    Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
                        Text(g.title, fontSize = 15.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(if (ready.size == g.tracks.size) "${ready.size} songs" else "${ready.size} of ${g.tracks.size} songs", fontSize = 12.sp, color = cs.onSurfaceVariant)
                    }
                    Box(Modifier.size(44.dp).clickable(enabled = ready.isNotEmpty()) { player.playQueue(ready, 0, g.title) }, contentAlignment = Alignment.Center) {
                        PrexIcon(Ic.Play, 34.dp)
                    }
                    Box(Modifier.size(44.dp).clickable { Downloads.remove(g.key) }, contentAlignment = Alignment.Center) {
                        PrexIcon(Ic.Close, 34.dp)
                    }
                }
            }
            if (index.groups.isNotEmpty()) {
                item { PillChip("Remove all downloads", false, Modifier.padding(16.dp).fillMaxWidth(), danger = true) { confirmAll = true } }
            }
        }
    }
    if (confirmAll) {
        ConfirmDialog("Remove all downloads?", "Every downloaded song is removed from this phone. Your library is not touched.", "Remove all", { confirmAll = false }) {
            confirmAll = false
            Downloads.removeAll()
        }
    }
}

/** The songs of one download. */
@Composable
fun DownloadGroupScreen(key: String, onBack: () -> Unit) {
    val player = LocalPlayer.current
    val g = Downloads.group(key)
    val ready = g?.let { Downloads.ready(it) } ?: emptyList()
    Column(Modifier.fillMaxWidth()) {
        TopBar(g?.title ?: "Downloads", onBack)
        LazyColumn {
            itemsIndexed(ready, key = { i, t -> "$i-${t.id}" }) { i, t ->
                TrackRow(t, false, true) { player.playQueue(ready, i, g?.title ?: "Downloads") }
            }
        }
    }
}
