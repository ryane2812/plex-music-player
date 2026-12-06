package com.ryane.plexplayer

import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.provider.Settings
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.FileProvider
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import okhttp3.OkHttpClient
import okhttp3.Request
import org.json.JSONObject
import java.io.File

data class UpdateInfo(val build: Int, val url: String, val version: String = "")

/** Checks the GitHub "latest" release for a newer build, downloads it and hands it to Android's installer. */
object Updater {
    private const val API = "https://api.github.com/repos/ryane2812/plex-music-player/releases/tags/latest"
    private val http = OkHttpClient()

    fun installedVersion(ctx: Context): String = ctx.packageManager.getPackageInfo(ctx.packageName, 0).versionName ?: ""

    @Suppress("DEPRECATION")
    fun installedBuild(ctx: Context): Int {
        val pi = ctx.packageManager.getPackageInfo(ctx.packageName, 0)
        return if (Build.VERSION.SDK_INT >= 28) pi.longVersionCode.toInt() else pi.versionCode
    }

    /** The newer build, or null when this one is current (or the check could not be made). */
    suspend fun check(ctx: Context): UpdateInfo? = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(Request.Builder().url(API).header("Accept", "application/vnd.github+json").build()).execute().use { r ->
                if (!r.isSuccessful) return@withContext null
                val j = JSONObject(r.body?.string() ?: return@withContext null)
                val build = Regex("build=(\\d+)").find(j.optString("body"))?.groupValues?.get(1)?.toIntOrNull() ?: return@withContext null
                val assets = j.optJSONArray("assets") ?: return@withContext null
                var url: String? = null
                for (i in 0 until assets.length()) {
                    val a = assets.getJSONObject(i)
                    if (a.optString("name").endsWith(".apk")) url = a.optString("browser_download_url")
                }
                if (url != null && build > installedBuild(ctx)) UpdateInfo(build, url, Regex("version=([0-9.]+)").find(j.optString("body"))?.groupValues?.get(1) ?: "") else null
            }
        }.getOrNull()
    }

    /** Downloads the APK. onProgress gets 0..100. Returns the file. */
    suspend fun download(ctx: Context, info: UpdateInfo, onProgress: (Int) -> Unit): File = withContext(Dispatchers.IO) {
        val dir = File(ctx.cacheDir, "updates").apply { mkdirs(); listFiles()?.forEach { it.delete() } }
        val out = File(dir, "prex-${info.build}.apk")
        http.newCall(Request.Builder().url(info.url).build()).execute().use { r ->
            if (!r.isSuccessful) error("download failed (${r.code})")
            val body = r.body ?: error("empty download")
            val total = body.contentLength().coerceAtLeast(1)
            var done = 0L
            body.byteStream().use { input ->
                out.outputStream().use { o ->
                    val buf = ByteArray(64 * 1024)
                    var last = -1
                    while (true) {
                        val n = input.read(buf)
                        if (n < 0) break
                        o.write(buf, 0, n); done += n
                        val pct = (done * 100 / total).toInt()
                        if (pct != last) { last = pct; onProgress(pct) }
                    }
                }
            }
        }
        out
    }

    /** Opens Android's installer. If Prex is not yet allowed to install apps, opens that setting first and returns false. */
    fun install(ctx: Context, apk: File): Boolean {
        if (Build.VERSION.SDK_INT >= 26 && !ctx.packageManager.canRequestPackageInstalls()) {
            ctx.startActivity(Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES, Uri.parse("package:${ctx.packageName}")).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            return false
        }
        val uri = FileProvider.getUriForFile(ctx, "${ctx.packageName}.files", apk)
        ctx.startActivity(
            Intent(Intent.ACTION_VIEW).setDataAndType(uri, "application/vnd.android.package-archive")
                .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION or Intent.FLAG_ACTIVITY_NEW_TASK),
        )
        return true
    }
}

/** "Update available" bar for the top of the phone and TV screens. Shows nothing when up to date. */
@Composable
fun UpdateBanner() {
    val ctx = androidx.compose.ui.platform.LocalContext.current
    val scope = rememberCoroutineScope()
    val cs = MaterialTheme.colorScheme
    var info by remember { mutableStateOf<UpdateInfo?>(null) }
    var pct by remember { mutableStateOf<Int?>(null) }
    var msg by remember { mutableStateOf("") }
    var downloaded by remember { mutableStateOf<java.io.File?>(null) }
    LaunchedEffect(Unit) { info = Updater.check(ctx) }
    val u = info ?: return
    Row(
        Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(if (u.version.isNotEmpty()) "Update available (${u.version}, you have ${Updater.installedVersion(ctx)})" else "Update available (build ${u.build}, you have ${Updater.installedBuild(ctx)})", fontSize = 13.sp, fontWeight = FontWeight.SemiBold, color = cs.primary)
            val p = pct
            if (p != null && downloaded == null) Text("Downloading… $p%", fontSize = 12.sp, color = cs.onSurfaceVariant)
            else if (msg.isNotEmpty()) Text(msg, fontSize = 12.sp, color = cs.onSurfaceVariant)
        }
        PillChip(if (downloaded != null) "Install" else if (pct != null) "…" else "Update", true, Modifier, enabled = pct == null || downloaded != null) {
            val f = downloaded
            if (f != null) {
                msg = if (Updater.install(ctx, f)) "" else "Allow Prex to install apps on the screen that just opened, go back, then press Install."
            } else {
                pct = 0; msg = ""
                scope.launch {
                    runCatching { Updater.download(ctx, u) { pct = it } }
                        .onSuccess { downloaded = it; msg = if (Updater.install(ctx, it)) "" else "Allow Prex to install apps on the screen that just opened, go back, then press Install." }
                        .onFailure { msg = "Update failed: ${it.message}"; pct = null }
                }
            }
        }
    }
}
