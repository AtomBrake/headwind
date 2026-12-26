package io.github.atombrake.headwind.ui

import android.graphics.Paint
import android.view.MotionEvent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectHorizontalDragGestures
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import io.github.atombrake.headwind.core.ActivityPath
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.CropEnd
import io.github.atombrake.headwind.core.CropEnds
import io.github.atombrake.headwind.core.CropPage
import io.github.atombrake.headwind.core.Sport
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.osmdroid.config.Configuration
import org.osmdroid.tileprovider.tilesource.XYTileSource
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.Projection
import org.osmdroid.views.overlay.Overlay
import org.osmdroid.views.overlay.Polyline
import kotlin.math.abs
import kotlin.math.hypot

@Serializable private class Cropped

private val CropEnd.colour get() = if (this == CropEnd.Start) Color(0xFF2E9E4F) else Color(0xFFD93025)

/**
 * Cut the start or the end off an activity, as the web's Crop page and the iPhone's screen: two ends to drag on the map and on the chart, with
 * buttons for an exact second. What is cut off is dashed on the map and shaded on the chart. The server works out the new figures and keeps the
 * full recording: Undo is in the activity's Changes card.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun CropScreen(activityId: String, sport: String?, onDone: () -> Unit) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    val path = ActivityPath.of(activityId) + "/crop"
    var ends by remember(activityId) { mutableStateOf<CropEnds?>(null) }
    var error by remember(activityId) { mutableStateOf<AppError?>(null) }
    var problem by remember { mutableStateOf<AppError?>(null) }
    var sending by remember { mutableStateOf(false) }

    suspend fun load() {
        try {
            ends = CropEnds(session.load<CropPage>(path))
            error = null
        } catch (e: AppError) {
            error = e
        }
    }

    fun move(which: CropEnd, to: Double) {
        if (!sending) ends = ends?.moved(which, to)
    }

    fun crop() {
        val now = ends ?: return
        if (sending) return
        sending = true
        scope.launch {
            try {
                // last: the server refuses a second crop after a lost reply, which would cut into what is left
                val body = buildJsonObject { put("start", now.start); put("end", now.end); put("last", now.page.last) }
                session.call { it.post<Cropped>(path, body, 120) }
                onDone()
            } catch (e: AppError) {
                problem = e
            } finally {
                sending = false
            }
        }
    }

    LaunchedEffect(activityId) { load() }
    BackHandler { if (!sending) onDone() }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text("Crop") },
            navigationIcon = { TextButton(onClick = onDone, enabled = !sending) { Text("Cancel") } },
            actions = {
                Button(onClick = ::crop, enabled = !sending && ends?.cutsSomething == true, modifier = Modifier.padding(end = 8.dp).testTag("crop-go")) {
                    Text(if (sending) "Cropping…" else "Crop")
                }
            },
        )
        val now = ends
        val failure = error
        if (now == null) {
            CenterMessage {
                if (failure == null) CircularProgressIndicator() else {
                    Text(failure.message)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            return@Column
        }
        Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            if (now.place(now.start) != null) CropMap(now, ::move)
            (now.page.v ?: now.page.hr)?.let { values ->
                val title = if (now.page.v == null) "Heart rate · bpm" else if (session.units.metric) "Speed · km/h" else "Speed · mph"
                CardContent(title) { CropChart(now, values, fromZero = now.page.v != null, ::move) }
            }
            Text(
                now.summary { m -> Sport.of(sport)?.let { session.units.distance(m, it) } ?: session.units.distance(m) },
                Modifier.testTag("crop-keeps"), style = MaterialTheme.typography.titleMedium,
            )
            CropEndRow("Starts at", CropEnd.Start, now, !sending, ::move)
            HorizontalDivider()
            CropEndRow("Finishes at", CropEnd.End, now, !sending, ::move)
            Text("Drag the two ends to the correct start and finish. Headwind calculates the figures, laps, best times and segments again from the " +
                "part that stays. It keeps the full recording, thus you can undo this in Changes.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
    problem?.let { failure ->
        AlertDialog(
            onDismissRequest = { problem = null },
            title = { Text("Headwind did not crop the activity") },
            text = { Text(failure.message) },
            confirmButton = { TextButton(onClick = { problem = null }) { Text("OK") } },
        )
    }
}

/** One end's time of day, with buttons to move it by a second or ten. */
@Composable
private fun CropEndRow(title: String, which: CropEnd, ends: CropEnds, enabled: Boolean, move: (CropEnd, Double) -> Unit) {
    Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(Modifier.fillMaxWidth()) {
            Text(title, Modifier.weight(1f), color = with(LocalStatus.current) { if (which == CropEnd.Start) good else bad })
            Text(ends.clock(ends[which]), Modifier.testTag("crop-${which.key}-at"), style = MaterialTheme.typography.titleMedium)
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            listOf(-10, -1, 1, 10).forEach { by ->
                val n = abs(by)
                OutlinedButton(
                    onClick = { move(which, ends[which] + by) }, enabled = enabled, contentPadding = PaddingValues(horizontal = 4.dp),
                    modifier = Modifier.weight(1f).semantics {
                        contentDescription = "$title: $n ${if (n == 1) "second" else "seconds"} ${if (by < 0) "earlier" else "later"}"
                    },
                ) { Text("${if (by < 0) "−" else "+"}$n s", maxLines = 1) }
            }
        }
    }
}

/** The speed (or heart rate) over the time, with what is cut off shaded and a handle at each end. */
@Composable
private fun CropChart(ends: CropEnds, values: List<Double?>, fromZero: Boolean, move: (CropEnd, Double) -> Unit) {
    val now by rememberUpdatedState(ends)
    val moveNow by rememberUpdatedState(move)
    val page = ends.page
    val span = maxOf(1.0, page.last - page.first)
    val lineColour = Accent
    val shade = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.35f)
    val line = remember(page) { LinePath() }
    Canvas(
        Modifier.fillMaxWidth().height(130.dp).testTag("crop-chart")
            .semantics { contentDescription = "Chart with the two ends of the crop. Use the buttons below it to move them." }
            .pointerInput(page) {
                val side = SIDE.toPx()
                fun x(s: Double) = side + ((s - page.first) / span * (size.width - 2 * side)).toFloat()
                var held: CropEnd? = null
                var from = 0.0
                var moved = 0f
                detectHorizontalDragGestures(
                    onDragStart = { at ->
                        // The nearest end within reach; where the two are together, the top half is the start's
                        val near = CropEnd.entries.map { it to abs(x(now[it]) - at.x) }.filter { it.second < 40.dp.toPx() }
                        held = if (near.size == 2 && abs(near[0].second - near[1].second) < 24.dp.toPx())
                            (if (at.y < size.height / 2) CropEnd.Start else CropEnd.End) else near.minByOrNull { it.second }?.first
                        from = held?.let { now[it] } ?: 0.0
                        moved = 0f
                    },
                    onDragEnd = { held = null },
                    onDragCancel = { held = null },
                ) { change, by ->
                    held?.let {
                        change.consume()
                        moved += by
                        moveNow(it, from + moved / (size.width - 2 * side) * span)
                    }
                }
            },
    ) {
        val side = SIDE.toPx()
        fun x(s: Double) = side + ((s - page.first) / span * (size.width - 2 * side)).toFloat()
        drawPath(line.of(size) { linePath(page.t, values, fromZero, size.height, ::x) }, lineColour, style = Stroke(1.5.dp.toPx()))
        drawRect(shade, Offset(x(page.first), 0f), Size(x(ends.start) - x(page.first), size.height))
        drawRect(shade, Offset(x(ends.end), 0f), Size(x(page.last) - x(ends.end), size.height))
        CropEnd.entries.forEach {
            val at = x(ends[it])
            val y = size.height * if (it == CropEnd.Start) 0.25f else 0.75f
            drawLine(it.colour, Offset(at, 0f), Offset(at, size.height), 2.dp.toPx())
            drawCircle(Color.White, 12.dp.toPx(), Offset(at, y))
            drawCircle(it.colour, 9.dp.toPx(), Offset(at, y))
        }
    }
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
        Text(ends.clock(page.first).take(5), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(ends.clock(page.last).take(5), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** Room for a handle at each edge of the chart. */
private val SIDE = 14.dp

/** The chart's line, kept while its size stays: it does not change during a drag. */
private class LinePath {
    private var size: Size? = null
    private var path = Path()

    fun of(size: Size, make: () -> Path): Path {
        if (size != this.size) { path = make(); this.size = size }
        return path
    }
}

private fun linePath(t: List<Double>, values: List<Double?>, fromZero: Boolean, height: Float, x: (Double) -> Float): Path {
    val known = values.filterNotNull()
    val path = Path()
    val top = known.maxOrNull() ?: return path
    val bottom = if (fromZero) 0.0 else known.min()
    val range = maxOf(top - bottom, 0.1)
    var drawing = false
    t.zip(values).forEach { (s, value) ->
        if (value == null) { drawing = false; return@forEach }
        val y = height - 2 - ((value - bottom) / range * (height - 4)).toFloat()
        if (drawing) path.lineTo(x(s), y) else path.moveTo(x(s), y)
        drawing = true
    }
    return path
}

/** The track, what is cut off dashed, and a dot at each end to drag. */
@Composable
private fun CropMap(ends: CropEnds, move: (CropEnd, Double) -> Unit) {
    val moveNow by rememberUpdatedState(move)
    val colour = Accent.toArgb()
    val drawn = remember { CropOverlays { which, to -> moveNow(which, to) } }
    AndroidView(
        modifier = Modifier.fillMaxWidth().height(280.dp).clip(RoundedCornerShape(16.dp)).testTag("crop-map"),
        factory = { ctx ->
            Configuration.getInstance().userAgentValue = "Headwind Android (https://github.com/AtomBrake/headwind)"
            MapView(ctx).apply {
                setTileSource(XYTileSource("Headwind CyclOSM", 0, 20, 256, ".png", arrayOf("https://a.tile-cyclosm.openstreetmap.fr/cyclosm/"),
                    "CyclOSM · © OpenStreetMap contributors"))
                setMultiTouchControls(true)
                drawn.addTo(this, colour)
                val all = ends.line(ends.page.first, ends.page.last).map { GeoPoint(it[0], it[1]) }
                if (all.isNotEmpty()) {
                    val box = BoundingBox(all.maxOf { it.latitude } + 0.0005, all.maxOf { it.longitude } + 0.0005,
                        all.minOf { it.latitude } - 0.0005, all.minOf { it.longitude } - 0.0005)
                    // Once it has a size: osmdroid's zoomToBoundingBox never returns on a map that hasn't been laid out (see ActivityMap)
                    addOnFirstLayoutListener { _, _, _, _, _ -> zoomToBoundingBox(box, false, 64) }
                }
            }
        },
        update = { map -> drawn.show(map, ends) },
        onRelease = { it.onDetach() },
    )
    Text("CyclOSM · © OpenStreetMap contributors · map tiles need a connection", style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}

/** The lines of the crop on the map, and its dots: a finger that lands on one drags it and not the map. */
private class CropOverlays(private val move: (CropEnd, Double) -> Unit) {
    /** Drawn as one path: osmdroid else draws each piece between two points alone, and the dashes start again at each. */
    private val cut = List(2) { Polyline(null, true) }
    private val cutCase = List(2) { Polyline() }
    private val kept = Polyline()
    private var ends: CropEnds? = null

    fun addTo(map: MapView, colour: Int) {
        val dp = map.context.resources.displayMetrics.density
        fun Polyline.style(c: Int, width: Float, dashed: Boolean = false) = outlinePaint.run {
            color = c
            strokeWidth = width * dp
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
            if (dashed) pathEffect = android.graphics.DashPathEffect(floatArrayOf(6 * dp, 11 * dp), 0f)
        }
        cutCase.forEach { it.style(android.graphics.Color.argb(140, 0, 0, 0), 6f) }
        cut.forEach { it.style(android.graphics.Color.WHITE, 4f, dashed = true) }
        kept.style(colour, 4f)
        // A tap on a line would open osmdroid's bubble
        (cutCase + cut + kept).forEach { line -> line.setOnClickListener { _, _, _ -> false }; map.overlays.add(line) }
        map.overlays.add(Dots(dp))
    }

    fun show(map: MapView, now: CropEnds) {
        if (now == ends) return
        ends = now
        fun points(from: Double, to: Double) = now.line(from, to).map { GeoPoint(it[0], it[1]) }
        listOf(points(now.page.first, now.start), points(now.end, now.page.last)).forEachIndexed { i, line ->
            cut[i].setPoints(line)
            cutCase[i].setPoints(line)
        }
        kept.setPoints(points(now.start, now.end))
        map.invalidate()
    }

    private inner class Dots(private val dp: Float) : Overlay() {
        private val fill = Paint(Paint.ANTI_ALIAS_FLAG)
        private var held: CropEnd? = null
        /** From the finger to the middle of the dot, so that it does not jump under the finger. */
        private var gripX = 0f
        private var gripY = 0f

        private fun at(which: CropEnd, projection: Projection): android.graphics.Point? =
            ends?.let { it.place(it[which]) }?.let { projection.toPixels(GeoPoint(it[0], it[1]), null) }

        override fun draw(canvas: android.graphics.Canvas, projection: Projection) {
            CropEnd.entries.forEach { which ->
                val p = at(which, projection) ?: return@forEach
                fill.color = android.graphics.Color.WHITE
                canvas.drawCircle(p.x.toFloat(), p.y.toFloat(), 12 * dp, fill)
                fill.color = which.colour.toArgb()
                canvas.drawCircle(p.x.toFloat(), p.y.toFloat(), 9 * dp, fill)
            }
        }

        override fun onTouchEvent(event: MotionEvent, map: MapView): Boolean {
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    val near = CropEnd.entries.mapNotNull { which -> at(which, map.projection)?.let { Triple(which, it.x - event.x, it.y - event.y) } }
                        .minByOrNull { hypot(it.second, it.third) }?.takeIf { hypot(it.second, it.third) < 28 * dp } ?: return false
                    held = near.first
                    gripX = near.second
                    gripY = near.third
                    map.parent?.requestDisallowInterceptTouchEvent(true)        // the page must not scroll with it
                    return true
                }
                MotionEvent.ACTION_MOVE -> {
                    val which = held ?: return false
                    val now = ends ?: return true
                    val x = event.x + gripX
                    val y = event.y + gripY
                    val to = map.projection.fromPixels(x.toInt(), y.toInt())
                    val beside = map.projection.fromPixels((x + 16 * dp).toInt(), y.toInt())
                    val reach = GeoPoint(to.latitude, to.longitude).distanceToAsDouble(beside)
                    now.secondNear(which, to.latitude, to.longitude, reach)?.let { move(which, it) }
                    return true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> if (held != null) { held = null; return true }
            }
            return held != null
        }
    }
}
