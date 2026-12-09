package com.ryane.plexplayer

import android.content.Context
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json

class Prefs(ctx: Context) {
    private val sp = ctx.getSharedPreferences("plexplayer", Context.MODE_PRIVATE)
    private val json = Json { ignoreUnknownKeys = true }

    var baseUrl: String
        get() = sp.getString("url", "") ?: ""
        set(v) = sp.edit().putString("url", v).apply()

    var apiKey: String
        get() = sp.getString("key", "") ?: ""
        set(v) = sp.edit().putString("key", v).apply()

    var light: Boolean
        get() = sp.getBoolean("light", false)
        set(v) = sp.edit().putBoolean("light", v).apply()

    var accentIndex: Int
        get() = sp.getInt("accent", 0)
        set(v) = sp.edit().putInt("accent", v).apply()

    var backgroundIndex: Int
        get() = sp.getInt("background", 0)
        set(v) = sp.edit().putInt("background", v).apply()

    /** familiar | balanced | exploratory. Applies to the next Daily Mix once that exists. */
    var mixStyle: String
        get() = sp.getString("mix", "balanced") ?: "balanced"
        set(v) = sp.edit().putString("mix", v).apply()

    /** When a game or another app takes the audio for good, start playing again by itself a moment later. */
    var keepPlayingOverOthers: Boolean
        get() = sp.getBoolean("keep_over_others", true)
        set(v) = sp.edit().putBoolean("keep_over_others", v).apply()

    var recent: List<Track>
        get() = runCatching {
            json.decodeFromString(ListSerializer(Track.serializer()), sp.getString("recent", "[]") ?: "[]")
        }.getOrDefault(emptyList())
        set(v) = sp.edit().putString("recent", json.encodeToString(ListSerializer(Track.serializer()), v.take(20))).apply()
}
