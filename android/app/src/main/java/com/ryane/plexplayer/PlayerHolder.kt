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
/** The last 150 playback events (why it paused, errors, stalls), kept on the phone so a mysterious pause can be explained. */
object PlayLog {
    private const val KEY = "playlog"
    private val fmt = java.text.SimpleDateFormat("MMM d HH:mm:ss", java.util.Locale.US)
    fun add(ctx: Context, msg: String) {
        val sp = ctx.getSharedPreferences("pmp_state", Context.MODE_PRIVATE)
        val lines = (sp.getString(KEY, "") ?: "").split('\n').filter { it.isNotEmpty() }.takeLast(149)
        sp.edit().putString(KEY, (lines + "${fmt.format(java.util.Date())}  $msg").joinToString("\n")).apply()
    }
    fun text(ctx: Context): String = ctx.getSharedPreferences("pmp_state", Context.MODE_PRIVATE).getString(KEY, "") ?: ""
    fun clear(ctx: Context) { ctx.getSharedPreferences("pmp_state", Context.MODE_PRIVATE).edit().remove(KEY).apply() }
}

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
    /** Emoji rankings for albums and artists, keyed "album:ID" or "artist:ID". */
    val groupRanks: SnapshotStateMap<String, RankInfo> = mutableStateMapOf()
    val liked: SnapshotStateMap<String, Boolean> = mutableStateMapOf()

    val current: Track? get() = queue.getOrNull(index)

    private var startedAt: String = Instant.now().toString()
    private var errorItem: String? = null
    private var errorRetried = false
    private var errorSkips = 0
    /** How far past a damaged spot in a file to jump on each try in the same play of a song, before giving up on it. */
    private val damagedJumps = longArrayOf(2_000, 5_000, 15_000)
    private var errorJumps = 0
    /** Songs already marked broken this session, so each is sent once. */
    private val autoFlagged = mutableSetOf<String>()
    /** Set when the app itself moves past a song that will not load, so it is not recorded as you skipping it. */
    private var forcedSkip = false

    // If the next song sits in "loading" for too long, try again, and after a while move on, instead of leaving it looking paused.
    private val stallRetry = Runnable {
        if (exo.playbackState == Player.STATE_BUFFERING && exo.playWhenReady) {
            PlayLog.add(ctx, "stuck loading for 15s: trying again")
            exo.prepare(); exo.play()
            handler.postDelayed(stallSkip, 20_000)
        }
    }
    private val stallSkip = Runnable {
        if (exo.playbackState == Player.STATE_BUFFERING && exo.playWhenReady && exo.hasNextMediaItem()) {
            PlayLog.add(ctx, "still stuck after 35s: skipping to the next song")
            forcedSkip = true
            exo.seekToNextMediaItem(); exo.prepare(); exo.play()
        }
    }

    // Waiting with "play" still on keeps the phone awake, so every wait has an end: pause, and you press play to go again.
    private val stallStop = Runnable {
        PlayLog.add(ctx, "still loading after a minute: pausing to save battery")
        exo.pause()
    }
    private val heldStop = Runnable {
        PlayLog.add(ctx, "another app has had the audio for 10 minutes: pausing to save battery")
        exo.pause()
    }
    // Another app (a game, a video) took the audio for good, which pauses Prex. If the Settings switch is on, start again by
    // itself shortly after, unless a phone call is going on or it already did so a few seconds ago (two apps fighting).
    private var lastAutoResume = 0L
    private val resumeAfterFocusLoss = Runnable {
        val am = ctx.getSystemService(Context.AUDIO_SERVICE) as android.media.AudioManager
        val now = System.currentTimeMillis()
        if (!exo.playWhenReady && prefs.keepPlayingOverOthers && !previewing &&
            am.mode == android.media.AudioManager.MODE_NORMAL && now - lastAutoResume > 5_000) {
            lastAutoResume = now
            PlayLog.add(ctx, "audio was taken by another app: starting again by itself")
            exo.play()
        }
    }
    private var loadingWatched = false
    private var heldWatched = false

    /** Starts or cancels the timers above. Each runs from when the wait began, even if the app skips a song meanwhile. */
    private fun watchWaits() {
        val held = exo.playWhenReady && exo.playbackSuppressionReason != Player.PLAYBACK_SUPPRESSION_REASON_NONE
        val loading = exo.playWhenReady && !held && exo.playbackState == Player.STATE_BUFFERING
        if (loading != loadingWatched) {
            loadingWatched = loading
            if (loading) {
                handler.postDelayed(stallRetry, 15_000)
                handler.postDelayed(stallStop, 60_000)
            } else {
                handler.removeCallbacks(stallRetry); handler.removeCallbacks(stallSkip); handler.removeCallbacks(stallStop)
            }
        }
        if (held != heldWatched) {
            heldWatched = held
            if (held) handler.postDelayed(heldStop, 600_000) else handler.removeCallbacks(heldStop)
        }
    }

    private fun api() = ApiProvider.get(ctx)

    // What was playing is kept on the phone and restored on the next start. It is written only when the queue changes, the
    // song changes or playback pauses, plus once a minute while playing, so it costs almost no battery.
    private val statePrefs = ctx.getSharedPreferences("pmp_state", Context.MODE_PRIVATE)
    private val stateJson = kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
    private val handler = android.os.Handler(android.os.Looper.getMainLooper())
    private val saver = object : Runnable {
        override fun run() { saveProgress(); if (exo.isPlaying) handler.postDelayed(this, 60_000) }
    }

    private fun saveQueue() {
        if (previewing || queue.isEmpty()) return
        runCatching {
            statePrefs.edit()
                .putString("queue", stateJson.encodeToString(kotlinx.serialization.builtins.ListSerializer(Track.serializer()), queue))
                .putString("source", source).apply()
        }
    }

    fun saveProgress() {
        if (previewing || exo.mediaItemCount == 0) return
        statePrefs.edit().putInt("index", exo.currentMediaItemIndex).putLong("pos", exo.currentPosition).apply()
    }

    /** Puts the last queue back, paused and not loaded, so nothing is downloaded until you press play. */
    private fun restore() {
        runCatching {
            val s = statePrefs.getString("queue", null) ?: return
            val tracks = stateJson.decodeFromString(kotlinx.serialization.builtins.ListSerializer(Track.serializer()), s)
            if (tracks.isEmpty()) return
            val idx = statePrefs.getInt("index", 0).coerceIn(0, tracks.size - 1)
            val pos = statePrefs.getLong("pos", 0L).coerceAtLeast(0)
            source = statePrefs.getString("source", "") ?: ""
            val a = api()
            exo.setMediaItems(tracks.map { PlayerHub.trackItem(a, it) }, idx, pos)
            queue = tracks
            index = idx
            positionMs = pos
            durationMs = (tracks[idx].duration_s * 1000).toLong()
        }
    }

    private fun syncQueue() {
        val n = exo.mediaItemCount
        val items = (0 until n).map { exo.getMediaItemAt(it) }
        if (items.map { it.mediaId } != queue.map { it.id }) {
            queue = items.map { PlayerHub.trackOf(it) }
            saveQueue()
        }
        index = exo.currentMediaItemIndex
    }

    init {
        syncQueue()
        if (exo.mediaItemCount == 0) restore()
        isPlaying = exo.isPlaying
        exo.addListener(object : Player.Listener {
            override fun onIsPlayingChanged(isPlaying: Boolean) {
                this@PlayerHolder.isPlaying = isPlaying
                handler.removeCallbacks(saver)
                if (isPlaying) handler.postDelayed(saver, 60_000) else saveProgress()
                PlayerWidget.update(ctx)
            }

            override fun onPlayWhenReadyChanged(playWhenReady: Boolean, reason: Int) {
                val why = when (reason) {
                    Player.PLAY_WHEN_READY_CHANGE_REASON_USER_REQUEST -> "you or a button"
                    Player.PLAY_WHEN_READY_CHANGE_REASON_AUDIO_FOCUS_LOSS -> "another app took the audio"
                    Player.PLAY_WHEN_READY_CHANGE_REASON_AUDIO_BECOMING_NOISY -> "headphones or Bluetooth disconnected"
                    Player.PLAY_WHEN_READY_CHANGE_REASON_REMOTE -> "a remote control (car, watch, headset)"
                    Player.PLAY_WHEN_READY_CHANGE_REASON_END_OF_MEDIA_ITEM -> "end of the song"
                    else -> "reason $reason"
                }
                PlayLog.add(ctx, (if (playWhenReady) "play" else "PAUSE") + " requested by: $why")
                if (!playWhenReady && reason == Player.PLAY_WHEN_READY_CHANGE_REASON_END_OF_MEDIA_ITEM) exo.play()
                handler.removeCallbacks(resumeAfterFocusLoss)
                if (!playWhenReady && reason == Player.PLAY_WHEN_READY_CHANGE_REASON_AUDIO_FOCUS_LOSS && prefs.keepPlayingOverOthers)
                    handler.postDelayed(resumeAfterFocusLoss, 2_000)
                watchWaits()
            }

            override fun onPlaybackSuppressionReasonChanged(reason: Int) {
                PlayLog.add(ctx, "playback held back, reason $reason" + if (reason == 1) " (audio focus is held by another app)" else "")
                watchWaits()
            }

            override fun onTimelineChanged(timeline: androidx.media3.common.Timeline, reason: Int) { syncQueue() }

            override fun onMediaItemTransition(item: MediaItem?, reason: Int) {
                PlayLog.add(ctx, "next song started (" + (if (reason == Player.MEDIA_ITEM_TRANSITION_REASON_AUTO) "automatic" else "reason $reason") + "): " + (item?.mediaMetadata?.title ?: "?"))
                // every new play of a song gets its own retry and jumps (before, a song that failed once was dropped at once the next time)
                errorItem = null; errorRetried = false; errorJumps = 0
                syncQueue()
                extendRadio()
                saveProgress()
                PlayerWidget.update(ctx)
                durationMs = exo.duration.coerceAtLeast(0)
                startedAt = Instant.now().toString()
                current?.takeIf { !previewing }?.let { t ->
                    recent = (listOf(t) + recent.filter { it.id != t.id }).take(20)
                    prefs.recent = recent
                    loadRanks(listOf(t.id))
                }
            }

            override fun onPlayerError(error: androidx.media3.common.PlaybackException) {
                PlayLog.add(ctx, "ERROR ${error.errorCodeName}: ${error.cause?.message ?: error.message}")
                // A song that will not load (bad file, an old Plex id after a move, Plex waking up) must not stop the queue:
                // try it once more, then log the error and go on to the next song.
                val i = exo.currentMediaItemIndex
                val t = queue.getOrNull(i)
                if (errorItem != t?.id) { errorItem = t?.id; errorRetried = false; errorJumps = 0 }
                // A damaged spot inside the file (stray bytes, a tag in the middle, two files joined): the song played
                // fine up to here, so jump a little past the spot and keep going instead of leaving the song.
                val pos = exo.currentPosition
                val dur = exo.duration.takeIf { it > 0 } ?: ((t?.duration_s ?: 0.0) * 1000).toLong()
                if (error.errorCode == androidx.media3.common.PlaybackException.ERROR_CODE_PARSING_CONTAINER_MALFORMED &&
                    pos > 1_000 && errorJumps < damagedJumps.size) {
                    val target = pos + damagedJumps[errorJumps]
                    if (dur <= 0 || target < dur - 3_000) {
                        errorJumps++
                        PlayLog.add(ctx, "damaged spot in the file at ${pos / 1000}s: jumping ahead to ${target / 1000}s")
                        if (t != null && !previewing && autoFlagged.add(t.id)) {
                            PlayLog.add(ctx, "marked as broken file: ${t.title}")
                            scope.launch(Dispatchers.IO) { runCatching { api().autoFlagBroken(t.id) } }
                        }
                        exo.seekTo(i, target); exo.prepare(); exo.play()
                        return
                    }
                }
                if (!errorRetried) {
                    errorRetried = true
                    exo.prepare(); exo.play()
                    return
                }
                if (t != null && !previewing) {
                    val started = startedAt
                    scope.launch(Dispatchers.IO) { runCatching { api().postPlay(UUID.randomUUID().toString(), t, started, 0.0, false, errored = true) } }
                }
                errorSkips++
                if (errorSkips <= 8 && exo.hasNextMediaItem()) {
                    forcedSkip = true
                    exo.seekToNextMediaItem(); exo.prepare(); exo.play()
                }
            }

            override fun onPlaybackStateChanged(state: Int) {
                PlayLog.add(ctx, "state " + when (state) { Player.STATE_IDLE -> "idle"; Player.STATE_BUFFERING -> "loading"; Player.STATE_READY -> "ready"; else -> "ended" })
                watchWaits()
                if (state == Player.STATE_READY) errorSkips = 0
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
                if (forcedSkip) { forcedSkip = false; return }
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
        if (aiId != null) aiTell(AiUpdateBody(track_id = t.id, kind = if (finished) "finish" else "skip"))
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
    fun updateTrack(nt: Track, oldId: String = nt.id) {
        queue = queue.map { if (it.id == oldId) nt else it }
        saveQueue()
        if (previewing) return
        val a = api()
        for (i in 0 until exo.mediaItemCount) {
            if (i != exo.currentMediaItemIndex && exo.getMediaItemAt(i).mediaId == oldId) exo.replaceMediaItem(i, PlayerHub.trackItem(a, nt))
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

    /** Radio: the seed (kind = track, album or artist). More songs are added as the queue runs low. */
    private var radioSeed: Pair<String, String>? = null
    private var radioBusy = false

    suspend fun startRadio(kind: String, id: String) {
        val r = api().radio(kind, id, 60)
        playQueue(r.tracks, 0, r.title)
        radioSeed = kind to id
    }

    /** AI search radio ("Logic and friends"). The server keeps the recipe; aiCard is what the recipe card shows. */
    var aiId by mutableStateOf<String?>(null)
    var aiCard by mutableStateOf<AiCard?>(null)
    var aiNote by mutableStateOf<String?>(null)

    /** Starts it and plays it. When the model is offline the server may send the named artist's radio, or nothing. */
    suspend fun startAiRadio(text: String): AiRadioResp {
        val r = api().aiRadio(text, 60)
        val fb = r.fallback
        if (fb != null && r.tracks.isNotEmpty()) {
            playQueue(r.tracks, 0, r.title)
            radioSeed = fb.kind to fb.id
        } else if (r.id != null && r.tracks.isNotEmpty()) {
            playQueue(r.tracks, 0, r.title)
            useAi(r)
        }
        return r
    }

    /** For a spoken search in Android Auto: the playback service sets the songs itself; this keeps the radio going. */
    fun useAi(r: AiRadioResp) {
        val id = r.id ?: return
        radioSeed = "ai" to id
        aiId = id; aiCard = r.card; aiNote = null
        source = r.title
    }

    fun useFallbackRadio(kind: String, id: String, title: String) { radioSeed = kind to id; source = title }

    private fun aiTell(body: AiUpdateBody) {
        val id = aiId ?: return
        scope.launch(Dispatchers.IO) {
            runCatching { api().aiUpdate(id, body) }.onSuccess { r ->
                scope.launch { if (aiId == id) { aiCard = r.card ?: aiCard; if (r.note != null) aiNote = r.note } }
            }
        }
    }

    /** Recipe card: move a share or pick a preset. Applies to the next songs added. */
    fun aiChange(preset: String? = null, shares: Map<String, Double>? = null) = aiTell(AiUpdateBody(preset = preset, shares = shares))

    suspend fun saveAiRadio(): AiSaveResp {
        val id = aiId ?: error("no AI radio is playing")
        return api().aiSaveRadio(id, queue.map { it.id })
    }

    private fun extendRadio() {
        val seed = radioSeed ?: return
        if (radioBusy || queue.size - index > 6) return
        radioBusy = true
        scope.launch {
            if (seed.first == "ai") {
                runCatching { api().aiNext(seed.second, 40, queue.map { it.id }) }
                    .onSuccess { r -> if (radioSeed == seed) { if (r.tracks.isNotEmpty()) addToQueue(r.tracks); if (r.card != null) aiCard = r.card } }
            } else {
                runCatching { api().radio(seed.first, seed.second, 40, queue.map { it.id }) }
                    .onSuccess { r -> if (radioSeed == seed && r.tracks.isNotEmpty()) addToQueue(r.tracks) }
            }
            radioBusy = false
        }
    }

    fun playQueue(tracks: List<Track>, start: Int, from: String) {
        if (tracks.isEmpty()) return
        radioSeed = null
        aiId = null; aiCard = null; aiNote = null
        previewing = false
        val a = api()
        source = from
        exo.setMediaItems(tracks.map { PlayerHub.trackItem(a, it) }, start, 0)
        exo.prepare()
        exo.play()
        queue = tracks
        index = start
        saveQueue()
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
    fun jumpTo(i: Int) { if (i in 0 until exo.mediaItemCount) { exo.seekTo(i, 0); if (exo.playbackState == Player.STATE_IDLE) exo.prepare(); exo.play() } }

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

    fun toggle() {
        if (exo.isPlaying) exo.pause()
        else { if (exo.playbackState == Player.STATE_IDLE) exo.prepare(); exo.play() }
    }
    fun next() { exo.seekToNextMediaItem() }
    fun previous() { exo.seekToPreviousMediaItem() }
    fun seekTo(ms: Long) { exo.seekTo(ms) }
    fun tick() { positionMs = exo.currentPosition; if (durationMs <= 0) durationMs = exo.duration.coerceAtLeast(0) }

    fun loadGroupRanks(kind: String, ids: List<String>) {
        val need = ids.filter { "$kind:$it" !in groupRanks }
        if (need.isEmpty()) return
        scope.launch(Dispatchers.IO) {
            runCatching {
                val r = api().groupRanks(kind, need)
                scope.launch { groupRanks.putAll(r.mapKeys { "$kind:${it.key}" }) }
            }
        }
    }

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
        ranks[t.id] = ranks[t.id]?.copy(manual = manual) ?: RankInfo("neutral", "", 0, manual)
        if (like && aiId != null) aiTell(AiUpdateBody(track_id = t.id, kind = "heart"))
        scope.launch(Dispatchers.IO) {
            runCatching {
                api().feedback(t.id, like, never)
                val r = api().ranks(listOf(t.id))
                scope.launch { ranks.putAll(r) }
            }
        }
    }
}
