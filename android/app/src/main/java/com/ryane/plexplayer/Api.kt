package com.ryane.plexplayer

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.builtins.MapSerializer
import kotlinx.serialization.builtins.serializer
import kotlinx.serialization.json.Json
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
)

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

@Serializable
data class Playlist(val id: String, val title: String, val count: Int = 0, val thumb: String? = null)

@Serializable
data class SearchResult(
    val artists: List<Artist> = emptyList(),
    val albums: List<Album> = emptyList(),
    val tracks: List<Track> = emptyList(),
)

@Serializable
data class RankInfo(val tier: String, val emoji: String, val plays: Int)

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
    val client: OkHttpClient = OkHttpClient()
    private val json = Json { ignoreUnknownKeys = true; encodeDefaults = true }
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

    private fun enc(s: String) = URLEncoder.encode(s, "UTF-8")

    suspend fun health(): Boolean = runCatching { call("GET", "/health"); true }.getOrDefault(false)

    suspend fun status(): PlexStatus = json.decodeFromString(call("GET", "/plex/status"))

    suspend fun artists(): List<Artist> = pagedAll("/library/artists") { json.decodeFromString(it) }

    suspend fun albums(): List<Album> = pagedAll("/library/albums") { json.decodeFromString(it) }

    suspend fun tracksPage(offset: Int, limit: Int = 200): List<Track> =
        json.decodeFromString(call("GET", "/library/tracks?offset=$offset&limit=$limit"))

    private suspend fun <T> pagedAll(path: String, parse: (String) -> List<T>): List<T> {
        val all = mutableListOf<T>()
        var offset = 0
        while (true) {
            val page = parse(call("GET", "$path?offset=$offset&limit=200"))
            all += page
            if (page.size < 200) break
            offset += 200
        }
        return all
    }

    suspend fun artistAlbums(id: String): List<Album> = json.decodeFromString(call("GET", "/library/artists/$id/albums"))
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

    suspend fun feedback(trackId: String, like: Boolean, never: Boolean) {
        call("PUT", "/feedback/$trackId", "{\"really_like\":$like,\"never_play\":$never}")
    }

    suspend fun postPlay(
        clientId: String, track: Track, startedAt: String,
        listenedS: Double, finished: Boolean,
    ) {
        val reason = if (finished) "finished" else "skipped"
        val body = """{"client_id":"$clientId","track_id":"${track.id}","album_id":${q(track.album_id)},
            |"artist_id":${q(track.artist_id)},"started_at":"$startedAt","listened_s":$listenedS,
            |"length_s":${track.duration_s},"end_reason":"$reason","context":"user_collection","source":"phone"}"""
            .trimMargin().replace("\n", "")
        call("POST", "/events/play", body)
    }

    private fun q(s: String?) = if (s == null) "null" else "\"" + s.replace("\"", "\\\"") + "\""

    suspend fun emojis(): Map<String, String> =
        json.decodeFromString(MapSerializer(String.serializer(), String.serializer()), call("GET", "/settings/emojis"))

    suspend fun saveEmojis(m: Map<String, String>) {
        call("PUT", "/settings/emojis", json.encodeToString(MapSerializer(String.serializer(), String.serializer()), m))
    }

    suspend fun resetEmojis() { call("DELETE", "/settings/emojis") }

    fun artUrl(thumb: String?, size: Int = 300): String? =
        if (thumb.isNullOrBlank()) null else url("/art?path=${enc(thumb)}&size=$size")

    fun streamUrl(trackId: String) = url("/stream/$trackId?key=${enc(key)}")
}
