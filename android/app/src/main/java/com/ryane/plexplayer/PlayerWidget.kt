package com.ryane.plexplayer

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.os.Handler
import android.os.Looper
import android.widget.RemoteViews
import okhttp3.Request

/** Home-screen playback widget: art, title, artist, previous / play-pause / next. */
class PlayerWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) {
        render(context)
    }

    override fun onReceive(context: Context, intent: Intent) {
        when (intent.action) {
            ACT_TOGGLE -> PlayerHub.holder(context).toggle()
            ACT_NEXT -> PlayerHub.holder(context).next()
            ACT_PREV -> PlayerHub.holder(context).previous()
            else -> super.onReceive(context, intent)
        }
        if (intent.action in listOf(ACT_TOGGLE, ACT_NEXT, ACT_PREV)) render(context)
    }

    companion object {
        const val ACT_TOGGLE = "com.ryane.plexplayer.WIDGET_TOGGLE"
        const val ACT_NEXT = "com.ryane.plexplayer.WIDGET_NEXT"
        const val ACT_PREV = "com.ryane.plexplayer.WIDGET_PREV"

        private var artKey: String? = null
        private var artBmp: Bitmap? = null
        private var loadingKey: String? = null

        private fun pi(ctx: Context, action: String): PendingIntent =
            PendingIntent.getBroadcast(
                ctx, action.hashCode(), Intent(ctx, PlayerWidget::class.java).setAction(action),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )

        /** Call whenever the song or play state changes. */
        fun update(ctx: Context) = render(ctx.applicationContext)

        private fun render(ctx: Context) {
            val mgr = AppWidgetManager.getInstance(ctx)
            val ids = mgr.getAppWidgetIds(ComponentName(ctx, PlayerWidget::class.java))
            if (ids.isEmpty()) return
            val holder = PlayerHub.holder(ctx)
            val cur = holder.current
            val v = RemoteViews(ctx.packageName, R.layout.widget_player)
            v.setTextViewText(R.id.widget_title, cur?.title ?: "Nothing playing")
            v.setTextViewText(R.id.widget_artist, cur?.artist ?: "Tap to open")
            v.setImageViewResource(R.id.widget_play, if (holder.isPlaying) R.drawable.widget_pause else R.drawable.widget_play)
            v.setOnClickPendingIntent(R.id.widget_play, pi(ctx, ACT_TOGGLE))
            v.setOnClickPendingIntent(R.id.widget_next, pi(ctx, ACT_NEXT))
            v.setOnClickPendingIntent(R.id.widget_prev, pi(ctx, ACT_PREV))
            val open = PendingIntent.getActivity(
                ctx, 0, Intent(ctx, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            v.setOnClickPendingIntent(R.id.widget_root, open)
            val thumb = cur?.thumb
            val bmp = artBmp
            if (thumb != null && thumb == artKey && bmp != null) {
                v.setImageViewBitmap(R.id.widget_art, bmp)
            } else if (thumb != null && thumb != loadingKey) {
                loadingKey = thumb
                loadArt(ctx, thumb)
            }
            mgr.updateAppWidget(ids, v)
        }

        private fun loadArt(ctx: Context, thumb: String) {
            Thread {
                val bmp = runCatching {
                    val api = ApiProvider.get(ctx)
                    val url = api.artUrl(thumb, 200) + "&key=" + java.net.URLEncoder.encode(api.key, "UTF-8")
                    api.client.newCall(Request.Builder().url(url).build()).execute().use { r ->
                        BitmapFactory.decodeStream(r.body!!.byteStream())
                    }
                }.getOrNull()
                if (bmp != null) {
                    artBmp = bmp
                    artKey = thumb
                    Handler(Looper.getMainLooper()).post { render(ctx) }
                }
                loadingKey = null
            }.start()
        }
    }
}
