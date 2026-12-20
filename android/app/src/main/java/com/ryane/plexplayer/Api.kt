package com.ryane.plexplayer

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.JsonArray
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.net.URLEncoder

@Serializable
data class Artist(val id: String, val name: String, val thumb: String? = null)

@Serializable
data class Album(
    val id: String,
    val title: String,
    val artist: String? = null,
    val artist_id: String? = null,
    val year: Int? = null,
    val thumb: String? = null,
    /** How many songs of it are in the library. */
    val tracks: Int? = null,
)

/** Where the artist page splits singles, EPs and albums (set in Settings, stored on the server). */
@Serializable
data class ReleaseRules(val single_max: Int = 3, val ep_max: Int = 6, val ep_title: Boolean = true)

@Serializable
data class Track(
    val id: String,
    val title: String,
    val artist: String? = null,
    val artist_id: String? = null,
    val album: String? = null,
    val album_id: String? = null,
    val number: Int? = null,
    val duration_s: Double = 0.0,
    val thumb: String? = null,
)

/** A playlist "saved for the day" on the server; it is gone after midnight. */
@Serializable
data class DayList(val title: String, val tracks: List<Track> = emptyList())

@Serializable
data class Playlist(val id: String, val title: String, val count: Int = 0, val thumb: String? = null)

@Serializable
data class SearchResult(
    val artists: List<Artist> = emptyList(),
    val albums: List<Album> = emptyList(),
    val tracks: List<Track> = emptyList(),
)

@Serializable
data class RankInfo(val tier: String, val emoji: String, val plays: Int, val manual: String? = null, val explicit: Int = 0)

@Serializable
data class PlexStatus(
    val connected: Boolean = false,
    val server: String = "",
    val library: String = "",
    val artists: Int = 0,
    val albums: Int = 0,
    val tracks: Int = 0,
)

/** Talks to the backend container (see /backend). */
class Api(val base: String, val key: String) {
    val client: OkHttpClient = OkHttpClient.Builder()
        .readTimeout(180, java.util.concurrent.TimeUnit.SECONDS)  // the cleanup scan reads the whole library
        .build()
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }
    /** Nulls fall back to the field's default instead of failing (used where one bad value must not lose the rest). */
    private val lenient = Json { ignoreUnknownKeys = true; coerceInputValues = true; isLenient = true }
    private val jsonType = "application/json".toMediaType()

    private fun url(path: String) = base.trimEnd('/') + path

    private suspend fun call(method: String, path: String, body: String? = null): String =
        withContext(Dispatchers.IO) {
            val b = Request.Builder().url(url(path)).header("X-API-Key", key)
            when (method) {
                "GET" -> b.get()
                "DELETE" -> b.delete()
                else -> b.method(method, (body ?: "{}").toRequestBody(jsonType))
            }
            client.newCall(b.build()).execute().use { r ->
                if (!r.isSuccessful) error("HTTP ${r.code}")
                r.body!!.string()
            }
        }

    /** Sends one waiting item and returns the HTTP status; throws when the server cannot be reached. */
    suspend fun send(item: Outbox.Item): Int = withContext(Dispatchers.IO) {
        val b = Request.Builder().url(url(item.path)).header("X-API-Key", key)
        if (item.method == "DELETE") b.delete() else b.method(item.method, (item.body ?: "{}").toRequestBody(jsonType))
        client.newCall(b.build()).execute().use { it.code }
    }

    /** Saved on the phone first, so it still reaches the server if there is no connection now. */
    private suspend fun record(method: String, path: String, body: String? = null) {
        Outbox.add(Outbox.Item(method, path, body))
        Outbox.flush(this)
    }

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")

    suspend fun health(): Boolean = runCatching { call("GET", "/health"); true }.getOrDefault(false)

    suspend fun status(): PlexStatus = json.decodeFromString(call("GET", "/plex/status"))

    /** Big lists are kept in memory and on disk, so they show instantly and refresh quietly behind. */
    suspend fun artists(): List<Artist> = cachedList("artists", ListSerializer(Artist.serializer())) {
        pagedAll("/library/artists") { json.decodeFromString(it) }
    }

    suspend fun albums(): List<Album> = cachedList("albums", ListSerializer(Album.serializer())) {
        pagedAll("/library/albums") { json.decodeFromString(it) }
    }

    private suspend fun <T> cachedList(
        name: String, ser: kotlinx.serialization.KSerializer<List<T>>, fetch: suspend () -> List<T>,
    ): List<T> {
        val memKey = "$base|$name"
        @Suppress("UNCHECKED_CAST")
        (mem[memKey] as? List<T>)?.let { return it }
        val file = DiskCache.dir?.let { java.io.File(it, "$name-${base.hashCode()}.json") }
        val fromDisk = withContext(Dispatchers.IO) {
            runCatching { file?.takeIf { it.exists() }?.let { json.decodeFromString(ser, it.readText()) } }.getOrNull()
        }
        suspend fun refresh(): List<T> {
            val fresh = fetch()
            mem[memKey] = fresh
            withContext(Dispatchers.IO) { runCatching { file?.writeText(json.encodeToString(ser, fresh)) } }
            return fresh
        }
        if (fromDisk != null) {
            mem[memKey] = fromDisk
            kotlinx.coroutines.CoroutineScope(Dispatchers.IO).launch { runCatching { refresh() } }
            return fromDisk
        }
        return refresh()
    }

    suspend fun randomTracks(limit: Int = 300): List<Track> =
        json.decodeFromString(call("GET", "/library/random?limit=$limit"))
    suspend fun tracksPage(offset: Int, limit: Int = 200): List<Track> =
        json.decodeFromString(call("GET", "/library/tracks?offset=$offset&limit=$limit"))

    private suspend fun <T> pagedAll(path: String, parse: (String) -> List<T>): List<T> {
        val all = mutableListOf<T>()
        var offset = 0
        while (true) {
            val page = parse(call("GET", "$path?offset=$offset&limit=500"))
            all += page
            if (page.size < 500) break
            offset += 500
        }
        return all
    }

    suspend fun credits(id: String): Credits = json.decodeFromString(call("GET", "/credits/artist/$id"))
    suspend fun artistAlbums(id: String): List<Album> = json.decodeFromString(call("GET", "/library/artists/$id/albums"))
    /** Artist Shuffle: all their songs, including features and shared albums, already in random order. */
    suspend fun artistShuffle(id: String): List<Track> = json.decodeFromString<RadioResp>(call("GET", "/library/artists/$id/shuffle")).tracks
    suspend fun albumTracks(id: String): List<Track> = json.decodeFromString(call("GET", "/library/albums/$id/tracks"))
    suspend fun playlists(): List<Playlist> = json.decodeFromString(call("GET", "/library/playlists"))
    suspend fun playlistTracks(id: String): List<Track> = json.decodeFromString(call("GET", "/library/playlists/$id/tracks"))
    suspend fun recentAlbums(): List<Album> = json.decodeFromString(call("GET", "/library/recent-albums"))
    suspend fun search(q: String): SearchResult = json.decodeFromString(call("GET", "/library/search?q=${enc(q)}"))

    suspend fun ranks(ids: List<String>): Map<String, RankInfo> {
        if (ids.isEmpty()) return emptyMap()
        val body = json.encodeToString(ListSerializer(String.serializer()), ids)
        return json.decodeFromString(
            MapSerializer(String.serializer(), RankInfo.serializer()),
            call("POST", "/rank/batch", "{\"ids\":$body}"),
        )
    }

    /** The emoji ranking for albums or artists ("album" or "artist"), worked out from their songs' plays. */
    suspend fun groupRanks(kind: String, ids: List<String>): Map<String, RankInfo> {
        if (ids.isEmpty()) return emptyMap()
        val out = HashMap<String, RankInfo>()
        for (chunk in ids.chunked(500)) {
            val body = json.encodeToString(ListSerializer(String.serializer()), chunk)
            out.putAll(json.decodeFromString(
                MapSerializer(String.serializer(), RankInfo.serializer()),
                call("POST", "/rank/groups", "{\"kind\":\"$kind\",\"ids\":$body}"),
            ))
        }
        return out
    }

    /** Remove the old Plex entries that moved files leave behind. Returns how many were removed. */
    suspend fun purgeOld(): Int = Regex("\"removed\"\\s*:\\s*(\\d+)").find(call("POST", "/rename/purge_old", "{}"))?.groupValues?.get(1)?.toInt() ?: 0

    suspend fun feedback(trackId: String, like: Boolean, never: Boolean) {
        record("PUT", "/feedback/$trackId", "{\"really_like\":$like,\"never_play\":$never}")
    }

    suspend fun postPlay(
        clientId: String, track: Track, startedAt: String,
        listenedS: Double, finished: Boolean, errored: Boolean = false,
    ) {
        val reason = if (errored) "error" else if (finished) "finished" else "skipped"
        val body = """{"client_id":"$clientId","track_id":"${track.id}","album_id":${q(track.album_id)},
            |"artist_id":${q(track.artist_id)},"started_at":"$startedAt","listened_s":$listenedS,
            |"length_s":${track.duration_s},"end_reason":"$reason","context":"user_collection","source":"phone"}"""
            .trimMargin().replace("\n", "")
        // an error is not worth keeping: offline, every song that is not downloaded would be reported as broken
        if (errored) call("POST", "/events/play", body) else record("POST", "/events/play", body)
    }

    private fun q(s: String?) = if (s == null) "null" else "\"" + s.replace("\"", "\\\"") + "\""

    suspend fun releaseRules(): ReleaseRules = json.decodeFromString(call("GET", "/settings/releases"))
    suspend fun saveReleaseRules(r: ReleaseRules): ReleaseRules =
        json.decodeFromString(call("PUT", "/settings/releases", json.encodeToString(ReleaseRules.serializer(), r)))

    suspend fun emojis(): Map<String, String> =
        json.decodeFromString(MapSerializer(String.serializer(), String.serializer()), call("GET", "/settings/emojis"))

    suspend fun saveEmojis(m: Map<String, String>) {
        call("PUT", "/settings/emojis", json.encodeToString(MapSerializer(String.serializer(), String.serializer()), m))
    }

    suspend fun resetEmojis() { call("DELETE", "/settings/emojis") }

    suspend fun suspicious(): SuspResp = json.decodeFromString(call("GET", "/cleanup/suspicious-artists"))
    suspend fun keepArtist(name: String) {
        call("POST", "/cleanup/keep", "{\"name\":${json.encodeToString(String.serializer(), name)}}")
    }
    suspend fun artistSuggest(id: String): List<FileSuggest> = json.decodeFromString(call("GET", "/cleanup/artist/$id/suggest"))
    suspend fun trackTags(id: String): TrackTags = json.decodeFromString(call("GET", "/tags/track/$id"))
    suspend fun applyTags(changes: List<Change>, backedUp: Boolean): ApplyResult =
        json.decodeFromString(call("POST", "/tags/apply", json.encodeToString(ApplyBody.serializer(), ApplyBody(changes, backedUp))))
    suspend fun editPreview(b: TrackEditBody): TrackEditPreview =
        json.decodeFromString(call("POST", "/edit/preview", json.encodeToString(TrackEditBody.serializer(), b)))
    suspend fun editApply(b: TrackEditBody): TrackEditResult =
        json.decodeFromString(call("POST", "/edit/apply", json.encodeToString(TrackEditBody.serializer(), b)))
    suspend fun editUndo(tagBatch: String?, renameBatch: String?) {
        val q = listOfNotNull(tagBatch?.let { "tag_batch=$it" }, renameBatch?.let { "rename_batch=$it" }).joinToString("&")
        call("POST", "/edit/undo?$q")
    }
    suspend fun tagLog(): List<LogEntry> = json.decodeFromString(call("GET", "/tags/log"))
    suspend fun undoTags(batch: String): UndoResult = json.decodeFromString(call("POST", "/tags/undo/$batch"))
    suspend fun deleteFiles(ids: List<String>): DeleteResult =
        json.decodeFromString(call("POST", "/files/delete", json.encodeToString(DeleteBody.serializer(), DeleteBody(ids, true))))
    suspend fun trash(): List<TrashItem> = json.decodeFromString(call("GET", "/files/trash"))
    suspend fun restore(id: Int) { call("POST", "/files/restore/$id") }
    suspend fun emptyTrash() { call("POST", "/files/trash/empty", json.encodeToString(DeleteBody.serializer(), DeleteBody(emptyList(), true))) }
    suspend fun waveform(id: String, points: Int = 120): List<Float> = json.decodeFromString<WaveResp>(call("GET", "/waveform/$id?points=$points")).points
    suspend fun aiStart(prompt: String, length: Int, variety: Int, save: Boolean): AiStart =
        json.decodeFromString(call("POST", "/playlists/ai", json.encodeToString(AiBody.serializer(), AiBody(prompt, length, variety, save))))
    suspend fun aiStatus(): AiStatus = json.decodeFromString(call("GET", "/playlists/ai/status"))
    suspend fun aiCancel() { call("POST", "/playlists/ai/cancel") }
    suspend fun aiSave() { call("POST", "/playlists/ai/save") }
    suspend fun dayPlaylists(): List<DayList> = json.decodeFromString(call("GET", "/playlists/day"))
    suspend fun forgotten(months: Int = 6, length: Int = 50): RadioResp =
        json.decodeFromString(call("POST", "/forgotten", json.encodeToString(ForgottenBody.serializer(), ForgottenBody(months, length))))
    // ---- AI search radio ("Logic and friends") and moods ----
    suspend fun aiHint(q: String): AiHint = json.decodeFromString(call("GET", "/ai/search/hint?q=${enc(q)}"))
    suspend fun aiRadio(text: String, length: Int = 60): AiRadioResp =
        lenient.decodeFromString(call("POST", "/ai/radio", json.encodeToString(AiRadioBody.serializer(), AiRadioBody(text, length))))
    suspend fun aiNext(id: String, length: Int, exclude: List<String>): AiRadioResp =
        lenient.decodeFromString(call("POST", "/ai/radio/${enc(id)}/next", json.encodeToString(AiMoreBody.serializer(), AiMoreBody(length, exclude))))
    suspend fun aiUpdate(id: String, body: AiUpdateBody): AiUpdateResp =
        lenient.decodeFromString(call("PATCH", "/ai/radio/${enc(id)}", json.encodeToString(AiUpdateBody.serializer(), body)))
    suspend fun aiSaveRadio(id: String, ids: List<String>): AiSaveResp =
        lenient.decodeFromString(call("POST", "/ai/radio/${enc(id)}/save", json.encodeToString(AiSaveBody.serializer(), AiSaveBody(ids))))
    suspend fun trackMoods(id: String): TrackMoods = lenient.decodeFromString(call("GET", "/moods/track/${enc(id)}"))
    suspend fun setTrackMoods(id: String, moods: List<String>, energy: String?): TrackMoods =
        lenient.decodeFromString(call("PUT", "/moods/track/${enc(id)}", json.encodeToString(MoodsBody.serializer(), MoodsBody(moods, energy))))
    suspend fun moodsInfo(): MoodsInfo = lenient.decodeFromString(call("GET", "/moods"))

    suspend fun radio(kind: String, id: String, length: Int = 60, exclude: List<String> = emptyList()): RadioResp =
        json.decodeFromString(call("POST", "/radio", json.encodeToString(RadioBody.serializer(), RadioBody(kind, id, length, exclude))))
    /** The newest Daily Mix. Read leniently: one odd song (an empty title, a missing field) is skipped instead of
     *  failing the whole reply, which used to leave Home saying "Not generated yet" while a mix existed. */
    suspend fun mixLatest(): MixResp = parseMixResp(call("GET", "/mix/latest"))

    fun parseMixResp(text: String): MixResp {
        val obj = lenient.parseToJsonElement(text).jsonObject
        val mixObj = obj["mix"]?.takeIf { it is JsonObject }?.jsonObject
        val mix = mixObj?.let { m ->
            val tracks = (m["tracks"] as? JsonArray).orEmpty()
                .mapNotNull { runCatching { lenient.decodeFromJsonElement(Track.serializer(), it) }.getOrNull() }
            val head = JsonObject(m.filterKeys { it != "tracks" })
            runCatching { lenient.decodeFromJsonElement(MixInfo.serializer(), head) }.getOrDefault(MixInfo()).copy(tracks = tracks)
        }
        val lastRun = obj["last_run"]?.takeIf { it is JsonObject }
            ?.let { runCatching { lenient.decodeFromJsonElement(LastRun.serializer(), it) }.getOrNull() }
        val generating = runCatching { obj["generating"]?.jsonPrimitive?.booleanOrNull }.getOrNull() ?: false
        val err = runCatching { obj["error"]?.jsonPrimitive?.contentOrNull }.getOrNull()
        return MixResp(generating = generating, error = err, mix = mix, last_run = lastRun)
    }
    suspend fun mixGenerate() { call("POST", "/mix/generate") }
    suspend fun mixSettings(): MixSettings = json.decodeFromString(call("GET", "/mix/settings"))
    suspend fun putMixSettings(p: MixPut) { call("PUT", "/mix/settings", json.encodeToString(MixPut.serializer(), p)) }
    suspend fun flagsDetail(): List<CheckItem> = json.decodeFromString(call("GET", "/flags/detail"))
    suspend fun clearFlag(trackId: String) { record("DELETE", "/flags/$trackId") }
    suspend fun setFlag(trackId: String, flag: String) { record("PUT", "/flags/$trackId", "{\"flag\":\"$flag\"}") }
    /** The player found a damaged file by itself: mark it broken, but never replace a flag you set. */
    suspend fun autoFlagBroken(trackId: String) { record("PUT", "/flags/$trackId", "{\"flag\":\"broken\",\"only_if_unflagged\":true}") }
    /** Clears the backend's list cache and this phone's saved lists, so the next load is fresh from Plex. */
    suspend fun refreshLibrary() {
        call("POST", "/cache/clear")
        mem.keys.removeAll { it.startsWith("$base|") }
        withContext(Dispatchers.IO) { DiskCache.dir?.listFiles()?.filter { it.name.startsWith("artists-") || it.name.startsWith("albums-") }?.forEach { it.delete() } }
    }
    suspend fun checkStatus(): CheckStatus = json.decodeFromString(call("GET", "/checks/status"))
    suspend fun checkStart() { call("POST", "/checks/start") }
    suspend fun checkCancel() { call("POST", "/checks/cancel") }
    suspend fun checkUnplayable(): List<CheckItem> = json.decodeFromString(call("GET", "/checks/unplayable"))
    suspend fun checkMissing(): List<CheckItem> = json.decodeFromString(call("GET", "/checks/missing-tags"))
    suspend fun checkDuplicates(): List<DupGroup> = json.decodeFromString(call("GET", "/checks/duplicates"))
    suspend fun checkIgnore(kind: String, key: String) {
        call("POST", "/checks/ignore", json.encodeToString(IgnoreBody.serializer(), IgnoreBody(kind, key)))
    }
    suspend fun renamePreview(scope: String, id: String): RenamePreview =
        json.decodeFromString(call("POST", "/rename/preview", json.encodeToString(RenameBody.serializer(), RenameBody(scope, id, false))))
    suspend fun renameApply(scope: String, id: String, backedUp: Boolean): RenameResult =
        json.decodeFromString(call("POST", "/rename/apply", json.encodeToString(RenameBody.serializer(), RenameBody(scope, id, backedUp))))
    suspend fun bulkPreview(b: BulkBody): BulkPreview =
        json.decodeFromString(call("POST", "/edit/bulk/preview", json.encodeToString(BulkBody.serializer(), b)))
    suspend fun bulkApply(b: BulkBody): BulkResult =
        json.decodeFromString(call("POST", "/edit/bulk/apply", json.encodeToString(BulkBody.serializer(), b)))
    suspend fun bulkUndo(tagBatch: String?, renameBatch: String?) {
        val q = listOfNotNull(tagBatch?.let { "tag_batch=${enc(it)}" }, renameBatch?.let { "rename_batch=${enc(it)}" }).joinToString("&")
        call("POST", "/edit/undo?$q")
    }
    suspend fun renameLog(): List<RenameLogItem> = json.decodeFromString(call("GET", "/rename/log"))
    suspend fun renameUndo(batch: String) { call("POST", "/rename/undo/$batch") }
    suspend fun trackFresh(id: String): Track = json.decodeFromString(call("GET", "/track/$id"))
    suspend fun uploadArt(id: String, image: ByteArray, scope: String, backedUp: Boolean): ArtResult = withContext(Dispatchers.IO) {
        val req = Request.Builder().url(url("/tags/art/$id?scope=$scope&confirm_backup=$backedUp")).header("X-API-Key", key)
            .post(image.toRequestBody("image/jpeg".toMediaType())).build()
        client.newCall(req).execute().use { r ->
            if (!r.isSuccessful) error("HTTP ${r.code}")
            json.decodeFromString<ArtResult>(r.body!!.string())
        }
    }
    suspend fun artLog(): List<ArtLogItem> = json.decodeFromString(call("GET", "/tags/art-log"))
    suspend fun artUndo(batch: String) { call("POST", "/tags/art/undo/$batch") }
    suspend fun audioAnalyze(id: String): Analysis = json.decodeFromString(call("GET", "/audio/$id/analyze"))
    suspend fun audioPeaks(id: String, start: Double, end: Double, n: Int = 700): Peaks =
        json.decodeFromString(call("GET", "/audio/$id/peaks?start=$start&end=$end&n=$n"))
    suspend fun audioSnap(id: String, t: Double, window: Double): Double =
        json.decodeFromString<SnapResult>(call("GET", "/audio/$id/snap?t=$t&window=$window")).t
    suspend fun audioEdit(id: String, keep: List<Pair<Double, Double>>, backedUp: Boolean): EditResult =
        json.decodeFromString(call("POST", "/audio/$id/edit",
            json.encodeToString(EditBody.serializer(), EditBody(keep.map { listOf(it.first, it.second) }, backedUp))))
    suspend fun audioEdits(): List<AudioEditItem> = json.decodeFromString(call("GET", "/audio/edits"))
    suspend fun audioUndo(editId: Int) { call("POST", "/audio/undo/$editId") }
    suspend fun rescan() { call("POST", "/plex/rescan") }

    fun artUrl(thumb: String?, size: Int = 300): String? =
        if (thumb.isNullOrBlank()) null else url("/art?path=${enc(thumb)}&size=$size")

    /** /stream redirects to Plex's own address (a Tailscale one here), which the TV cannot reach.
     *  /play relays the song through Prex instead, so the TV only needs to reach Prex. */
    fun streamUrl(trackId: String) = url((if (Relay.on) "/play/" else "/stream/") + "$trackId?key=${enc(key)}")
}

@Serializable
data class SuspTrack(
    val track_id: String, val title: String = "", val file: String = "",
    val suggested_artist: String? = null, val suggested_album: String? = null,
)

@Serializable
data class SuspArtist(val artist_id: String, val name: String, val reasons: List<String> = emptyList(), val tracks: List<SuspTrack> = emptyList())

@Serializable
data class SuspResp(val suspicious: Int = 0, val strong: Int = 0, val artists: List<SuspArtist> = emptyList())

@Serializable
data class FileSuggest(
    val track_id: String, val plex_title: String = "", val path: String = "",
    val found: Boolean = false, val writable: Boolean = false,
    val current: Map<String, JsonElement> = emptyMap(), val suggested: Map<String, JsonElement> = emptyMap(),
)

@Serializable
data class TrackTags(
    val track_id: String, val path: String = "", val found: Boolean = false, val writable: Boolean = false,
    val tags: Map<String, JsonElement> = emptyMap(), val suggested: Map<String, JsonElement> = emptyMap(),
)

@Serializable
data class Change(
    val track_id: String, val artist: String? = null, val albumartist: String? = null,
    val album: String? = null, val title: String? = null, val tracknumber: Int? = null,
)

@Serializable
data class Credits(
    val ready: Boolean = false, val features: List<Track> = emptyList(), val shared_albums: List<Album> = emptyList(),
)

@Serializable
data class TrackEditBody(
    val track_id: String, val artist: String? = null, val albumartist: String? = null, val album: String? = null,
    val title: String? = null, val tracknumber: Int? = null, val discnumber: Int? = null,
    val move: Boolean = true, val confirm_backup: Boolean = false,
)

@Serializable
data class TrackEditPreview(
    val status: String = "", val from: String? = null, val to: String? = null, val move_status: String? = null,
    val from_full: String? = null, val to_full: String? = null,
)

@Serializable
data class TrackEditResult(
    val tag_batch: String? = null, val rename_batch: String? = null, val written: Int = 0, val moved: Int = 0,
    val track_id: String = "", val settled: Boolean = true, val to: String? = null, val errors: List<JsonObject> = emptyList(),
)

@Serializable
data class ApplyBody(val changes: List<Change>, val confirm_backup: Boolean)

@Serializable
data class ApplyResult(
    val batch_id: String = "", val written: Int = 0, val skipped: Int = 0,
    val errors: List<JsonObject> = emptyList(), val rescan: String = "",
)

@Serializable
data class LogEntry(val batch_id: String, val at: String = "", val files: Int = 0, val undone: Boolean = false)

@Serializable
data class UndoResult(val restored: Int = 0, val errors: List<JsonObject> = emptyList())

fun Map<String, JsonElement>.str(k: String): String? =
    this[k]?.let { if (it is JsonNull) null else it.jsonPrimitive.content }

@Serializable
data class DeleteBody(val track_ids: List<String>, val confirm: Boolean)

@Serializable
data class DeleteResult(val moved: Int = 0, val errors: List<JsonObject> = emptyList())

@Serializable
data class TrashItem(val id: Int, val title: String? = null, val original_path: String = "", val deleted_at: String = "")

@Serializable
data class WaveResp(val points: List<Float> = emptyList())

@Serializable
data class MixInfo(
    val id: Int = 0, val created_at: String = "", val day: String = "", val style: String = "balanced",
    val length: Int = 50, val source: String = "llm", val model: String? = null, val note: String? = null,
    val tracks: List<Track> = emptyList(),
)

@Serializable
data class LastRun(
    val at: String = "", val ok: Boolean = false, val error: String? = null, val reply: String? = null,
    val valid: Int = 0, val pool: Int = 0, val seconds: Int = 0, val model: String? = null,
)

@Serializable
data class MixResp(val generating: Boolean = false, val error: String? = null, val mix: MixInfo? = null, val last_run: LastRun? = null)

@Serializable
data class MixSettings(
    val style: String = "balanced", val length: Int = 50, val model: String = "",
    val endpoint: String = "", val endpoint_reachable: Boolean = false,
)

@Serializable
data class MixPut(val style: String? = null, val length: Int? = null, val model: String? = null)

@Serializable
data class SilenceSpan(val start: Double, val end: Double)

@Serializable
data class CutSuggestion(val start: Double, val end: Double, val kind: String = "", val reason: String = "")

@Serializable
data class Analysis(
    val duration_s: Double = 0.0, val writable: Boolean = false,
    val silences: List<SilenceSpan> = emptyList(), val suggestions: List<CutSuggestion> = emptyList(),
)

@Serializable
data class CheckStatus(
    val running: Boolean = false, val phase: String = "", val done: Int = 0, val total: Int = 0, val error: String = "",
    val started_at: String = "", val finished_at: String = "", val have_results: Boolean = false,
    val unplayable: Int = 0, val missing_tags: Int = 0, val duplicates: Int = 0,
)

@Serializable
data class CheckItem(
    val id: String, val title: String = "", val artist: String? = null, val artist_id: String? = null,
    val album: String? = null, val album_id: String? = null, val number: Int? = null, val duration_s: Double = 0.0,
    val thumb: String? = null, val codec: String? = null, val bitrate: Int? = null, val size: Long? = null,
    val detail: String? = null, val plays: Int = 0, val keep: Boolean = false,
) {
    fun toTrack() = Track(id, title, artist, artist_id, album, album_id, number, duration_s, thumb)
}

@Serializable
data class DupGroup(val key: String, val items: List<CheckItem>)

@Serializable
data class IgnoreBody(val kind: String, val key: String)

@Serializable
data class RenameRow(val track_id: String = "", val title: String = "", val old: String? = null, val new: String? = null, val status: String = "")

@Serializable
data class RenamePreview(val name: String = "", val rows: List<RenameRow> = emptyList(), val sidecars: Int = 0, val will_move: Int = 0)

@Serializable
data class RenameBody(val scope: String, val id: String, val confirm_backup: Boolean)

@Serializable
data class RenameResult(val batch_id: String? = null, val moved: Int = 0, val errors: List<ArtErr> = emptyList(), val message: String? = null)

@Serializable
data class RenameLogItem(val batch_id: String, val name: String? = null, val scope: String = "", val at: String = "", val files: Int = 0, val undone: Boolean = false)

@Serializable
data class ArtErr(val track_id: String = "", val error: String = "")

@Serializable
data class ArtResult(val batch_id: String = "", val written: Int = 0, val poster: Boolean = false, val errors: List<ArtErr> = emptyList())

@Serializable
data class ArtLogItem(val batch_id: String, val at: String = "", val tracks: Int = 0, val title: String? = null, val undone: Boolean = false)

@Serializable
data class Peaks(val start: Double = 0.0, val end: Double = 0.0, val points: List<Float> = emptyList())

@Serializable
data class SnapResult(val t: Double)

@Serializable
data class EditBody(val keep: List<List<Double>>, val confirm_backup: Boolean)

@Serializable
data class EditResult(val edit_id: Int = 0, val old_duration: Double = 0.0, val new_duration: Double = 0.0)

@Serializable
data class AudioEditItem(
    val id: Int, val title: String? = null, val old_duration: Double? = null, val new_duration: Double? = null,
    val created_at: String = "", val undone: Boolean = false,
)

object DiskCache { var dir: java.io.File? = null }

private val mem = java.util.concurrent.ConcurrentHashMap<String, Any>()


@Serializable
data class BulkItem(val kind: String, val id: String)

@Serializable
data class BulkBody(
    val items: List<BulkItem>,
    val artist: String? = null,
    val albumartist: String? = null,
    val album: String? = null,
    val discnumber: Int? = null,
    val number_from_title: Boolean = false,
    val strip_artist_from_title: Boolean = false,
    val exclude: List<String> = emptyList(),
    val move: Boolean = true,
    val confirm_backup: Boolean = false,
)

@Serializable
data class BulkRow(
    val track_id: String,
    val title: String = "",
    val excluded: Boolean = false,
    val status: String = "",
    val now: Map<String, String?> = emptyMap(),
    @kotlinx.serialization.SerialName("final") val after: Map<String, String?> = emptyMap(),
    val from_full: String? = null,
    val to_full: String? = null,
    val move_status: String? = null,
)

@Serializable
data class BulkPreview(val count: Int = 0, val rows: List<BulkRow> = emptyList())

@Serializable
data class BulkResult(
    val tag_batch: String? = null,
    val written: Int = 0,
    val errors: List<ArtErr> = emptyList(),
    val rename_batch: String? = null,
    val moved: Int = 0,
)


@Serializable
data class AiBody(val prompt: String, val length: Int = 40, val variety: Int = 50, val save: Boolean = true)

@Serializable
data class AiStart(val started: Boolean = false)

@Serializable
data class AiResult(
    val title: String = "",
    val saved: Boolean = false,
    val matched: List<String> = emptyList(),
    val tracks: List<Track> = emptyList(),
)

@Serializable
data class AiStatus(
    val running: Boolean = false,
    val error: String? = null,
    val result: AiResult? = null,
    val step: Int = 0,
    val steps: Int = 5,
    val stage: String = "",
    val elapsed_s: Int = 0,
)

/** True on the TV: play songs through the Prex server instead of straight from Plex. */
object Relay { @Volatile var on = false }

@Serializable
data class RadioBody(val kind: String, val id: String, val length: Int = 60, val exclude: List<String> = emptyList())

@Serializable
data class ForgottenBody(val months: Int = 6, val length: Int = 50)

@Serializable
data class RadioResp(val title: String = "", val tracks: List<Track> = emptyList())

@Serializable
data class AiHint(val ai: Boolean = false, val kind: String? = null)

@Serializable
data class AiShare(val bucket: String = "", val label: String = "", val pct: Int = 0)

@Serializable
data class AiHistory(val filter: String = "", val from: String? = null, val to: String? = null)

@Serializable
data class AiCard(
    val label: String = "",
    val kind: String = "",
    val preset: String? = null,
    val presets: List<String> = emptyList(),
    val shares: List<AiShare> = emptyList(),
    val moods: List<String> = emptyList(),
    val history: AiHistory? = null,
    val unmatched: List<String> = emptyList(),
    val excluded: List<String> = emptyList(),
    val notes: List<String> = emptyList(),
)

@Serializable
data class AiFallback(val kind: String = "", val id: String = "", val name: String = "")

@Serializable
data class AiRadioResp(
    val id: String? = null,
    val title: String = "",
    val tracks: List<Track> = emptyList(),
    val card: AiCard? = null,
    val offline: Boolean = false,
    val message: String? = null,
    val fallback: AiFallback? = null,
)

@Serializable
data class AiRadioBody(val text: String, val length: Int = 60)

@Serializable
data class AiMoreBody(val length: Int = 40, val exclude: List<String> = emptyList())

@Serializable
data class AiUpdateBody(val preset: String? = null, val shares: Map<String, Double>? = null, val track_id: String? = null, val kind: String? = null)

@Serializable
data class AiUpdateResp(val card: AiCard? = null, val note: String? = null)

@Serializable
data class AiSaveBody(val track_ids: List<String>, val title: String? = null)

@Serializable
data class AiSaveResp(val title: String = "", val songs: Int = 0)

@Serializable
data class MoodTag(val mood: String = "", val source: String = "")

@Serializable
data class TrackMoods(val track_id: String = "", val moods: List<MoodTag> = emptyList(), val energy: String? = null, val edited: Boolean = false, val tagged: Boolean = false)

@Serializable
data class MoodsBody(val moods: List<String>, val energy: String? = null)

@Serializable
data class MoodsInfo(val all: List<String> = emptyList(), val energy: List<String> = emptyList())
