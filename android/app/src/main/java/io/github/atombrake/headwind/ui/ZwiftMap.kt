package io.github.atombrake.headwind.ui

import android.graphics.Bitmap
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.calculateCentroid
import androidx.compose.foundation.gestures.calculatePan
import androidx.compose.foundation.gestures.calculateZoom
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.BoxWithConstraintsScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Rect
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.input.pointer.positionChanged
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.Session
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlin.math.ln
import kotlin.math.roundToInt
import kotlin.math.tan

/** Web Mercator in degrees, with y down as on the screen. */
internal data class Mercator(val x: Double, val y: Double) {
    companion object {
        fun of(lat: Double, lng: Double) = Mercator(lng, -ln(tan(Math.PI / 4 + lat * Math.PI / 360)) * 180 / Math.PI)
        fun line(l: List<List<Double>>) = l.mapNotNull { if (it.size >= 2) of(it[0], it[1]) else null }
    }
}

/** The part of a Zwift world on the screen: [scale] pixels to a degree, with ([x], [y]) in the middle. */
internal class ZwiftView(private val width: Float, private val height: Float, val scale: Double, val x: Double, val y: Double) {
    fun screen(p: Mercator) = Offset((width / 2 + (p.x - x) * scale).toFloat(), (height / 2 + (p.y - y) * scale).toFloat())
}

/** Where the world and the track are, and how the view fits them. */
internal class ZwiftWorldBox(val sw: Mercator, val ne: Mercator) {
    val width = ne.x - sw.x
    val height = sw.y - ne.y

    /** The view at [zoom] (1 fits the track; the least shows all the world, the most is 8), kept to the world. */
    fun view(track: List<Mercator>, w: Float, h: Float, inset: Float, zoom: Float, centre: Mercator?): ZwiftView {
        val left = track.minOfOrNull { it.x } ?: sw.x
        val right = track.maxOfOrNull { it.x } ?: ne.x
        val top = track.minOfOrNull { it.y } ?: ne.y
        val bottom = track.maxOfOrNull { it.y } ?: sw.y
        val fit = minOf((w - 2 * inset) / (right - left).coerceAtLeast(0.002), (h - 2 * inset) / (bottom - top).coerceAtLeast(0.002))
        val scale = fit * zoom.toDouble().coerceIn(least(fit, w, h), MOST)
        val c = centre ?: Mercator((left + right) / 2, (top + bottom) / 2)
        return ZwiftView(w, h, scale, c.x.coerceIn(sw.x, ne.x), c.y.coerceIn(ne.y, sw.y))
    }

    private fun least(fit: Double, w: Float, h: Float) = minOf(1.0, minOf(w / width, h / height) / fit)

    companion object {
        const val MOST = 8.0

        /** Null for a world with no usable box. */
        fun of(bounds: List<List<Double>>): ZwiftWorldBox? {
            if (bounds.size != 2 || bounds.any { it.size != 2 }) return null
            return ZwiftWorldBox(Mercator.of(bounds[0][0], bounds[0][1]), Mercator.of(bounds[1][0], bounds[1][1])).takeIf { it.width > 0 && it.height > 0 }
        }
    }
}

/**
 * A virtual ride on the map of its Zwift world only, as on the web and the iPhone: there is no real place around it. It opens at the track.
 * Two fingers zoom and move it, and one finger moves it after a zoom. A double tap goes back to the track. [spot]: the point
 * that the charts show. [over] puts pins on it.
 */
@Composable
internal fun ZwiftActivityMap(
    detail: ActivityDetail, session: Session, picked: List<List<Double>> = emptyList(), spot: () -> List<Double>? = { null },
    over: @Composable BoxWithConstraintsScope.(ZwiftView) -> Unit = {},
) {
    val world = detail.zwiftWorld ?: return
    val box = remember(world) { ZwiftWorldBox.of(world.bounds) }
    if (box == null) {
        ActivityMap(detail.track.orEmpty(), Accent, picked = picked, spot = spot)
        return
    }
    val bitmap by produceState<Bitmap?>(null, world.url) {
        value = runCatching {
            val bytes = session.call { it.data(world.url.removePrefix("/api/v1/")) }
            withContext(Dispatchers.IO) { decodeAtMost(bytes, 3072) }    // the track is placed by the world's bounds, so any size does
        }.getOrNull()
    }
    val track = remember(detail.track) { Mercator.line(detail.track.orEmpty()) }
    val part = remember(picked) { Mercator.line(picked) }
    val accent = Accent
    val picksOut = Color(0xFF9C27B0)
    var zoom by remember(detail.id) { mutableFloatStateOf(1f) }
    var centre by remember(detail.id) { mutableStateOf<Mercator?>(null) }
    BoxWithConstraints(Modifier.fillMaxWidth().height(260.dp).clip(RoundedCornerShape(16.dp)).background(MaterialTheme.colorScheme.surfaceVariant).testTag("zwift-map")) {
        val w = constraints.maxWidth.toFloat()
        val h = constraints.maxHeight.toFloat()
        val inset = with(LocalDensity.current) { 20.dp.toPx() }
        val view = box.view(track, w, h, inset, zoom, centre)
        fun DrawScope.line(points: List<Mercator>, colour: Color, thick: Float) {
            val path = Path()
            points.forEachIndexed { i, p -> view.screen(p).let { if (i == 0) path.moveTo(it.x, it.y) else path.lineTo(it.x, it.y) } }
            drawPath(path, colour, style = Stroke(thick, cap = StrokeCap.Round, join = StrokeJoin.Round))
        }
        Canvas(
            Modifier.fillMaxSize()
                .pointerInput(box, track) { detectTapGestures(onDoubleTap = { zoom = 1f; centre = null }) }
                .pointerInput(box, track) {
                    awaitEachGesture {
                        awaitFirstDown(requireUnconsumed = false)
                        do {
                            val event = awaitPointerEvent()
                            val fingers = event.changes.count { it.pressed }
                            // One finger scrolls the page until the map is zoomed: then it moves the map
                            if (fingers > 1 || (fingers == 1 && zoom > 1.05f)) {
                                val now = box.view(track, w, h, inset, zoom, centre)
                                val by = event.calculatePan()
                                val grow = event.calculateZoom()
                                zoom = (zoom * grow).coerceIn(0.05f, ZwiftWorldBox.MOST.toFloat())
                                val then = box.view(track, w, h, inset, zoom, centre)
                                val at = event.calculateCentroid().takeIf { it != Offset.Unspecified } ?: Offset(w / 2, h / 2)
                                // The place under the fingers stays there
                                val dx = (at.x - w / 2) * (1 / now.scale - 1 / then.scale) - by.x / then.scale
                                val dy = (at.y - h / 2) * (1 / now.scale - 1 / then.scale) - by.y / then.scale
                                centre = Mercator((now.x + dx).coerceIn(box.sw.x, box.ne.x), (now.y + dy).coerceIn(box.ne.y, box.sw.y))
                                event.changes.forEach { if (it.positionChanged()) it.consume() }
                            }
                        } while (event.changes.any { it.pressed })
                    }
                },
        ) {
            bitmap?.let {
                val a = view.screen(Mercator(box.sw.x, box.ne.y))
                val b = view.screen(Mercator(box.ne.x, box.sw.y))
                val at = Rect(a, b)
                drawImage(it.asImageBitmap(), dstOffset = IntOffset(at.left.roundToInt(), at.top.roundToInt()), dstSize = IntSize(at.width.roundToInt(), at.height.roundToInt()))
            }
            if (track.size > 1) {
                line(track, Color.White.copy(alpha = 0.8f), 6.dp.toPx())
                line(track, accent, 4.dp.toPx())
            }
            part.firstOrNull()?.let {
                line(part, Color.White, 9.dp.toPx())
                line(part, picksOut, 5.dp.toPx())
                drawCircle(Color.White, 7.dp.toPx(), view.screen(it))
                drawCircle(picksOut, 5.dp.toPx(), view.screen(it))
            }
            spot()?.let { view.screen(Mercator.of(it[0], it[1])) }?.let {
                drawCircle(Color.White, 7.dp.toPx(), it)
                drawCircle(POINT, 5.dp.toPx(), it)
            }
        }
        over(view)
        Text(listOfNotNull(world.name, world.credit).joinToString(" · "), style = MaterialTheme.typography.labelSmall,
            modifier = Modifier.align(Alignment.BottomEnd).padding(6.dp).background(MaterialTheme.colorScheme.surface.copy(alpha = 0.8f), RoundedCornerShape(50)).padding(horizontal = 6.dp, vertical = 2.dp))
    }
}

