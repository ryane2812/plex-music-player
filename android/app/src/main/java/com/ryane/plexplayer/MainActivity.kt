package com.ryane.plexplayer

import androidx.compose.ui.graphics.SolidColor
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.BackHandler
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.layout.navigationBarsPadding
import androidx.compose.foundation.layout.width
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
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
import coil.ImageLoader
import kotlinx.coroutines.launch

sealed interface Dest {
    data object Home : Dest
    data object Search : Dest
    data object Library : Dest
    data object Settings : Dest
    data object NowPlaying : Dest
    data class AlbumD(val a: Album) : Dest
    data class PlaylistD(val p: Playlist) : Dest
    data class ArtistD(val a: Artist) : Dest
    data object Cleanup : Dest
    data object ChecksD : Dest
    data object FlagsD : Dest
    data class RenameD(val scope: String = "album", val id: String? = null, val name: String? = null) : Dest
    data class BulkD(val kind: String, val id: String, val name: String) : Dest
    data class CheckListD(val kind: String) : Dest
    data object MixD : Dest
    data object DownloadsD : Dest
    data class DownloadGroupD(val key: String) : Dest
    data class FixD(val a: SuspArtist) : Dest
    data class TagEditD(val t: Track) : Dest
    data class AudioEditD(val t: Track) : Dest
}

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val prefs = Prefs(this)
        PlayerHub.bindService(this)
        if (android.os.Build.VERSION.SDK_INT >= 33) {
            registerForActivityResult(androidx.activity.result.contract.ActivityResultContracts.RequestPermission()) { }
                .launch(android.Manifest.permission.POST_NOTIFICATIONS)
        }
        setContent { Root(prefs) }
        playFromSearch(intent)
    }

    override fun onNewIntent(intent: android.content.Intent) {
        super.onNewIntent(intent)
        playFromSearch(intent)
    }

    /** "Hey Google, play Logic and friends on Prex": a spoken search starts an AI search radio. */
    private fun playFromSearch(intent: android.content.Intent?) {
        if (intent?.action != android.provider.MediaStore.INTENT_ACTION_MEDIA_PLAY_FROM_SEARCH) return
        val q = intent.getStringExtra(android.app.SearchManager.QUERY)?.trim().orEmpty()
        val player = PlayerHub.holder(this)
        if (q.isEmpty()) { if (player.queue.isNotEmpty() && !player.isPlaying) player.toggle(); return }
        launchAiSearch(player, q) { m -> if (m != null && !m.startsWith("Reading")) android.widget.Toast.makeText(this, m, android.widget.Toast.LENGTH_LONG).show() }
    }
}

@Composable
fun Root(prefs: Prefs) {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val scope = rememberCoroutineScope()
    var light by remember { mutableStateOf(prefs.light) }
    var accent by remember { mutableIntStateOf(prefs.accentIndex.coerceIn(0, AccentOptions.size - 1)) }
    var ground by remember { mutableIntStateOf(prefs.backgroundIndex.coerceIn(0, BackgroundOptions.size - 1)) }
    var mix by remember { mutableStateOf(prefs.mixStyle) }
    var api by remember { mutableStateOf(Api(prefs.baseUrl, prefs.apiKey)) }
    var libTab by remember { mutableIntStateOf(0) }
    var stack by remember { mutableStateOf(listOf<Dest>(if (prefs.baseUrl.isBlank()) Dest.Settings else Dest.Home)) }

    val isTv = remember {
        (ctx.getSystemService(android.content.Context.UI_MODE_SERVICE) as android.app.UiModeManager).currentModeType ==
            android.content.res.Configuration.UI_MODE_TYPE_TELEVISION
    }
    Relay.on = isTv
    val player = remember { PlayerHub.holder(ctx) }

    val loader = remember(api) {
        val client = api.client.newBuilder().addInterceptor { chain ->
            chain.proceed(chain.request().newBuilder().header("X-API-Key", api.key).build())
        }.build()
        ImageLoader.Builder(ctx).okHttpClient(client).crossfade(true).build()
    }

    fun push(d: Dest) { stack = stack + d }
    fun top(d: Dest) { stack = listOf(d) }
    // tapping the name of the page you are already on does nothing, instead of stacking a copy of it
    fun open(d: Dest) {
        val now = stack.last()
        val same = (d is Dest.AlbumD && now is Dest.AlbumD && d.a.id == now.a.id) ||
            (d is Dest.ArtistD && now is Dest.ArtistD && d.a.id == now.a.id)
        if (!same) push(d)
    }
    var menuTarget by remember { mutableStateOf<MenuTarget?>(null) }
    val dest = stack.last()
    BackHandler(enabled = stack.size > 1) { stack = stack.dropLast(1) }

    val playFrom: (List<Track>, Int, String) -> Unit = { l, i, s -> player.playQueue(l, i, s) }

    AppTheme(light, AccentOptions[accent], BackgroundOptions[ground]) {
        CompositionLocalProvider(LocalApi provides api, LocalLoader provides loader, LocalPlayer provides player, LocalMenu provides { menuTarget = it }, LocalNav provides { open(it) }) {
            androidx.compose.material3.Surface(
                Modifier.fillMaxSize().background(if (light) SolidColor(MaterialTheme.colorScheme.background) else BackgroundOptions[ground].brush),
                color = androidx.compose.ui.graphics.Color.Transparent,
                contentColor = MaterialTheme.colorScheme.onBackground,
            ) {
            if (isTv) {
                TvShell(prefs, light, accent, ground, { light = it; prefs.light = it }, { accent = it; prefs.accentIndex = it }, { ground = it; prefs.backgroundIndex = it }, { u, k -> api = Api(u, k) })
            } else
            Column(Modifier.fillMaxSize().statusBarsPadding()) {
                UpdateBanner()
                Box(Modifier.weight(1f).fillMaxWidth()) {
                    when (val d = dest) {
                        Dest.Home -> HomeScreen(
                            player.recent, mix, { mix = it; prefs.mixStyle = it; scope.launch { runCatching { api.putMixSettings(MixPut(style = it)) } } }, { push(Dest.Settings) }, { push(Dest.MixD) },
                            { push(Dest.AlbumD(it)) }, { push(Dest.PlaylistD(it)) },
                            { l, i -> playFrom(l, i, "Recently played") },
                            { push(Dest.DownloadsD) },
                        )
                        Dest.Search -> SearchScreen({ push(Dest.ArtistD(it)) }, { push(Dest.AlbumD(it)) }, playFrom)
                        Dest.Library -> LibraryScreen(libTab, { libTab = it }, { push(Dest.ArtistD(it)) },
                            { push(Dest.AlbumD(it)) }, { push(Dest.PlaylistD(it)) }, playFrom, { push(Dest.DownloadsD) })
                        Dest.Settings -> SettingsScreen(
                            prefs, light, accent, ground,
                            { light = it; prefs.light = it },
                            { accent = it; prefs.accentIndex = it },
                            { ground = it; prefs.backgroundIndex = it },
                            { u, k -> api = Api(u, k) },
                            if (stack.size > 1) ({ stack = stack.dropLast(1) }) else null,
                            { push(Dest.Cleanup) },
                            { push(Dest.ChecksD) },
                            { push(Dest.RenameD()) },
                            { push(Dest.FlagsD) },
                        )
                        Dest.NowPlaying -> NowPlayingScreen({ stack = stack.dropLast(1) }, { push(Dest.TagEditD(it)) }, { push(Dest.AudioEditD(it)) },
                            { t -> if (t.artist_id != null) push(Dest.ArtistD(Artist(t.artist_id, t.artist ?: "", null))) },
                            { t -> if (t.album_id != null) push(Dest.AlbumD(Album(t.album_id, t.album ?: "", t.artist, t.artist_id, null, t.thumb))) })
                        is Dest.AlbumD -> AlbumScreen(d.a) { stack = stack.dropLast(1) }
                        is Dest.PlaylistD -> PlaylistScreen(d.p) { stack = stack.dropLast(1) }
                        Dest.MixD -> MixScreen { stack = stack.dropLast(1) }
                        Dest.DownloadsD -> DownloadsScreen({ stack = stack.dropLast(1) }, { push(Dest.DownloadGroupD(it)) })
                        is Dest.DownloadGroupD -> DownloadGroupScreen(d.key) { stack = stack.dropLast(1) }
                        is Dest.BulkD -> BulkScreen(d.kind, d.id, d.name) { stack = stack.dropLast(1) }
                        is Dest.RenameD -> RenameScreen(d.scope, d.id, d.name) { stack = stack.dropLast(1) }
                        Dest.FlagsD -> FlagsScreen({ stack = stack.dropLast(1) }, { push(Dest.TagEditD(it)) }, { c -> if (c.album_id != null) push(Dest.AlbumD(Album(c.album_id, c.album ?: "", c.artist, c.artist_id, null, c.thumb))) })
                        Dest.ChecksD -> ChecksScreen({ stack = stack.dropLast(1) }, { push(Dest.CheckListD(it)) })
                        is Dest.CheckListD -> CheckListScreen(d.kind, { stack = stack.dropLast(1) }, { push(Dest.TagEditD(it)) })
                        Dest.Cleanup -> CleanupScreen({ stack = stack.dropLast(1) }, { push(Dest.FixD(it)) })
                        is Dest.FixD -> FixArtistScreen(d.a) { stack = stack.dropLast(1) }
                        is Dest.AudioEditD -> AudioEditScreen(d.t) { stack = stack.dropLast(1) }
                        is Dest.TagEditD -> TagEditScreen(d.t) { stack = stack.dropLast(1) }
                        is Dest.ArtistD -> ArtistScreen(d.a, { stack = stack.dropLast(1) }, { push(Dest.AlbumD(it)) })
                    }
                }
                ContextMenuHost(menuTarget, { menuTarget = null }) { push(it) }
                if (dest != Dest.NowPlaying) {
                    MiniPlayer { push(Dest.NowPlaying) }
                    BottomNav(dest) { top(it) }
                }
            }
            }
        }
    }
}

@Composable
private fun MiniPlayer(onOpen: () -> Unit) {
    val player = LocalPlayer.current
    val cs = MaterialTheme.colorScheme
    val t = player.current ?: return
    val rank = player.ranks[t.id]
    Row(
        Modifier.fillMaxWidth().height(64.dp).background(cs.surface).clickable(onClick = onOpen).padding(horizontal = 12.dp),
        verticalAlignment = Alignment.CenterVertically,
    ) {
        Art(t.thumb ?: player.queue.firstOrNull()?.thumb, 44.dp, 8.dp)
        Column(Modifier.weight(1f).padding(horizontal = 12.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                if (rank != null && (rank.plays > 0 || rank.manual != null)) RankIcon(rank, 18.dp, Modifier.padding(end = 5.dp))
                Text(t.title, fontSize = 14.sp, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
            }
            // artist and album open their pages; the rest of the bar still opens Now Playing
            val nav = LocalNav.current
            Row(verticalAlignment = Alignment.CenterVertically) {
                val artistId = t.artist_id
                val albumId = t.album_id
                if (!t.artist.isNullOrBlank()) {
                    Text(t.artist, fontSize = 13.sp, color = LocalAccentText.current, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false).clickable(enabled = artistId != null) {
                            if (artistId != null) nav(Dest.ArtistD(Artist(artistId, t.artist, null)))
                        }.padding(vertical = 5.dp))
                }
                if (!t.album.isNullOrBlank()) {
                    Text("  ·  ", fontSize = 13.sp, color = cs.onSurfaceVariant)
                    Text(t.album, fontSize = 13.sp, color = LocalAccentText.current, maxLines = 1, overflow = TextOverflow.Ellipsis,
                        modifier = Modifier.weight(1f, fill = false).clickable(enabled = albumId != null) {
                            if (albumId != null) nav(Dest.AlbumD(Album(albumId, t.album, t.artist, artistId, null, t.thumb)))
                        }.padding(vertical = 5.dp))
                }
            }
        }
        Box(Modifier.width(44.dp).height(44.dp).clickable { player.toggle() }, contentAlignment = Alignment.Center) {
            PrexIcon(if (player.isPlaying) Ic.Pause else Ic.Play, 34.dp)
        }
        Box(Modifier.width(44.dp).height(44.dp).clickable { player.next() }, contentAlignment = Alignment.Center) {
            PrexIcon(Ic.Next, 34.dp)
        }
    }
}

@Composable
private fun BottomNav(current: Dest, onSelect: (Dest) -> Unit) {
    val cs = MaterialTheme.colorScheme
    val items = listOf(Triple("Home", Ic.Home, Dest.Home), Triple("Search", Ic.Search, Dest.Search), Triple("Library", Ic.Music, Dest.Library))
    Row(Modifier.fillMaxWidth().background(cs.surface).navigationBarsPadding().height(60.dp)) {
        items.forEach { (name, ic, d) ->
            val sel = current == d
            Column(
                Modifier.weight(1f).fillMaxSize().clickable { onSelect(d) },
                horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = androidx.compose.foundation.layout.Arrangement.Center,
            ) {
                PrexIcon(ic, 28.dp, active = sel)
                Text(name, fontSize = 11.sp, color = if (sel) LocalAccentText.current else cs.onSurfaceVariant,
                    fontWeight = if (sel) FontWeight.SemiBold else FontWeight.Normal)
            }
        }
    }
}
