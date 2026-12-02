package com.ryane.plexplayer

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.dp
import androidx.compose.material3.MaterialTheme

/** Plexamp-style seek bar: the song's loudness shape, played part in the accent colour. Tap or drag to seek. */
@Composable
fun WaveformSeek(points: List<Float>, progress: Float, onSeek: (Float) -> Unit, onSeekFinished: () -> Unit) {
    val played = MaterialTheme.colorScheme.primary
    val rest = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.35f)
    Canvas(
        Modifier.fillMaxWidth().height(72.dp)
            .pointerInput(Unit) {
                detectTapGestures { o -> onSeek((o.x / size.width).coerceIn(0f, 1f)); onSeekFinished() }
            }
            .pointerInput(Unit) {
                detectHorizontalDragGestures(
                    onDragEnd = { onSeekFinished() },
                    onHorizontalDrag = { change, _ -> onSeek((change.position.x / size.width).coerceIn(0f, 1f)) },
                )
            },
    ) {
        val n = points.size.coerceAtLeast(1)
        val w = size.width / n
        val mid = size.height / 2
        val maxH = size.height / 2 - 2.dp.toPx()
        // thin centre line, like Plexamp
        drawLine(rest, Offset(0f, mid), Offset(size.width, mid), strokeWidth = 1.dp.toPx())
        points.forEachIndexed { i, p ->
            val h = (p.coerceIn(0f, 1f) * maxH).coerceAtLeast(1.dp.toPx())
            val x = i * w + w / 2
            val c: Color = if ((i + 0.5f) / n <= progress) played else rest
            drawLine(c, Offset(x, mid - h), Offset(x, mid + h), strokeWidth = (w * 0.8f).coerceAtLeast(1f))
        }
    }
}
