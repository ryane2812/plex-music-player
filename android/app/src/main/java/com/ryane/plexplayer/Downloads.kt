package com.ryane.plexplayer

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.currentCoroutineContext
import kotlinx.coroutines.ensureActive
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.Request
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.TimeUnit

/** One thing you asked to keep: an album, playlist, artist, the Daily Mix, or the loose "songs" pile. */
@Serializable
data class DlGroup(val key: String, val title: String, val tracks: List<Track> = emptyList())

@Serializable
data class DlIndex(val groups: List<DlGroup> = emptyList(), val wifiOnly: Boolean = true, val autoMix: Boolean = false)

/**
 * Songs kept on the phone. Files live in the app's private storage, so removing the app removes them.
 * The player swaps in the local file whenever there is one (see PlayerHub), so downloaded songs never use the network.
 */
object Downloads {
    const val SONGS = "songs"
    const val AUTO_MIX = "mix"
    private const val WORK = "prex-download"
    private const val MIN_FREE = 500L * 1024 * 1024

    private lateinit var app: Context
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }
    private val running = Mutex()

    var index by mutableStateOf(DlIndex())
        private set
    /** Ids of the songs whose file is on the phone. */
    var have by mutableStateOf<Set<String>>(emptySet())
        private set
    var status by mutableStateOf("")
        private set

    private val root get() = File(app.filesDir, "offline")
    private val audioDir get() = File(root, "audio").apply { mkdirs() }
    private val artDir get() = File(root, "art").apply { mkdirs() }
    private val indexFile get() = File(root.apply { mkdirs() }, "index.json")

    fun init(ctx: Context) {
        app = ctx.applicationContext
        index = runCatching { json.decodeFromString(DlIndex.serializer(), indexFile.readText()) }.getOrDefault(DlIndex())
        audioDir.listFiles()?.filter { it.name.endsWith(".part") }?.forEach { it.delete() }
        have = audioDir.listFiles()?.map { it.name }?.toSet() ?: emptySet()
        val every = PeriodicWorkRequestBuilder<DownloadWorker>(1, TimeUnit.HOURS).setConstraints(online()).build()
        WorkManager.getInstance(app).enqueueUniquePeriodicWork("prex-sync", ExistingPeriodicWorkPolicy.KEEP, every)
    }

    private fun online() = Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED).build()

    /** Starts (or queues up) a download run. */
    fun kick() {
        val req = OneTimeWorkRequestBuilder<DownloadWorker>().setConstraints(online())
            .setBackoffCriteria(BackoffPolicy.LINEAR, 30, TimeUnit.SECONDS).build()
        val policy = if (running.isLocked) ExistingWorkPolicy.APPEND_OR_REPLACE else ExistingWorkPolicy.REPLACE
        WorkManager.getInstance(app).enqueueUniqueWork(WORK, policy, req)
    }

    fun file(id: String): File? = File(audioDir, id).takeIf { id in have && it.isFile }

    fun artFile(thumb: String?): File? =
        if (thumb.isNullOrBlank()) null else File(artDir, sha1(thumb)).takeIf { it.isFile }

    fun group(key: String): DlGroup? = index.groups.firstOrNull { it.key == key }

    /** Every song you asked to keep, once each. */
    fun wanted(): List<Track> = index.groups.flatMap { it.tracks }.distinctBy { it.id }

    fun missing(): Int = wanted().count { it.id !in have }

    /** The songs of a group that are already on the phone, ready to play with no connection. */
    fun ready(g: DlGroup): List<Track> = g.tracks.filter { it.id in have }

    fun bytes(): Long = audioDir.listFiles()?.sumOf { it.length() } ?: 0L
    fun freeBytes(): Long = app.filesDir.usableSpace

    @Synchronized
    private fun change(f: (DlIndex) -> DlIndex) {
        index = f(index)
        runCatching {
            val tmp = File(indexFile.parentFile, "index.tmp")
            tmp.writeText(json.encodeToString(DlIndex.serializer(), index))
            tmp.renameTo(indexFile)
        }
    }

    private fun put(i: DlIndex, g: DlGroup): DlIndex =
        i.copy(groups = if (i.groups.any { it.key == g.key }) i.groups.map { if (it.key == g.key) g else it } else i.groups + g)

    fun add(key: String, title: String, tracks: List<Track>) {
        if (tracks.isEmpty()) return
        change { put(it, DlGroup(key, title, tracks)) }
        kick()
    }

    fun addSong(t: Track) {
        change { put(it, DlGroup(SONGS, "Songs", (group(SONGS)?.tracks ?: emptyList()).filter { s -> s.id != t.id } + t)) }
        kick()
    }

    fun remove(key: String) {
        change { i -> i.copy(groups = i.groups.filter { it.key != key }, autoMix = i.autoMix && key != AUTO_MIX) }
        clean()
    }

    fun removeSong(id: String) {
        change { i ->
            i.copy(groups = i.groups.map { if (it.key == SONGS) it.copy(tracks = it.tracks.filter { t -> t.id != id }) else it }
                .filter { it.tracks.isNotEmpty() })
        }
        clean()
    }

    /** The song was deleted from the library: drop it everywhere. */
    fun forget(id: String) {
        change { i -> i.copy(groups = i.groups.map { it.copy(tracks = it.tracks.filter { t -> t.id != id }) }.filter { it.tracks.isNotEmpty() }) }
        clean()
    }

    /** The file changed on the server (trimmed, or a trim undone): fetch it again. */
    fun invalidate(id: String) {
        if (id !in have) return
        File(audioDir, id).delete()
        have = have - id
        kick()
    }

    fun removeAll() {
        change { it.copy(groups = emptyList(), autoMix = false) }
        clean()
        status = ""
    }

    fun setWifiOnly(v: Boolean) { change { it.copy(wifiOnly = v) }; kick() }

    fun setAutoMix(v: Boolean) {
        change { it.copy(autoMix = v) }
        if (v) kick() else remove(AUTO_MIX)
    }

    /** Deletes files that nothing asks for any more. */
    private fun clean() {
        val keep = wanted()
        val ids = keep.map { it.id }.toSet()
        audioDir.listFiles()?.filter { !it.name.endsWith(".part") && it.name !in ids }?.forEach { it.delete() }
        have = have.filter { it in ids }.toSet()
        val art = keep.mapNotNull { it.thumb }.map { sha1(it) }.toSet()
        artDir.listFiles()?.filter { it.name !in art }?.forEach { it.delete() }
    }

    private fun onWifi(): Boolean {
        // Looks at the real networks, not the Tailscale tunnel on top of them, which can report itself as metered.
        val cm = app.getSystemService(Context.CONNECTIVITY_SERVICE) as ConnectivityManager
        @Suppress("DEPRECATION")
        return cm.allNetworks.any { n ->
            val c = cm.getNetworkCapabilities(n) ?: return@any false
            !c.hasTransport(NetworkCapabilities.TRANSPORT_VPN) && c.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                (c.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || c.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET))
        }
    }

    /** Sends waiting plays, follows playlist changes and downloads what is missing. False means try again later. */
    suspend fun run(): Boolean = withContext(Dispatchers.IO) {
        if (!running.tryLock()) return@withContext true
        try {
            val api = ApiProvider.get(app)
            if (api.base.isBlank()) return@withContext true
            Outbox.flush(api)
            if (index.groups.isEmpty() && !index.autoMix) { status = ""; return@withContext true }
            if (index.wifiOnly && !onWifi()) {
                status = if (missing() > 0) "Waiting for Wi-Fi" else ""
                return@withContext missing() == 0 && !index.autoMix
            }
            follow(api)
            val tried = HashSet<String>()
            var failures = 0
            var failedInARow = 0
            while (true) {
                currentCoroutineContext().ensureActive()
                val todo = wanted().filter { it.id !in have && it.id !in tried }
                val t = todo.firstOrNull() ?: break
                if (freeBytes() < MIN_FREE) { status = "Stopped: the phone is almost full"; return@withContext true }
                if (index.wifiOnly && !onWifi()) { status = "Waiting for Wi-Fi"; return@withContext false }
                status = "Downloading ${t.title} (${todo.size} left)"
                tried += t.id
                if (fetch(api, t)) failedInARow = 0 else { failures++; failedInARow++ }
                if (failedInARow >= 3) { status = "Cannot reach the server, will try again"; return@withContext false }
            }
            clean()
            status = if (failures > 0) "$failures songs could not be downloaded, will try again" else ""
            failures == 0
        } finally {
            running.unlock()
        }
    }

    /** Playlists, albums, artists and the Daily Mix change: update what each group should hold. */
    private suspend fun follow(api: Api) {
        if (index.autoMix && group(AUTO_MIX) == null) change { put(it, DlGroup(AUTO_MIX, "Daily Mix")) }
        for (g in index.groups) {
            val id = g.key.substringAfter(':')
            val fresh = runCatching {
                when {
                    g.key == AUTO_MIX -> api.mixLatest().mix?.tracks
                    g.key.startsWith("album:") -> api.albumTracks(id)
                    g.key.startsWith("playlist:") -> api.playlistTracks(id)
                    g.key.startsWith("artist:") -> api.artistAlbums(id).flatMap { api.albumTracks(it.id) }
                    else -> null
                }
            }.getOrNull()
            // an empty or failed answer keeps what is there; a group removed meanwhile stays removed
            if (!fresh.isNullOrEmpty() && fresh != g.tracks) change { i -> i.copy(groups = i.groups.map { if (it.key == g.key) it.copy(tracks = fresh) else it }) }
        }
    }

    private suspend fun fetch(api: Api, t: Track): Boolean {
        val part = File(audioDir, t.id + ".part")
        val ctx = currentCoroutineContext()
        val ok = runCatching {
            api.client.newCall(Request.Builder().url(api.streamUrl(t.id)).build()).execute().use { r ->
                val body = r.body
                if (!r.isSuccessful || body == null) return@use false
                val size = body.contentLength()
                part.outputStream().use { out ->
                    val buf = ByteArray(64 * 1024)
                    val input = body.byteStream()
                    while (true) {
                        ctx.ensureActive()
                        val n = input.read(buf)
                        if (n < 0) break
                        out.write(buf, 0, n)
                    }
                }
                part.length() > 0L && (size < 0 || part.length() == size) && part.renameTo(File(audioDir, t.id))
            }
        }.getOrDefault(false)
        ctx.ensureActive()
        if (!ok) { part.delete(); return false }
        have = have + t.id
        saveArt(api, t.thumb)
        return true
    }

    private fun saveArt(api: Api, thumb: String?) {
        if (thumb.isNullOrBlank() || artFile(thumb) != null) return
        val url = PlayerHub.artUrlWithKey(api, thumb, 800)?.toString() ?: return
        val tmp = File(artDir, sha1(thumb) + ".tmp")
        runCatching {
            api.client.newCall(Request.Builder().url(url).build()).execute().use { r ->
                val body = r.body
                if (r.isSuccessful && body != null) {
                    tmp.outputStream().use { body.byteStream().copyTo(it) }
                    tmp.renameTo(File(artDir, sha1(thumb)))
                }
            }
        }
        tmp.delete()
    }

    private fun sha1(s: String): String =
        MessageDigest.getInstance("SHA-1").digest(s.toByteArray()).joinToString("") { "%02x".format(it) }
}

/** Runs the downloads even when the app is closed. Android restarts it if it is cut off part way. */
class DownloadWorker(ctx: Context, params: WorkerParameters) : CoroutineWorker(ctx, params) {
    override suspend fun doWork(): Result = if (Downloads.run()) Result.success() else Result.retry()
}
