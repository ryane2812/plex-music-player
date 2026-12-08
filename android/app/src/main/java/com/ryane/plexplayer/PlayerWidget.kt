package com.ryane.plexplayer

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.content.res.Configuration
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.util.TypedValue
import android.widget.RemoteViews
import androidx.annotation.RequiresApi
import java.io.File

/** Home-screen playback widget: art, title, artist, previous / play-pause / next. */
class PlayerWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        keepAlive(render(context))
    }

    /** The widget was resized: size the cover, text and buttons again. */
    override fun onAppWidgetOptionsChanged(context: Context, manager: AppWidgetManager, id: Int, options: Bundle) {
        keepAlive(render(context))
    }

    /** Without this Android may close the app while a cover is still downloading. */
    private fun keepAlive(loading: Thread?) {
        if (loading == null) return
        val pending = goAsync() ?: return
        Thread {
            loading.join(8_000)
            pending.finish()
        }.start()
    }

    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            ACT_TOGGLE -> PlayerHub.holder(context).toggle()
            ACT_NEXT -> PlayerHub.holder(context).next()
            ACT_PREV -> PlayerHub.holder(context).previous()
            else -> super.onReceive(context, intent)
        }
        if (intent.action in listOf(ACT_TOGGLE, ACT_NEXT, ACT_PREV)) keepAlive(render(context))
    }

    companion object {
        const val ACT_TOGGLE = "com.ryane.plexplayer.WIDGET_TOGGLE"
        const val ACT_NEXT = "com.ryane.plexplayer.WIDGET_NEXT"
        const val ACT_PREV = "com.ryane.plexplayer.WIDGET_PREV"

        private const val ART_PX = 800 // the size Android Auto and the notification cache, so they share one file

        private var artKey: String? = null
        private var artBmp: Bitmap? = null
        @Volatile private var loadingKey: String? = null
        private var loader: Thread? = null

        private fun pi(ctx: Context, action: String): PendingIntent =
            PendingIntent.getBroadcast(
                ctx, action.hashCode(), Intent(ctx, PlayerWidget::class.java).setAction(action),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )

        /** Call whenever the song or play state changes. */
        fun update(ctx: Context) {
            render(ctx.applicationContext)
        }

        /** Draws every placed widget. Returns the cover download if one is running. */
        private fun render(ctx: Context): Thread? {
            val mgr = AppWidgetManager.getInstance(ctx)
            val ids = mgr.getAppWidgetIds(ComponentName(ctx, PlayerWidget::class.java))
            if (ids.isEmpty()) return null
            val holder = PlayerHub.holder(ctx)
            val cur = holder.current
            val thumb = cur?.thumb?.takeIf { it.isNotBlank() }
            if (thumb != null && thumb != artKey) {
                ArtCache.local(ctx, thumb)?.let { artBmp = it; artKey = thumb }
            }
            val bmp = artBmp.takeIf { thumb != null && thumb == artKey }
            val open = PendingIntent.getActivity(
                ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val portrait = ctx.resources.configuration.orientation != Configuration.ORIENTATION_LANDSCAPE
            for (id in ids) {
                val o = mgr.getAppWidgetOptions(id)
                // launchers report a range: narrow-and-tall is the portrait size, wide-and-short the landscape one
                val w = o.getInt(if (portrait) AppWidgetManager.OPTION_APPWIDGET_MIN_WIDTH else AppWidgetManager.OPTION_APPWIDGET_MAX_WIDTH)
                val h = o.getInt(if (portrait) AppWidgetManager.OPTION_APPWIDGET_MAX_HEIGHT else AppWidgetManager.OPTION_APPWIDGET_MIN_HEIGHT)
                val size = WidgetSize.of(if (w > 0) w else 250, if (h > 0) h else 70)
                val v = RemoteViews(ctx.packageName, if (size.tall) R.layout.widget_player_tall else R.layout.widget_player)
                v.setTextViewText(R.id.widget_title, cur?.title ?: "Nothing playing")
                v.setTextViewText(R.id.widget_artist, cur?.artist ?: "Tap to open")
                v.setImageViewResource(R.id.widget_play, if (holder.isPlaying) R.drawable.widget_pause else R.drawable.widget_play)
                v.setOnClickPendingIntent(R.id.widget_play, pi(ctx, ACT_TOGGLE))
                v.setOnClickPendingIntent(R.id.widget_next, pi(ctx, ACT_NEXT))
                v.setOnClickPendingIntent(R.id.widget_prev, pi(ctx, ACT_PREV))
                v.setOnClickPendingIntent(R.id.widget_root, open)
                if (bmp != null) v.setImageViewBitmap(R.id.widget_art, bmp)
                if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S) resize(v, size)
                mgr.updateAppWidget(id, v)
            }
            if (thumb == null || bmp != null) return null
            if (thumb != loadingKey) {
                loadingKey = thumb
                loader = loadArt(ctx, thumb)
            }
            return loader
        }

        @RequiresApi(Build.VERSION_CODES.S)
        private fun resize(v: RemoteViews, s: WidgetSize) {
            fun box(id: Int, dp: Int) {
                v.setViewLayoutWidth(id, dp.toFloat(), TypedValue.COMPLEX_UNIT_DIP)
                v.setViewLayoutHeight(id, dp.toFloat(), TypedValue.COMPLEX_UNIT_DIP)
            }
            box(R.id.widget_art, s.art)
            box(R.id.widget_prev, s.side)
            box(R.id.widget_play, s.play)
            box(R.id.widget_next, s.side)
            v.setTextViewTextSize(R.id.widget_title, TypedValue.COMPLEX_UNIT_SP, s.titleSp)
            v.setTextViewTextSize(R.id.widget_artist, TypedValue.COMPLEX_UNIT_SP, s.titleSp - 2f)
        }

        /** Fetches the cover, trying again a few times: Tailscale can take a moment to wake up. */
        private fun loadArt(ctx: Context, thumb: String): Thread = Thread {
            for (wait in listOf(0L, 2_000L, 5_000L)) {
                Thread.sleep(wait)
                if (loadingKey != thumb) return@Thread // the song changed
                val bmp = runCatching { ArtCache.fetch(ctx, thumb) }.getOrNull() ?: continue
                Handler(Looper.getMainLooper()).post {
                    artBmp = bmp
                    artKey = thumb
                    render(ctx)
                }
                break
            }
            if (loadingKey == thumb) loadingKey = null
        }.also { it.start() }

        /** Covers as small bitmaps, which is all a widget can be handed. */
        private object ArtCache {
            fun local(ctx: Context, thumb: String): Bitmap? = ArtProvider.local(ctx, thumb, ART_PX)?.let { decode(it) }
            fun fetch(ctx: Context, thumb: String): Bitmap? = ArtProvider.file(ctx, thumb, ART_PX)?.let { decode(it) }

            private fun decode(f: File): Bitmap? {
                val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
                BitmapFactory.decodeFile(f.path, bounds)
                var sample = 1
                while (maxOf(bounds.outWidth, bounds.outHeight) / (sample * 2) >= 320) sample *= 2
                return BitmapFactory.decodeFile(f.path, BitmapFactory.Options().apply { inSampleSize = sample })
            }
        }
    }
}

/** How big each part of the widget is, from the space (in dp) the launcher gives it. */
internal data class WidgetSize(val tall: Boolean, val art: Int, val play: Int, val side: Int, val titleSp: Float) {
    companion object {
        fun of(width: Int, height: Int): WidgetSize {
            if (height >= 150) { // two or more rows: cover and text on top, bigger buttons underneath
                val play = (height * 0.28f).toInt().coerceIn(48, 76)
                val art = minOf(height - play - 32, (width * 0.45f).toInt()).coerceAtLeast(56)
                return WidgetSize(true, art, play, play * 10 / 11, (art / 6f).coerceIn(15f, 22f))
            }
            // one row: grow with the height, but leave at least 90dp of width for the song name
            val scale = minOf((height - 20) / 64f, (width - 122) / 188f).coerceIn(0.7f, 1.8f)
            return WidgetSize(false, (64 * scale).toInt(), (44 * scale).toInt(), (40 * scale).toInt(), (14 * scale).coerceIn(13f, 20f))
        }
    }
}
