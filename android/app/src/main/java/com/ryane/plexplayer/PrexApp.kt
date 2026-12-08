package com.ryane.plexplayer

import android.app.Application
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities

/** Sets up what must exist however the process starts: the screens, Android Auto, the widget or a background download. */
class PrexApp : Application() {
    private var lastKick = 0L

    override fun onCreate() {
        super.onCreate()
        DiskCache.dir = cacheDir
        Outbox.init(filesDir)
        Downloads.init(this)
        // back in range: send what is waiting and carry on downloading straight away
        runCatching {
            (getSystemService(CONNECTIVITY_SERVICE) as ConnectivityManager).registerDefaultNetworkCallback(
                object : ConnectivityManager.NetworkCallback() {
                    override fun onAvailable(network: Network) = reconnected()
                    override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) = reconnected()
                },
            )
        }
    }

    private fun reconnected() {
        val now = System.currentTimeMillis()
        if (now - lastKick < 60_000) return
        lastKick = now
        if (Downloads.missing() > 0 || Outbox.size() > 0) Downloads.kick()
    }
}
