package com.ryane.plexplayer

import android.content.ContentProvider
import android.content.ContentValues
import android.database.Cursor
import android.net.Uri
import android.os.ParcelFileDescriptor
import okhttp3.Request
import java.io.File
import java.io.FileNotFoundException
import java.security.MessageDigest

/**
 * Hands cover art to Android Auto (and the notification) as a local file.
 *
 * Auto fetches artwork itself, and a remote http address over Tailscale often times out or is skipped, so some songs
 * showed no cover. Here the app downloads each cover once, keeps it in its cache folder and opens that file for Auto,
 * so a cover that has been seen once always shows, even on a slow link.
 */
class ArtProvider : ContentProvider() {
    companion object {
        const val AUTHORITY = "com.ryane.plexplayer.art"
        private const val MAX_CACHE_BYTES = 150L * 1024 * 1024

        /** content:// address for a Plex thumb at a given pixel size, or null when the item has no art. */
        fun uri(thumb: String?, size: Int): Uri? {
            if (thumb.isNullOrBlank()) return null
            return Uri.Builder().scheme("content").authority(AUTHORITY).appendPath("art")
                .appendQueryParameter("t", thumb).appendQueryParameter("s", size.toString()).build()
        }

        private fun sha1(s: String): String =
            MessageDigest.getInstance("SHA-1").digest(s.toByteArray()).joinToString("") { "%02x".format(it) }
    }

    override fun onCreate(): Boolean = true

    override fun openFile(uri: Uri, mode: String): ParcelFileDescriptor {
        val ctx = context ?: throw FileNotFoundException()
        val thumb = uri.getQueryParameter("t") ?: throw FileNotFoundException()
        val size = uri.getQueryParameter("s")?.toIntOrNull() ?: 500
        Downloads.artFile(thumb)?.let { return ParcelFileDescriptor.open(it, ParcelFileDescriptor.MODE_READ_ONLY) }
        val dir = File(ctx.cacheDir, "art").apply { mkdirs() }
        val f = File(dir, sha1("$thumb|$size") + ".img")
        if (!f.exists() || f.length() == 0L) {
            if (!download(ctx, thumb, size, f)) throw FileNotFoundException("cover not available")
            prune(dir)
        }
        return ParcelFileDescriptor.open(f, ParcelFileDescriptor.MODE_READ_ONLY)
    }

    private fun download(ctx: android.content.Context, thumb: String, size: Int, target: File): Boolean {
        val api = ApiProvider.get(ctx)
        val url = PlayerHub.artUrlWithKey(api, thumb, size)?.toString() ?: return false
        repeat(2) {
            val tmp = File(target.parentFile, target.name + ".tmp")
            val ok = runCatching {
                api.client.newCall(Request.Builder().url(url).build()).execute().use { r ->
                    val body = r.body
                    if (!r.isSuccessful || body == null) return@use false
                    tmp.outputStream().use { out -> body.byteStream().copyTo(out) }
                    tmp.length() > 0L && tmp.renameTo(target)
                }
            }.getOrDefault(false)
            if (ok) return true
            tmp.delete()
        }
        return false
    }

    /** Keeps the cover cache under about 150 MB by deleting the oldest files first. */
    private fun prune(dir: File) {
        val files = dir.listFiles()?.filter { it.isFile } ?: return
        var total = files.sumOf { it.length() }
        if (total <= MAX_CACHE_BYTES) return
        for (f in files.sortedBy { it.lastModified() }) {
            total -= f.length()
            f.delete()
            if (total <= MAX_CACHE_BYTES * 3 / 4) break
        }
    }

    override fun getType(uri: Uri): String = "image/jpeg"
    override fun query(uri: Uri, projection: Array<out String>?, selection: String?, selectionArgs: Array<out String>?, sortOrder: String?): Cursor? = null
    override fun insert(uri: Uri, values: ContentValues?): Uri? = null
    override fun delete(uri: Uri, selection: String?, selectionArgs: Array<out String>?): Int = 0
    override fun update(uri: Uri, values: ContentValues?, selection: String?, selectionArgs: Array<out String>?): Int = 0
}
