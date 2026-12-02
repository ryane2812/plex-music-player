package com.ryane.plexplayer

import android.content.Context

class Prefs(ctx: Context) {
    private val sp = ctx.getSharedPreferences("plexplayer", Context.MODE_PRIVATE)

    var baseUrl: String
        get() = sp.getString("url", "") ?: ""
        set(v) = sp.edit().putString("url", v).apply()

    var apiKey: String
        get() = sp.getString("key", "") ?: ""
        set(v) = sp.edit().putString("key", v).apply()

    var light: Boolean
        get() = sp.getBoolean("light", false)
        set(v) = sp.edit().putBoolean("light", v).apply()
}
