package com.ryane.plexplayer

import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshots.SnapshotStateMap
import androidx.media3.common.MediaItem
import androidx.media3.common.Player
import androidx.media3.exoplayer.ExoPlayer
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.Instant
import java.util.UUID

/**
 * App-wide player state, queue, play/skip logging and the ranking cache.
 * It lives for the whole process (not the screen), so plays are still logged with the screen off.
 */
class PlayerHolder(private val ctx: Context) {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val prefs = Prefs(ctx)
    val exo: ExoPlayer = PlayerHub.player(ctx)

    var queue by mutableStateOf<List<Track>>(emptyList())
    var index by mutableIntStateOf(0)
    var isPlaying by mutableStateOf(false)
    var positionMs by mutableLongStateOf(0L)
    var durationMs by mutableLongStateOf(0L)
    var source by mutableStateOf("")
    /** True while the trim screen is playing a preview; plays are not logged then. */
    var previewing by mutableStateOf(false)
    var recent by mutableStateOf(prefs.recent)
    val ranks: SnapshotStateMap<String, RankInfo> = mutableStateMapOf()
    val liked: SnapshotStateMap<String, Boolean> = mutableStateMapOf()

    val current: Track? get() = queue.getOrNull(index)

    private var startedAt: String = Instant.now().toString()

    private fun api() = ApiProvider.get(ctx)

    private fun syncQueue() {
        val n = exo.mediaItemCount
        val items = (0 until n).map { exo.getMediaItemAt(it) }
        if (items.map { it.mediaId } != queue.map { it.id }) queue = items.map { PlayerHub.trackOf(it) }
        index = exo.currentMediaItemIndex
    }

    init {
        syncQueue()
        isPlaying = exo.isPlaying
        exo.addListener(object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                this@PlayerHolder.isPlaying = isPlaying
                PlayerWidget.update(ctx)
            }

            override fun onTimelineChanged(timeline: androidx.media3.common.Timeline, reason: Int) { syncQueue() }

            override fun onMediaItemTransition(item: MediaItem?, reason: Int) {
                syncQueue()
                PlayerWidget.update(ctx)
                durationMs = exo.duration.coerceAtLeast(0)
                startedAt = Instant.now().toString()
                current?.takeIf { !previewing }?.let { t ->
                    recent = (listOf(t) + recent.filter { it.id != t.id }).take(20)
                    prefs.recent = recent
                    loadRanks(listOf(t.id))
                }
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
        if (listenedMs < 1000 || previewing) return
        val started = startedAt
        scope.launch(Dispatchers.IO) {
            runCatching {
                api().postPlay(UUID.randomUUID().toString(), t, started, listenedMs / 1000.0, finished)
                val r = api().ranks(listOf(t.id))
                scope.launch { ranks.putAll(r) }
            }
        }
    }

    /** Shows new info (title, album, cover) for a song everywhere in the player, without interrupting playback. */
    fun updateTrack(nt: Track) {
        queue = queue.map { if (it.id == nt.id) nt else it }
        if (previewing) return
        val a = api()
        for (i in 0 until exo.mediaItemCount) {
            if (i != exo.currentMediaItemIndex && exo.getMediaItemAt(i).mediaId == nt.id) exo.replaceMediaItem(i, PlayerHub.trackItem(a, nt))
        }
    }

    /**
     * Asks Plex for the song again a few times (it takes a while to re-read changed files) and shows what it says.
     * If expectAlbum is given, Plex's answer is only used once it already shows that album.
     */
    fun refreshSoon(id: String, expectAlbum: String?, delays: List<Long> = listOf(3000, 15000, 60000)) {
        scope.launch {
            for (d in delays) {
                kotlinx.coroutines.delay(d)
                val nt = withContext(Dispatchers.IO) { runCatching { api().trackFresh(id) }.getOrNull() } ?: continue
                if (expectAlbum == null || nt.album.equals(expectAlbum, ignoreCase = true)) updateTrack(nt)
            }
        }
    }

    fun playQueue(tracks: List<Track>, start: Int, from: String) {
        if (tracks.isEmpty()) return
        previewing = false
        val a = api()
        source = from
        exo.setMediaItems(tracks.map { PlayerHub.trackItem(a, it) }, start, 0)
        exo.prepare()
        exo.play()
        queue = tracks
        index = start
        loadRanks(tracks.map { it.id }.take(100))
    }

    /** Queue controls. The queue list updates itself when the player's playlist changes. */
    fun playNext(ts: List<Track>) {
        if (ts.isEmpty()) return
        if (exo.mediaItemCount == 0) { playQueue(ts, 0, "Queue"); return }
        val a = api()
        exo.addMediaItems(exo.currentMediaItemIndex + 1, ts.map { PlayerHub.trackItem(a, it) })
        loadRanks(ts.map { it.id })
    }

    fun addToQueue(ts: List<Track>) {
        if (ts.isEmpty()) return
        if (exo.mediaItemCount == 0) { playQueue(ts, 0, "Queue"); return }
        val a = api()
        exo.addMediaItems(ts.map { PlayerHub.trackItem(a, it) })
        loadRanks(ts.map { it.id })
    }

    fun removeAt(i: Int) { if (i in 0 until exo.mediaItemCount) exo.removeMediaItem(i) }
    fun moveItem(from: Int, to: Int) { if (from in 0 until exo.mediaItemCount && to in 0 until exo.mediaItemCount) exo.moveMediaItem(from, to) }
    fun jumpTo(i: Int) { if (i in 0 until exo.mediaItemCount) { exo.seekTo(i, 0); exo.play() } }

    /** Plays only the given parts of a song, one after the other (to hear an edit before saving it). */
    fun previewRanges(track: Track, ranges: List<Pair<Double, Double>>, endS: Double) {
        if (ranges.isEmpty()) return
        val a = api()
        previewing = true
        source = "Trim preview"
        val items = ranges.map { (s, e) ->
            val clip = androidx.media3.common.MediaItem.ClippingConfiguration.Builder()
                .setStartPositionMs((s * 1000).toLong())
                .also { if (e < endS - 0.05) it.setEndPositionMs((e * 1000).toLong()) }
                .build()
            PlayerHub.trackItem(a, track).buildUpon().setClippingConfiguration(clip).build()
        }
        exo.setMediaItems(items, 0, 0)
        exo.prepare()
        exo.play()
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
}
