package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.awaitHorizontalTouchSlopOrCancellation
import androidx.compose.foundation.gestures.horizontalDrag
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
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
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.SegmentEffortPage
import io.github.atombrake.headwind.core.Units
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Polyline
import kotlin.math.abs

/**
 * One effort on a segment beside another (GET /api/v1/segments/<id>/efforts/<effort>, api 40), as its web page and the iPhone's: who finished
 * ahead and where the most was gained and lost, the figures of both, the stops, the line of the segment with the stops on it, and the gap,
 * speed (or pace), heart rate and power along it. A finger on a chart marks the same place on each one, and the map shows where each athlete
 * was at that moment.
 */
@Composable
fun SegmentEffortScreen(segmentId: Int, effortId: Int, name: String, onBack: () -> Unit) {
    val session = LocalSession.current
    var page by remember(effortId) { mutableStateOf<SegmentEffortPage?>(null) }
    var error by remember(effortId) { mutableStateOf<AppError?>(null) }
    /** The effort to compare with; null for the one that the server selects. */
    var with by remember(effortId) { mutableStateOf<Int?>(null) }
    /** Metres along the segment, under the finger. */
    var at by remember(effortId) { mutableStateOf<Double?>(null) }
    var opened by remember(effortId) { mutableStateOf<ActivityItem?>(null) }
    val scroll = rememberScrollState()

    opened?.let { item ->
        ActivityDetailScreen(item, onBack = { opened = null }, onDeleted = { onBack() })
        return
    }

    suspend fun load() {
        try {
            page = session.load("segments/$segmentId/efforts/$effortId", with?.let { mapOf("with" to "$it") } ?: emptyMap())
            error = null
        } catch (e: AppError) {
            error = e
        }
    }
    LaunchedEffect(effortId, with) { load() }
    BackHandler(onBack = onBack)
    val units = session.units
    val colours = listOf(Accent, PersonColour.of("blue", Accent))
    val faint = MaterialTheme.colorScheme.onSurfaceVariant

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(page?.segment?.name ?: name, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
        val p = page
        if (p == null) NotLoaded(error, ::load)
        else CardPage(::load, Modifier.testTag("effort-screen"), scroll) {
            error?.let { Text("Could not refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
            CardContent("") {
                p.summary?.let { Text(it, style = MaterialTheme.typography.titleMedium) }
                gainedAndLost(p, units).forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
                p.notes.forEach { Text(it, style = MaterialTheme.typography.bodySmall, color = faint) }
                if (p.choices.isNotEmpty()) CompareWith(p) { with = it; at = null }
            }
            CardContent("") {
                Row(Modifier.fillMaxWidth()) {
                    Text("", Modifier.width(120.dp))
                    p.efforts.forEachIndexed { i, e ->
                        Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically) {
                            Dot(colours[i % 2])
                            Text("  ${e.label}", style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        }
                    }
                }
                effortFigures(p, units).forEach { (label, values) -> TogetherRow(label, values) }
                p.efforts.forEach { e ->
                    HorizontalDivider()
                    Row(Modifier.fillMaxWidth().clickable {
                        opened = ActivityItem(id = e.activityId, name = e.activityName, sport = e.sport, date = e.date.orEmpty(), rider = e.rider, own = e.own)
                    }.padding(vertical = 4.dp).testTag("effort-activity"), verticalAlignment = Alignment.CenterVertically) {
                        Column(Modifier.weight(1f)) {
                            Text(e.activityName ?: "Activity", style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                            Text("Activity · ${e.label}", style = MaterialTheme.typography.bodySmall, color = faint)
                        }
                        Text("›", color = faint)
                    }
                }
            }
            p.efforts.filter { it.stops.isNotEmpty() }.forEach { e ->
                CardContent(if (p.efforts.size == 1) "Stops" else "Stops · ${e.label}") {
                    e.stops.forEach { s ->
                        Row(Modifier.fillMaxWidth().testTag("effort-stop")) {
                            Text(stopPlace(s, units), Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                            Text(Units.clock(s.secs), style = MaterialTheme.typography.titleSmall)
                        }
                    }
                }
            }
            if (p.line != null || p.efforts.any { it.stops.isNotEmpty() }) EffortMap(p, at?.let(p::placeAt), colours)
            EffortCharts(p, units, colours, at) { at = it }
        }
    }
}

/** "You gained the most from 0.20 km to 0.40 km: 12 s.", then the same for the time lost. */
internal fun gainedAndLost(p: SegmentEffortPage, units: Units): List<String> {
    val who = p.efforts.firstOrNull()?.let { if (it.own == true) "You" else it.rider ?: "The athlete" } ?: "You"
    fun line(word: String, s: SegmentEffortPage.Section) =
        "$who $word the most from ${units.segmentDistance(s.fromM)} to ${units.segmentDistance(s.toM)}: ${s.text ?: Units.clock(s.secs)}."
    return listOfNotNull(p.gained?.let { line("gained", it) }, p.lost?.let { line("lost", it) })
}

/** "At 0.21 km, after 0:20". */
internal fun stopPlace(s: SegmentEffortPage.Stop, units: Units): String =
    listOfNotNull(s.atM?.let { "At ${units.segmentDistance(it)}" }, "after ${Units.clock(s.fromS)}").joinToString(", ")

/** The rows of the table: a value for each effort, or null for none. */
internal fun effortFigures(p: SegmentEffortPage, units: Units): List<Pair<String, List<String?>>> = buildList {
    add("Time" to p.efforts.map { (if (it.approx == true) "≈ " else "") + Units.clock(it.elapsedS) + if (it.pr == true) " PR" else "" })
    add("Stopped" to p.efforts.map { e -> e.stoppedS?.let { if (it > 0) Units.clock(it) else "No stops" } })
    if (p.efforts.any { (it.stoppedS ?: 0.0) > 0 }) add("Without the stops" to p.efforts.map { e -> e.withoutStopsS?.let { Units.clock(it) } })
    add((if (p.segment.rate == "speed") "Avg speed" else "Avg pace") to p.efforts.map { e -> e.avgSpeedMps?.let { units.rate(it, p.segment.rate) } })
    if (p.efforts.any { it.avgHr != null }) add("Avg heart rate" to p.efforts.map { e -> e.avgHr?.let { "${Units.whole(it)} bpm" } })
    if (p.efforts.any { it.avgPowerW != null }) add("Avg power" to p.efforts.map { e -> e.avgPowerW?.let { "${Units.whole(it)} W" } })
}

@Composable
private fun Dot(colour: Color) = Box(Modifier.size(10.dp).clip(CircleShape).background(colour))

/** The menu of efforts to compare with, in the groups of the server. */
@Composable
private fun CompareWith(p: SegmentEffortPage, onPick: (Int) -> Unit) {
    var open by remember { mutableStateOf(false) }
    val now = p.efforts.getOrNull(1)?.id
    Box {
        OutlinedButton(onClick = { open = true }, Modifier.testTag("compare-with")) {
            Text(p.choices.firstOrNull { it.id == now }?.let { "Compared with ${it.label}" } ?: "Compare with", maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            p.choices.forEachIndexed { i, c ->
                if (i == 0 || p.choices[i - 1].group != c.group) Text(c.group, Modifier.padding(horizontal = 12.dp, vertical = 6.dp),
                    style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                DropdownMenuItem(text = { Text(c.label) }, onClick = { open = false; onPick(c.id) })
            }
        }
    }
}

@Composable
private fun EffortCharts(p: SegmentEffortPage, units: Units, colours: List<Color>, at: Double?, onAt: (Double) -> Unit) {
    val metric = units.metric
    val style = p.segment.rate
    p.aheadS?.let { ahead ->
        CardContent("Ahead or behind · seconds") {
            EffortChart(p, units, colours, listOf(ahead), at, onAt, gap = true) { v ->
                if (v == 0.0) "0" else (if (v > 0) "+" else "−") + Units.number(abs(v), if (abs(v) % 1.0 == 0.0) 0 else 1)
            }
            val first = p.efforts.firstOrNull()
            Text("Above 0, ${if (first?.own == true) "you were" else (first?.rider ?: "the athlete") + " was"} ahead.",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
    if (p.efforts.any { it.speed != null }) {
        val pace = style == "pace" || style == "swim"
        CardContent(when (style) {
            "pace" -> "Pace · ${if (metric) "/km" else "/mi"}"
            "swim" -> "Pace · ${if (metric) "/100m" else "/100yd"}"
            else -> "Speed · ${if (metric) "km/h" else "mph"}"
        }) {
            EffortChart(p, units, colours, p.efforts.map { e -> e.speed.orEmpty().map { rate(it, style, metric) } }, at, onAt, pace = pace) {
                if (pace) Units.clock(it) else Units.number(it, 1)
            }
        }
    }
    if (p.efforts.any { it.hr != null }) CardContent("Heart rate · bpm") {
        EffortChart(p, units, colours, p.efforts.map { it.hr.orEmpty() }, at, onAt) { Units.whole(it) }
    }
    if (p.efforts.any { it.power != null }) CardContent("Power · W") {
        EffortChart(p, units, colours, p.efforts.map { it.power.orEmpty() }, at, onAt) { Units.whole(it) }
    }
}

/**
 * One value along the segment, a line for each effort, broken where a recording has nothing. Pace reads faster at the top, and stops a little
 * past the slowest 5 %, as on the web: it is drawn as its negative. [gap]: one line, green above 0 and red below.
 */
@Composable
private fun EffortChart(
    p: SegmentEffortPage, units: Units, colours: List<Color>, lines: List<List<Double?>>, at: Double?, onAt: (Double) -> Unit,
    pace: Boolean = false, gap: Boolean = false, text: (Double) -> String,
) {
    val all = lines.flatten().filterNotNull().sorted()
    val end = p.gridM.lastOrNull() ?: 0.0
    if (all.isEmpty() || end <= 0) {
        Text("Nothing recorded.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        return
    }
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    val place = at?.let(p::placeAt)
    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
        lines.forEachIndexed { i, vs ->
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                if (!gap) {
                    Dot(colours[i % 2])
                    Text(p.efforts[i].label, style = MaterialTheme.typography.labelSmall, color = faint)
                }
                if (place != null) Text(vs.getOrNull(place)?.let(text) ?: "–", style = MaterialTheme.typography.labelMedium)
            }
        }
        Text(at?.let { "at ${units.segmentDistance(it)}" } ?: if (gap) "Drag along a chart to read a place." else "",
            style = MaterialTheme.typography.labelSmall, color = faint)
    }
    val slowest = if (pace) all[minOf(all.size - 1, (all.size * 0.95).toInt())] * 1.15 else 0.0
    val sign = if (pace) -1 else 1
    var lo = if (pace) -slowest else if (gap) minOf(0.0, all.first()) else all.first()
    var hi = if (pace) -all.first() else if (gap) maxOf(0.0, all.last()) else all.last()
    if (hi - lo < 1) { lo -= 0.5; hi += 0.5 }
    val yTicks = if (pace) timeTicks(-hi, -lo).map { -it } else ticks(lo, hi)
    var left by remember { mutableStateOf(0f) }
    var width by remember { mutableStateOf(1f) }
    Chart(
        lo, hi, yTicks, { text(it * sign) }, listOf(0.0, 0.5, 1.0).map { it to units.segmentDistance(it * end) },
        Modifier.testTag("effort-chart").pointerInput(p) {
            awaitEachGesture {                                  // sideways only, thus the page still scrolls
                val down = awaitFirstDown(requireUnconsumed = false)
                fun read(x: Float) = onAt(((x - left) / width).toDouble().coerceIn(0.0, 1.0) * end)
                val drag = awaitHorizontalTouchSlopOrCancellation(down.id) { change, _ -> change.consume(); read(change.position.x) }
                if (drag != null) horizontalDrag(drag.id) { it.consume(); read(it.position.x) }
            }
        },
    ) { plot ->
        left = plot.x(0.0)
        width = plot.width
        lines.forEachIndexed { i, vs ->
            /** The parts without a break, as points of the chart. */
            val runs = mutableListOf(mutableListOf<Pair<Double, Double>>())
            vs.forEachIndexed { k, v ->
                if (v == null || k >= p.gridM.size) runs.add(mutableListOf())
                else runs.last().add(p.gridM[k] / end to (v * sign).coerceIn(lo, hi))
            }
            runs.filter { it.size > 1 }.forEach { run ->
                fun path(value: (Double) -> Double) = Path().apply {
                    run.forEachIndexed { k, (x, v) -> plot.at(x, value(v)).let { if (k == 0) moveTo(it.x, it.y) else lineTo(it.x, it.y) } }
                }
                if (gap) listOf<Pair<Color, (Double) -> Double>>(GOOD to { it.coerceAtLeast(0.0) }, BEHIND to { it.coerceAtMost(0.0) }).forEach { (colour, value) ->
                    drawPath(path(value).apply {
                        lineTo(plot.x(run.last().first), plot.y(0.0))
                        lineTo(plot.x(run.first().first), plot.y(0.0))
                        close()
                    }, colour.copy(alpha = 0.3f))
                }
                drawPath(path { it }, if (gap) faint else colours[i % 2], style = Stroke(1.5.dp.toPx()))
            }
        }
        at?.let { drawLine(faint, Offset(plot.x(it / end), plot.ceiling), Offset(plot.x(it / end), plot.floor), 1.dp.toPx()) }
    }
}

/** The line of the segment, never a friend's own track, with the stops and, after a touch on a chart, where each athlete was. */
@Composable
private fun EffortMap(p: SegmentEffortPage, place: Int?, colours: List<Color>) {
    fun point(l: List<Double>?) = l?.takeIf { it.size >= 2 }?.let { GeoPoint(it[0], it[1]) }
    val now = place?.let { p.efforts.firstOrNull()?.secs?.getOrNull(it) }
    val dots = if (now == null) emptyList() else p.efforts.mapIndexedNotNull { i, e ->
        (if (i == 0) place else e.placeAfter(now))?.let { point(p.line?.getOrNull(it)) }?.let { MapDot(it, colours[i % 2].toArgb()) }
    }
    androidx.compose.runtime.key(p) {
        AndroidView(
            modifier = Modifier.fillMaxWidth().height(260.dp).clip(RoundedCornerShape(16.dp)).testTag("effort-map"),
            factory = { ctx ->
                MapView(ctx).apply {
                    useHeadwindTiles()
                    val line = p.line.orEmpty().mapNotNull(::point)
                    if (line.size > 1) {
                        overlays.add(Polyline().apply {
                            setPoints(line)
                            outlinePaint.color = Color(0xFF64748B).toArgb()
                            outlinePaint.strokeWidth = 5 * ctx.resources.displayMetrics.density
                            outlinePaint.strokeCap = android.graphics.Paint.Cap.ROUND
                        })
                        overlays.add(MapDot(line.first(), GOOD.toArgb()))
                        overlays.add(MapDot(line.last(), Color(0xFF212529).toArgb()))
                    }
                    val stops = p.efforts.flatMapIndexed { i, e -> e.stops.mapNotNull { s -> point(s.point)?.let { Triple(it, Units.clock(s.secs), colours[i % 2].toArgb()) } } }
                    stops.forEach { (where, length, colour) -> overlays.add(StopLabel(where, length, colour)) }
                    val fit = line + stops.map { it.first }
                    if (fit.isNotEmpty()) fitTo(fit)
                }
            },
            update = { map ->
                (map.tag as? List<*>)?.let { map.overlays.removeAll(it.toSet()) }
                map.overlays.addAll(dots)
                map.tag = dots
                map.invalidate()
            },
            onRelease = { it.onDetach() },
        )
    }
    MapCredit()
}

/** How long an athlete stopped, in a white label with an edge in the athlete's colour, above the place. */
private class StopLabel(private val at: GeoPoint, private val text: String, private val colour: Int) : org.osmdroid.views.overlay.Overlay() {
    private val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
    override fun draw(canvas: android.graphics.Canvas, projection: org.osmdroid.views.Projection) {
        val xy = projection.toPixels(at, null)
        val dp = android.content.res.Resources.getSystem().displayMetrics.density
        paint.textSize = 12 * dp
        paint.textAlign = android.graphics.Paint.Align.CENTER
        val half = paint.measureText(text) / 2 + 7 * dp
        val box = android.graphics.RectF(xy.x - half, xy.y - 10 * dp, xy.x + half, xy.y + 10 * dp)
        paint.style = android.graphics.Paint.Style.FILL
        paint.color = android.graphics.Color.WHITE
        canvas.drawRoundRect(box, 10 * dp, 10 * dp, paint)
        paint.style = android.graphics.Paint.Style.STROKE
        paint.strokeWidth = 2 * dp
        paint.color = colour
        canvas.drawRoundRect(box, 10 * dp, 10 * dp, paint)
        paint.style = android.graphics.Paint.Style.FILL
        paint.color = android.graphics.Color.BLACK
        canvas.drawText(text, xy.x.toFloat(), xy.y + 4.3f * dp, paint)
    }
}
