package com.ryane.plexplayer

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent { App() }
    }
}

sealed interface Screen {
    data object Artists : Screen
    data class Albums(val artist: Artist) : Screen
    data class Tracks(val album: Album) : Screen
    data object Settings : Screen
}

private val Accent = Color(0xFF3DD6C6)

@Composable
fun App() {
    val ctx = LocalContext.current
    val prefs = remember { Prefs(ctx) }
    var light by remember { mutableStateOf(prefs.light) }
    var url by remember { mutableStateOf(prefs.baseUrl) }
    var key by remember { mutableStateOf(prefs.apiKey) }
    var screen by remember { mutableStateOf<Screen>(if (url.isBlank()) Screen.Settings else Screen.Artists) }

    val scheme = if (light) {
        lightColorScheme(primary = Color(0xFF1B7A70), background = Color(0xFFF6F7F9), surface = Color(0xFFFFFFFF))
    } else {
        darkColorScheme(primary = Accent, background = Color(0xFF0E0F12), surface = Color(0xFF181A1F))
    }

    val api = remember(url, key) { Api(url, key) }
    val scope = rememberCoroutineScope()
    val player = remember { ExoPlayer.Builder(ctx).build() }
    var nowTitle by remember { mutableStateOf("") }
    var playing by remember { mutableStateOf(false) }

    DisposableEffect(player) {
        val l = object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) { playing = isPlaying }
            override fun onMediaMetadataChanged(m: MediaMetadata) { nowTitle = m.title?.toString() ?: "" }
        }
        player.addListener(l)
        onDispose { player.removeListener(l); player.release() }
    }

    fun play(t: Track) {
        scope.launch {
            runCatching {
                val u = api.streamUrl(t.id)
                player.setMediaItem(
                    MediaItem.Builder().setUri(u)
                        .setMediaMetadata(MediaMetadata.Builder().setTitle(t.title).setArtist(t.artist).build())
                        .build()
                )
                player.prepare()
                player.play()
            }
        }
    }

    MaterialTheme(colorScheme = scheme) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            BackHandler(enabled = screen !is Screen.Artists) {
                screen = when (val s = screen) {
                    is Screen.Tracks -> Screen.Albums(Artist(s.album.artist_id ?: "", s.album.artist ?: ""))
                    else -> Screen.Artists
                }
            }
            Column(Modifier.fillMaxSize()) {
                Box(Modifier.weight(1f)) {
                    when (val s = screen) {
                        Screen.Settings -> SettingsScreen(url, key, light) { u, k, l ->
                            prefs.baseUrl = u; prefs.apiKey = k; prefs.light = l
                            url = u; key = k; light = l
                            screen = Screen.Artists
                        }
                        Screen.Artists -> Page("Artists", onSettings = { screen = Screen.Settings }) {
                            Loaded(load = { api.artists() }, key = api) { list ->
                                LazyColumn {
                                    items(list, key = { it.id }) { a ->
                                        ListItem(headlineContent = { Text(a.name) },
                                            modifier = Modifier.clickable { screen = Screen.Albums(a) })
                                        HorizontalDivider()
                                    }
                                }
                            }
                        }
                        is Screen.Albums -> Page(s.artist.name, onBack = { screen = Screen.Artists }) {
                            Loaded(load = { api.albums(s.artist.id) }, key = s.artist.id) { list ->
                                LazyColumn {
                                    items(list, key = { it.id }) { a ->
                                        ListItem(
                                            headlineContent = { Text(a.title) },
                                            supportingContent = { a.year?.let { Text(it.toString()) } },
                                            modifier = Modifier.clickable { screen = Screen.Tracks(a) },
                                        )
                                        HorizontalDivider()
                                    }
                                }
                            }
                        }
                        is Screen.Tracks -> Page(
                            s.album.title,
                            onBack = { screen = Screen.Albums(Artist(s.album.artist_id ?: "", s.album.artist ?: "")) },
                        ) {
                            Loaded(load = { api.tracks(s.album.id) }, key = s.album.id) { list ->
                                LazyColumn {
                                    items(list, key = { it.id }) { t ->
                                        ListItem(
                                            headlineContent = { Text(t.title) },
                                            leadingContent = { Text((t.number ?: 0).toString()) },
                                            trailingContent = { Text(fmt(t.duration_s)) },
                                            modifier = Modifier.clickable { play(t) },
                                        )
                                        HorizontalDivider()
                                    }
                                }
                            }
                        }
                    }
                }
                if (nowTitle.isNotBlank()) {
                    Row(
                        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp),
                        verticalAlignment = Alignment.CenterVertically,
                    ) {
                        Text(nowTitle, Modifier.weight(1f), maxLines = 1)
                        TextButton(onClick = { if (player.isPlaying) player.pause() else player.play() }) {
                            Text(if (playing) "Pause" else "Play")
                        }
                    }
                }
            }
        }
    }
}

private fun fmt(s: Double): String {
    val t = s.toInt()
    return "%d:%02d".format(t / 60, t % 60)
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun Page(title: String, onBack: (() -> Unit)? = null, onSettings: (() -> Unit)? = null, content: @Composable () -> Unit) {
    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text(title, maxLines = 1) },
            navigationIcon = { if (onBack != null) TextButton(onClick = onBack) { Text("Back") } },
            actions = { if (onSettings != null) TextButton(onClick = onSettings) { Text("Settings") } },
        )
        Box(Modifier.weight(1f)) { content() }
    }
}

@Composable
private fun <T> Loaded(load: suspend () -> List<T>, key: Any, content: @Composable (List<T>) -> Unit) {
    var state by remember(key) { mutableStateOf<Result<List<T>>?>(null) }
    LaunchedEffect(key) { state = runCatching { load() } }
    val s = state
    when {
        s == null -> Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
        s.isFailure -> Text("Could not load: ${s.exceptionOrNull()?.message}. Check Settings.", Modifier.padding(16.dp))
        else -> content(s.getOrThrow())
    }
}

@Composable
private fun SettingsScreen(url: String, key: String, light: Boolean, onSave: (String, String, Boolean) -> Unit) {
    var u by remember { mutableStateOf(url) }
    var k by remember { mutableStateOf(key) }
    var l by remember { mutableStateOf(light) }
    Column(Modifier.fillMaxSize().padding(16.dp)) {
        Text("Settings", style = MaterialTheme.typography.headlineMedium)
        OutlinedTextField(
            u, { u = it }, label = { Text("Backend address, e.g. http://192.168.1.10:8020") },
            modifier = Modifier.fillMaxWidth().padding(top = 16.dp), singleLine = true,
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri),
        )
        OutlinedTextField(
            k, { k = it }, label = { Text("API key") },
            modifier = Modifier.fillMaxWidth().padding(top = 8.dp), singleLine = true,
            visualTransformation = PasswordVisualTransformation(),
        )
        Row(Modifier.padding(top = 16.dp), verticalAlignment = Alignment.CenterVertically) {
            Text("Light background", Modifier.weight(1f))
            Switch(checked = l, onCheckedChange = { l = it })
        }
        Button(onClick = { onSave(u.trim(), k.trim(), l) }, Modifier.padding(top = 16.dp)) { Text("Save") }
    }
}
