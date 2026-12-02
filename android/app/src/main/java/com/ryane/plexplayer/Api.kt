package com.ryane.plexplayer

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import okhttp3.OkHttpClient
import okhttp3.Request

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
    val album: String? = null,
    val number: Int? = null,
    val duration_s: Double = 0.0,
)

@Serializable
private data class StreamUrl(val url: String)

/** Talks to the backend container (see /backend). */
class Api(private val base: String, private val key: String) {
    private val client = OkHttpClient()
    private val json = Json { ignoreUnknownKeys = true }

    private suspend fun get(path: String): String = withContext(Dispatchers.IO) {
        val req = Request.Builder()
            .url(base.trimEnd('/') + path)
            .header("X-API-Key", key)
            .build()
        client.newCall(req).execute().use { r ->
            if (!r.isSuccessful) error("HTTP ${r.code}")
            r.body!!.string()
        }
    }

    suspend fun artists(): List<Artist> {
        val all = mutableListOf<Artist>()
        var offset = 0
        while (true) {
            val page = json.decodeFromString<List<Artist>>(get("/library/artists?offset=$offset&limit=200"))
            all += page
            if (page.size < 200) break
            offset += 200
        }
        return all
    }

    suspend fun albums(artistId: String): List<Album> =
        json.decodeFromString(get("/library/artists/$artistId/albums"))

    suspend fun tracks(albumId: String): List<Track> =
        json.decodeFromString(get("/library/albums/$albumId/tracks"))

    suspend fun streamUrl(trackId: String): String =
        json.decodeFromString<StreamUrl>(get("/library/tracks/$trackId/stream")).url
}
