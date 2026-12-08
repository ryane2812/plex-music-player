package com.ryane.plexplayer

import android.content.ComponentName
import android.content.Context
import android.net.Uri
import android.os.Bundle
import androidx.media3.common.AudioAttributes
import androidx.media3.common.C
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.exoplayer.DefaultLoadControl
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.ResolvingDataSource
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.session.MediaController
import androidx.media3.session.SessionToken

/** One ExoPlayer and one PlayerHolder for the whole app, shared by the screens and the playback service. */
object PlayerHub {
    private var exo: ExoPlayer? = null
    private var holderInst: PlayerHolder? = null
    private var controller: Any? = null

    fun player(ctx: Context): ExoPlayer = exo ?: synchronized(this) {
        exo ?: ExoPlayer.Builder(ctx.applicationContext)
            .setMediaSourceFactory(DefaultMediaSourceFactory(offlineFirst(ctx.applicationContext)))
            .setAudioAttributes(
                AudioAttributes.Builder().setUsage(C.USAGE_MEDIA).setContentType(C.AUDIO_CONTENT_TYPE_MUSIC).build(), true,
            )
            .setHandleAudioBecomingNoisy(true)
            // keeps the Wi-Fi and CPU awake while music plays, so the screen being off doesn't make the stream stall
            .setWakeMode(C.WAKE_MODE_NETWORK)
            // fills a bigger buffer in fewer bursts: fewer stalls on a slow or VPN link, and the radio wakes up less often
            .setLoadControl(DefaultLoadControl.Builder().setBufferDurationsMs(30_000, 120_000, 2_500, 5_000).build())
            .build().also { exo = it }
    }

    /** Plays the downloaded file in place of the stream address, decided at the moment each song is opened. */
    private fun offlineFirst(ctx: Context) = ResolvingDataSource.Factory(DefaultDataSource.Factory(ctx)) { spec ->
        val path = spec.uri.pathSegments
        val local = if (path.size >= 2 && path[path.size - 2] in listOf("stream", "play")) Downloads.file(path.last()) else null
        if (local != null) spec.withUri(Uri.fromFile(local)) else spec
    }

    fun holder(ctx: Context): PlayerHolder = holderInst ?: synchronized(this) {
        holderInst ?: PlayerHolder(ctx.applicationContext).also { holderInst = it }
    }

    /** Connects to the playback service so it stays alive and shows the notification while music plays. */
    fun bindService(ctx: Context) {
        if (controller != null) return
        val token = SessionToken(ctx, ComponentName(ctx, PlaybackService::class.java))
        controller = MediaController.Builder(ctx.applicationContext, token).buildAsync()
    }

    fun artUrlWithKey(api: Api, thumb: String?, size: Int = 500): Uri? {
        val u = api.artUrl(thumb, size) ?: return null
        return Uri.parse(u + "&key=" + java.net.URLEncoder.encode(api.key, "UTF-8"))
    }

    /** Cover address for Android Auto and the notification: a content:// address served by ArtProvider (cached on the phone). */
    fun artUri(thumb: String?, size: Int = 500): Uri? = ArtProvider.uri(thumb, size)

    /** A playable item. mediaId is the Plex track id so play logging and feedback keep working everywhere. */
    fun trackItem(api: Api, t: Track, parent: String? = null, titleShown: String? = null): MediaItem {
        val extras = Bundle().apply {
            putString("raw_title", t.title)
            putString("thumb", t.thumb)
            putString("album_id", t.album_id)
            putString("artist_id", t.artist_id)
            putString("album", t.album)
            putDouble("duration_s", t.duration_s)
            putInt("number", t.number ?: 0)
            if (parent != null) putString("parent", parent)
        }
        val meta = MediaMetadata.Builder()
            .setTitle(titleShown ?: t.title).setDisplayTitle(titleShown ?: t.title)
            .setArtist(t.artist).setAlbumArtist(t.artist).setAlbumTitle(t.album)
            // Android Auto and the car show these two lines under the title, so give it artist and album explicitly
            .setSubtitle(listOfNotNull(t.artist, t.album).filter { it.isNotBlank() }.joinToString(" · ").ifEmpty { null })
            .setArtworkUri(artUri(t.thumb, 800))
            .setIsBrowsable(false).setIsPlayable(true)
            .setMediaType(MediaMetadata.MEDIA_TYPE_MUSIC)
            .setExtras(extras).build()
        return MediaItem.Builder().setMediaId(t.id).setUri(api.streamUrl(t.id)).setMediaMetadata(meta).build()
    }

    fun trackOf(mi: MediaItem): Track {
        val e = mi.mediaMetadata.extras
        return Track(
            id = mi.mediaId,
            title = e?.getString("raw_title") ?: mi.mediaMetadata.title?.toString() ?: "",
            artist = mi.mediaMetadata.artist?.toString(),
            artist_id = e?.getString("artist_id"),
            album = mi.mediaMetadata.albumTitle?.toString(),
            album_id = e?.getString("album_id"),
            number = e?.getInt("number")?.takeIf { it > 0 },
            duration_s = e?.getDouble("duration_s") ?: 0.0,
            thumb = e?.getString("thumb"),
        )
    }
}

/** Gives the same Api object to everyone as long as the saved address and key do not change. */
object ApiProvider {
    private var cached: Api? = null
    fun get(ctx: Context): Api {
        val p = Prefs(ctx)
        val c = cached
        if (c != null && c.base == p.baseUrl && c.key == p.apiKey) return c
        return Api(p.baseUrl, p.apiKey).also { cached = it }
    }
}
