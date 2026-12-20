package com.ryane.plexplayer

import android.app.PendingIntent
import android.content.Intent
import android.os.Bundle
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.session.CommandButton
import androidx.media3.session.LibraryResult
import androidx.media3.session.MediaLibraryService
import androidx.media3.session.MediaSession
import androidx.media3.session.SessionCommand
import androidx.media3.session.SessionResult
import com.google.common.collect.ImmutableList
import com.google.common.util.concurrent.Futures
import com.google.common.util.concurrent.ListenableFuture
import com.google.common.util.concurrent.SettableFuture
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

/**
 * Keeps music playing in the background (notification, lock screen, Bluetooth buttons)
 * and gives Android Auto a browse tree: Recently added, Playlists, Artists.
 */
class PlaybackService : MediaLibraryService() {
    private var session: MediaLibrarySession? = null
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)

    /** Which list (album, playlist, mix) each song was last shown in. Android Auto sends only the song id when you tap it. */
    private val parentOf = java.util.concurrent.ConcurrentHashMap<String, String>()

    private val likeCmd = SessionCommand("pmp.like", Bundle.EMPTY)
    private val neverCmd = SessionCommand("pmp.never", Bundle.EMPTY)

    override fun onCreate() {
        super.onCreate()
        PlayerHub.holder(this) // makes sure play logging is running
        val open = PendingIntent.getActivity(
            this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        setMediaNotificationProvider(
            androidx.media3.session.DefaultMediaNotificationProvider(this).apply { setSmallIcon(R.drawable.ic_stat_prex) },
        )
        session = MediaLibrarySession.Builder(this, PlayerHub.player(this), Callback())
            .setSessionActivity(open).build()
    }

    override fun onGetSession(controllerInfo: MediaSession.ControllerInfo): MediaLibrarySession? = session

    override fun onDestroy() {
        session?.release()
        session = null
        super.onDestroy()
    }

    private fun api() = ApiProvider.get(this)

    private fun folder(id: String, title: String, subtitle: String? = null, art: android.net.Uri? = null): MediaItem =
        MediaItem.Builder().setMediaId(id).setMediaMetadata(
            MediaMetadata.Builder().setTitle(title).setSubtitle(subtitle).setArtworkUri(art)
                .setIsBrowsable(true).setIsPlayable(false).setMediaType(MediaMetadata.MEDIA_TYPE_FOLDER_MIXED).build(),
        ).build()

    /** Songs for a playlist or album, with the ranking emoji in front of the title (Android Auto only shows text). */
    private suspend fun trackItems(parent: String, tracks: List<Track>): List<MediaItem> {
        val a = api()
        // downloads must list instantly with no connection, so they only use rankings already on the phone
        val ranks: Map<String, RankInfo> = if (parent.startsWith("dl:")) PlayerHub.holder(this).ranks.toMap()
            else runCatching { a.ranks(tracks.map { it.id }.take(500)) }.getOrDefault(emptyMap())
        return tracks.map { t ->
            parentOf[t.id] = parent
            val r = ranks[t.id]
            val shown = if (r != null && (r.plays > 0 || r.manual != null)) "${r.emoji} ${t.title}" else t.title
            PlayerHub.trackItem(a, t, parent, shown)
        }
    }

    /** Album or artist ranking emojis for the car's browse lists, as "😍 " in front of the name (empty when there is no history). */
    private suspend fun groupEmojis(kind: String, ids: List<String>): Map<String, String> =
        runCatching { api().groupRanks(kind, ids).filter { it.value.plays > 0 || it.value.explicit > 0 }.mapValues { (if (it.value.explicit > 0) "🔞 " else "") + (if (it.value.plays > 0) it.value.emoji + " " else "") } }
            .getOrDefault(emptyMap())

    /** The server's list, or the downloaded songs of it when the server cannot be reached. */
    private suspend fun orDownloaded(key: String, load: suspend () -> List<Track>): List<Track> =
        runCatching { load() }.getOrElse { e -> Downloads.group(key)?.let { Downloads.ready(it) }?.takeIf { it.isNotEmpty() } ?: throw e }

    private suspend fun children(parentId: String): List<MediaItem> {
        val a = api()
        return when {
            // the car shows only four tabs: with downloads, Recently added moves inside Playlists to make room
            parentId == "root" -> listOf(
                folder("mix", "Daily Mix"),
                if (Downloads.have.isEmpty()) folder("recent", "Recently added") else folder("downloads", "Downloads"),
                folder("playlists", "Playlists"),
                folder("artists", "Artists"),
            )
            parentId == "downloads" -> listOf(folder("dl:all", "All downloaded songs")) +
                Downloads.index.groups.filter { Downloads.ready(it).isNotEmpty() }
                    .map { folder("dl:${it.key}", it.title, "${Downloads.ready(it).size} songs") }
            parentId == "dl:all" -> trackItems(parentId, Downloads.wanted().filter { it.id in Downloads.have })
            parentId.startsWith("dl:") -> trackItems(parentId, Downloads.group(parentId.removePrefix("dl:"))?.let { Downloads.ready(it) } ?: emptyList())
            parentId == "mix" -> trackItems("mix", orDownloaded(Downloads.AUTO_MIX) { a.mixLatest().mix?.tracks ?: emptyList() })
            parentId == "recent" -> a.recentAlbums().let { l -> val e = groupEmojis("album", l.map { it.id }); l.map { folder("album:${it.id}", (e[it.id] ?: "") + it.title, it.artist, PlayerHub.artUri(it.thumb, 300)) } }
            parentId == "playlists" -> (if (Downloads.have.isEmpty()) emptyList() else listOf(folder("recent", "Recently added"))) +
                a.playlists().map { folder("playlist:${it.id}", it.title, "${it.count} songs", PlayerHub.artUri(it.thumb, 300)) }
            parentId == "artists" -> a.artists().sortedBy { it.name.lowercase() }.let { l -> val e = groupEmojis("artist", l.map { it.id }); l.map { folder("artist:${it.id}", (e[it.id] ?: "") + it.name, null, PlayerHub.artUri(it.thumb, 300)) } }
            parentId.startsWith("artist:") -> a.artistAlbums(parentId.removePrefix("artist:")).let { l -> val e = groupEmojis("album", l.map { it.id }); l.map { folder("album:${it.id}", (e[it.id] ?: "") + it.title, it.year?.toString(), PlayerHub.artUri(it.thumb, 300)) } }
            parentId.startsWith("album:") -> trackItems(parentId, orDownloaded(parentId) { a.albumTracks(parentId.removePrefix("album:")) })
            parentId.startsWith("playlist:") -> trackItems(parentId, orDownloaded(parentId) { a.playlistTracks(parentId.removePrefix("playlist:")) })
            else -> emptyList()
        }
    }

    /** A spoken search ("play Logic and friends on Prex") arrives as one item carrying only the words. */
    private fun searchOf(items: List<MediaItem>): String? =
        items.singleOrNull()?.requestMetadata?.searchQuery?.trim()?.takeIf { it.isNotEmpty() }

    /** Runs the AI search radio for a spoken search and keeps it going (or the artist's radio when the model is offline). */
    private suspend fun aiSearchItems(q: String): List<MediaItem> {
        val a = api()
        val r = a.aiRadio(q, 60)
        if (r.tracks.isEmpty()) error(r.message ?: "Nothing in your library fits \"$q\"")
        val holder = PlayerHub.holder(this)
        kotlinx.coroutines.withContext(Dispatchers.Main) {
            val fb = r.fallback
            if (fb != null) holder.useFallbackRadio(fb.kind, fb.id, r.title) else holder.useAi(r)
        }
        return r.tracks.map { PlayerHub.trackItem(a, it) }
    }

    private inner class Callback : MediaLibrarySession.Callback {
        override fun onConnect(session: MediaSession, controller: MediaSession.ControllerInfo): MediaSession.ConnectionResult {
            val commands = MediaSession.ConnectionResult.DEFAULT_SESSION_AND_LIBRARY_COMMANDS.buildUpon()
                .add(likeCmd).add(neverCmd).build()
            val layout = ImmutableList.of(
                CommandButton.Builder().setDisplayName("Really like").setIconResId(R.drawable.ic_heart).setSessionCommand(likeCmd).build(),
                CommandButton.Builder().setDisplayName("Never again").setIconResId(R.drawable.ic_block).setSessionCommand(neverCmd).build(),
            )
            return MediaSession.ConnectionResult.AcceptedResultBuilder(session)
                .setAvailableSessionCommands(commands).setCustomLayout(layout).build()
        }

        override fun onCustomCommand(
            session: MediaSession, controller: MediaSession.ControllerInfo, customCommand: SessionCommand, args: Bundle,
        ): ListenableFuture<SessionResult> {
            val id = session.player.currentMediaItem?.mediaId
            if (id != null) {
                val never = customCommand.customAction == "pmp.never"
                scope.launch { runCatching { api().feedback(id, !never, never) } }
                if (never) session.player.seekToNextMediaItem()
            }
            return Futures.immediateFuture(SessionResult(SessionResult.RESULT_SUCCESS))
        }

        override fun onGetLibraryRoot(
            session: MediaLibrarySession, browser: MediaSession.ControllerInfo, params: LibraryParams?,
        ): ListenableFuture<LibraryResult<MediaItem>> =
            Futures.immediateFuture(LibraryResult.ofItem(folder("root", "Prex"), params))

        override fun onGetChildren(
            session: MediaLibrarySession, browser: MediaSession.ControllerInfo, parentId: String,
            page: Int, pageSize: Int, params: LibraryParams?,
        ): ListenableFuture<LibraryResult<ImmutableList<MediaItem>>> {
            val f = SettableFuture.create<LibraryResult<ImmutableList<MediaItem>>>()
            scope.launch {
                try {
                    val all = children(parentId)
                    val from = (page * pageSize).coerceAtMost(all.size)
                    val to = (from + pageSize).coerceAtMost(all.size)
                    f.set(LibraryResult.ofItemList(ImmutableList.copyOf(all.subList(from, to)), params))
                } catch (e: Exception) {
                    f.set(LibraryResult.ofError(LibraryResult.RESULT_ERROR_UNKNOWN))
                }
            }
            return f
        }

        override fun onGetItem(
            session: MediaLibrarySession, browser: MediaSession.ControllerInfo, mediaId: String,
        ): ListenableFuture<LibraryResult<MediaItem>> =
            Futures.immediateFuture(LibraryResult.ofItem(folder(mediaId, mediaId), null))

        /** The controller sends only ids. Playable songs get their stream address here. */
        override fun onAddMediaItems(
            mediaSession: MediaSession, controller: MediaSession.ControllerInfo, mediaItems: MutableList<MediaItem>,
        ): ListenableFuture<MutableList<MediaItem>> {
            searchOf(mediaItems)?.let { q ->
                val f = SettableFuture.create<MutableList<MediaItem>>()
                scope.launch { runCatching { aiSearchItems(q) }.onSuccess { f.set(it.toMutableList()) }.onFailure { f.setException(it) } }
                return f
            }
            val a = api()
            val out = mediaItems.map { mi ->
                if (mi.localConfiguration == null && !mi.mediaId.contains(':')) {
                    mi.buildUpon().setUri(a.streamUrl(mi.mediaId)).build()
                } else mi
            }.toMutableList()
            return Futures.immediateFuture(out)
        }

        /** Tapping one song in a list queues the whole album or playlist, starting at that song. */
        override fun onSetMediaItems(
            mediaSession: MediaSession, controller: MediaSession.ControllerInfo,
            mediaItems: MutableList<MediaItem>, startIndex: Int, startPositionMs: Long,
        ): ListenableFuture<MediaSession.MediaItemsWithStartPosition> {
            searchOf(mediaItems)?.let { q ->
                val f = SettableFuture.create<MediaSession.MediaItemsWithStartPosition>()
                scope.launch {
                    runCatching { aiSearchItems(q) }
                        .onSuccess { f.set(MediaSession.MediaItemsWithStartPosition(it, 0, 0)) }
                        .onFailure { f.setException(it) }
                }
                return f
            }
            val one = mediaItems.singleOrNull()
            val parent = one?.mediaMetadata?.extras?.getString("parent") ?: one?.let { parentOf[it.mediaId] }
            if (one == null || parent == null) return super.onSetMediaItems(mediaSession, controller, mediaItems, startIndex, startPositionMs)
            val f = SettableFuture.create<MediaSession.MediaItemsWithStartPosition>()
            scope.launch {
                try {
                    val list = children(parent).filter { it.mediaMetadata.isPlayable == true }
                    val idx = list.indexOfFirst { it.mediaId == one.mediaId }.coerceAtLeast(0)
                    f.set(MediaSession.MediaItemsWithStartPosition(list, idx, startPositionMs))
                } catch (e: Exception) {
                    f.setException(e)
                }
            }
            return f
        }
    }
}
