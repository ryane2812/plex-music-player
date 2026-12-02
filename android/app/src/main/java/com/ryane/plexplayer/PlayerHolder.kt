package com.ryane.plexplayer

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.compose.runtime.mutableStateMapOf
import androidx.media3.common.MediaItem
import androidx.media3.common.MediaMetadata
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import java.time.Instant
import java.util.UUID

/** Owns the ExoPlayer, the queue, play/skip logging and the ranking cache. */
class PlayerHolder(
    ctx: Context,
    private val api: () -> Api,
    private val scope: CoroutineScope,
    private val onStarted: (Track) -> Unit,
) {
    val exo: ExoPlayer = ExoPlayer.Builder(ctx).build()
    var queue by mutableStateOf<List<Track>>(emptyList())
    var index by mutableIntStateOf(0)
    var isPlaying by mutableStateOf(false)
    var positionMs by mutableLongStateOf(0L)
    var durationMs by mutableLongStateOf(0L)
    var source by mutableStateOf("")
    val ranks: SnapshotStateMap<String, RankInfo> = mutableStateMapOf()
    val liked: SnapshotStateMap<String, Boolean> = mutableStateMapOf()

    val current: Track? get() = queue.getOrNull(index)

    private var startedAt: String = Instant.now().toString()

    init {
        exo.addListener(object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) { this@PlayerHolder.isPlaying = isPlaying }

            override fun onMediaItemTransition(item: MediaItem?, reason: Int) {
                index = exo.currentMediaItemIndex
                durationMs = exo.duration.coerceAtLeast(0)
                startedAt = Instant.now().toString()
                current?.let { onStarted(it); loadRanks(listOf(it.id)) }
            }

            override fun onPlaybackStateChanged(state: Int) {
                durationMs = exo.duration.coerceAtLeast(0)
                if (state == Player.STATE_ENDED) {
                    queue.getOrNull(exo.currentMediaItemIndex)?.let { log(it, exo.duration, true) }
                }
            }

            override fun onPositionDiscontinuity(
                oldPosition: Player.PositionInfo, newPosition: Player.PositionInfo, reason: Int,
            ) {
                val t = queue.getOrNull(oldPosition.mediaItemIndex) ?: return
                if (oldPosition.mediaItemIndex == newPosition.mediaItemIndex) return
                when (reason) {
                    Player.DISCONTINUITY_REASON_AUTO_TRANSITION -> log(t, oldPosition.positionMs, true)
                    Player.DISCONTINUITY_REASON_SEEK, Player.DISCONTINUITY_REASON_REMOVE ->
                        log(t, oldPosition.positionMs, false)
                }
            }
        })
    }

    /** Posts one play event. Skips and finishes are graded by the backend. */
    private fun log(t: Track, listenedMs: Long, finished: Boolean) {
        if (listenedMs < 1000) return
        val started = startedAt
        scope.launch(Dispatchers.IO) {
            runCatching {
                api().postPlay(UUID.randomUUID().toString(), t, started, listenedMs / 1000.0, finished)
                val r = api().ranks(listOf(t.id))
                scope.launch { ranks.putAll(r) }
            }
        }
    }

    fun playQueue(tracks: List<Track>, start: Int, from: String) {
        if (tracks.isEmpty()) return
        val a = api()
        queue = tracks
        source = from
        val items = tracks.map {
            MediaItem.Builder().setMediaId(it.id).setUri(a.streamUrl(it.id))
                .setMediaMetadata(MediaMetadata.Builder().setTitle(it.title).setArtist(it.artist).build())
                .build()
        }
        exo.setMediaItems(items, start, 0)
        exo.prepare()
        exo.play()
        index = start
        loadRanks(tracks.map { it.id }.take(100))
    }

    fun toggle() { if (exo.isPlaying) exo.pause() else exo.play() }
    fun next() { exo.seekToNextMediaItem() }
    fun previous() { exo.seekToPreviousMediaItem() }
    fun seekTo(ms: Long) { exo.seekTo(ms) }
    fun tick() { positionMs = exo.currentPosition; if (durationMs <= 0) durationMs = exo.duration.coerceAtLeast(0) }

    fun loadRanks(ids: List<String>) {
        val need = ids.filter { it !in ranks }
        if (need.isEmpty()) return
        scope.launch(Dispatchers.IO) {
            runCatching {
                val r = api().ranks(need.take(500))
                scope.launch { ranks.putAll(r) }
            }
        }
    }

    fun setFeedback(t: Track, like: Boolean, never: Boolean) {
        liked[t.id] = like
        val manual = if (never) "never" else if (like) "like" else null
        ranks[t.id]?.let { ranks[t.id] = it.copy(manual = manual) }
        scope.launch(Dispatchers.IO) {
            runCatching {
                api().feedback(t.id, like, never)
                val r = api().ranks(listOf(t.id))
                scope.launch { ranks.putAll(r) }
            }
        }
    }

    fun release() = exo.release()
}
