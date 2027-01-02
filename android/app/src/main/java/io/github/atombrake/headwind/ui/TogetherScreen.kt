package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.background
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
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.ActivityPath
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.ChartPlace
import io.github.atombrake.headwind.core.Together
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.launch
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Polyline

/** A person's colour, as the server names it (whose.colours: the owner's "accent", everyone else's one of a few, the web's own), the same
 * wherever they are drawn: the activity's map, the compare screen, and on the web the heatmap. */
object PersonColour {
    fun of(name: String?, accent: Color): Color = when (name) {
        "blue" -> Color(0xFF3B82F6)
        "green" -> Color(0xFF16A34A)
        "pink" -> Color(0xFFDB2777)
        "yellow" -> Color(0xFFCA8A04)
        "violet" -> Color(0xFF7C3AED)
        "teal" -> Color(0xFF0D9488)
        "sky" -> Color(0xFF0284C7)
        "lime" -> Color(0xFF65A30D)
        "purple" -> Color(0xFF9333EA)
        "red" -> Color(0xFFEF4444)
        "grey" -> Color(0xFF64748B)
        else -> accent
    }
}

/** "30 min", "1 h 10". */
internal fun togetherDuration(s: Double): String {
    val m = Math.round(s / 60).toInt()
    return if (m >= 60) "%d h %02d".format(m / 60, m % 60) else "$m min"
}

/**
 * An activity done with someone side by side with theirs (GET /api/v1/activities/<id>/together/<other>, api 11), as the web's compare view
 * and the iPhone's: the time together, each one's distance, speed or pace and heart rate over it, both tracks on a map (bold where they were
 * together, theirs as beads over this one's), and their speed and heart rate along the way against the time of day, the times apart shaded.
 */
@Composable
fun TogetherScreen(activityId: String, other: ActivityDetail.DoneWith, onBack: () -> Unit) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var data by remember(activityId, other.activityId) { mutableStateOf<Together?>(null) }
    var error by remember(activityId, other.activityId) { mutableStateOf<AppError?>(null) }
    suspend fun load() {
        try {
            data = session.load("${ActivityPath.of(activityId)}/together/${other.activityId}")
            error = null
        } catch (e: AppError) {
            error = e
        }
    }
    LaunchedEffect(activityId, other.activityId) { load() }
    BackHandler(onBack = onBack)
    val accent = Accent
    val units = session.units

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text("Together with ${other.rider ?: "a friend"}") },
            navigationIcon = { TextButton(onClick = onBack) { Text("Back") } },
        )
        val t = data
        when {
            t == null && error == null -> CenterMessage { CircularProgressIndicator() }
            t == null -> CenterMessage {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Could not load the comparison")
                    Text(error?.message.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            else -> Column(
                Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp).testTag("together-screen"),
                verticalArrangement = Arrangement.spacedBy(12.dp),
            ) {
                val colours = t.people.map { PersonColour.of(it.colour, accent) }
                CardContent("Together for ${togetherDuration(t.sharedS)}") {
                    val spans = t.stretches.map { "${t.clock(it.fromS)}–${t.clock(it.toS)}" }
                    val one = t.stretches.firstOrNull()?.let { "From ${t.clock(it.fromS)} to ${t.clock(it.toS)}." }.orEmpty()
                    Text((if (spans.size == 1) one else "${spans.size} stretches: ${spans.joinToString(", ")}. The shaded parts of the charts show the time apart.") +
                        " The numbers are only for the time together.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                CardContent("Side by side") {
                    Row(Modifier.fillMaxWidth()) {
                        Text("", Modifier.width(120.dp))
                        t.people.forEachIndexed { i, p ->
                            Row(Modifier.weight(1f), verticalAlignment = Alignment.CenterVertically) {
                                Box(Modifier.size(10.dp).clip(CircleShape).background(colours[i]))
                                Text("  ${p.rider ?: "?"}", style = MaterialTheme.typography.titleSmall, maxLines = 1)
                            }
                        }
                    }
                    TogetherRow("Distance", t.people.map { p -> p.distM?.let { units.distance(it) } })
                    TogetherRow(if (t.style == "speed" || t.style == null) "Avg speed" else "Avg pace", t.people.map { p ->
                        p.avgMps?.let { when (t.style) { "pace" -> units.pace(it); "swim" -> units.swimPace(it); else -> units.speed(it) } }
                    })
                    TogetherRow("Avg heart rate", t.people.map { p -> p.avgHr?.let { "${Units.whole(it)} bpm" } })
                    TogetherRow("Max heart rate", t.people.map { p -> p.maxHr?.let { "${Units.whole(it)} bpm" } })
                }
                // The second that a finger on a chart showed last: on the two charts and on the map
                val point = remember(t) { mutableStateOf<Double?>(null) }
                TogetherMap(t, colours, point)
                val metric = units.metric
                val title = when (t.style) {
                    "pace" -> "Pace · ${if (metric) "/km" else "/mi"}"
                    "swim" -> "Pace · ${if (metric) "/100m" else "/100yd"}"
                    else -> "Speed · ${if (metric) "km/h" else "mph"}"
                }
                CardContent(title) {
                    TogetherChart(t, colours, t.people.map { p -> p.speed.map { v -> rate(v, t.style, metric) } }, point, pace = t.style == "pace" || t.style == "swim",
                        decimals = 1, hint = true)
                }
                CardContent("Heart rate · bpm") {
                    if (t.people.any { it.hr != null }) TogetherChart(t, colours, t.people.map { it.hr ?: emptyList() }, point, pace = false)
                    else Text("No heart rate data in the two recordings.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

@Composable
internal fun TogetherRow(label: String, values: List<String?>) {
    Row(Modifier.fillMaxWidth().padding(top = 6.dp)) {
        Text(label, Modifier.width(120.dp), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        values.forEach { Text(it ?: "–", Modifier.weight(1f)) }
    }
}

/** Speed in the athlete's units, or seconds per km / mile (100 m swimming); null standing about, as the web's chart leaves it out. */
internal fun rate(mps: Double?, style: String?, metric: Boolean): Double? = when {
    mps == null -> null
    style == "pace" -> if (mps >= 0.5) (if (metric) 1000.0 else 1609.344) / mps else null
    style == "swim" -> if (mps >= 0.2) (if (metric) 100.0 else 91.44) / mps else null
    else -> mps * (if (metric) 3.6 else 2.236936)
}

/** Both tracks, each faint all the way and bold where they were together; the second as beads over the first. A dot shows where each was at the
 * second that the charts show. */
@Composable
private fun TogetherMap(t: Together, colours: List<Color>, point: MutableState<Double?>) {
    val dots = remember { PointDots() }
    AndroidView(
        modifier = Modifier.fillMaxWidth().height(260.dp).clip(RoundedCornerShape(16.dp)).testTag("together-map"),
        factory = { ctx ->
            MapView(ctx).apply {
                useHeadwindTiles()
                val inside = mutableListOf<GeoPoint>()
                t.people.forEachIndexed { i, p ->
                    val c = colours[i].toArgb()
                    overlays.add(Polyline().apply {
                        setPoints(p.track.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null })
                        outlinePaint.color = android.graphics.Color.argb(90, android.graphics.Color.red(c), android.graphics.Color.green(c), android.graphics.Color.blue(c))
                        outlinePaint.strokeWidth = 3 * ctx.resources.displayMetrics.density
                    })
                    var run = mutableListOf<GeoPoint>()
                    fun flush() {
                        if (run.size > 1) overlays.add(Polyline().apply {
                            setPoints(run)
                            outlinePaint.color = c
                            outlinePaint.strokeWidth = (if (i == 0) 4 else 5) * ctx.resources.displayMetrics.density
                            if (i > 0) {
                                outlinePaint.strokeCap = android.graphics.Paint.Cap.ROUND
                                outlinePaint.strokeJoin = android.graphics.Paint.Join.ROUND
                                outlinePaint.pathEffect = android.graphics.DashPathEffect(floatArrayOf(1f, 9 * ctx.resources.displayMetrics.density), 0f)
                            }
                        })
                        run = mutableListOf()
                    }
                    p.track.forEachIndexed { k, pt ->
                        if (pt.size >= 2 && k < p.trackS.size && t.together(p.trackS[k])) {
                            GeoPoint(pt[0], pt[1]).also { run.add(it); inside.add(it) }
                        } else flush()
                    }
                    flush()
                }
                val fit = inside.ifEmpty { t.people.flatMap { p -> p.track.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null } } }
                if (fit.isNotEmpty()) fitTo(fit)
            }
        },
        update = { map -> dots.show(map, t.people.mapIndexed { i, p -> point.value?.let { t.spot(p, it) } to colours[i] }) },
        onRelease = { it.onDetach() },
    )
    MapCredit()
}

/** One value of both along the way against the time of day, a line each in their colour, broken where they weren't recording, the times
 * apart shaded. Pace reads faster at the top and stops a little past the slowest 5 %, as on the web. A finger on it sets [point], and the two
 * charts show the values of both then. [decimals]: of those values. [hint]: say so before the first touch. */
@Composable
private fun TogetherChart(t: Together, colours: List<Color>, values: List<List<Double?>>, point: MutableState<Double?>, pace: Boolean, decimals: Int = 0, hint: Boolean = false) {
    val all = values.flatten().filterNotNull().sorted()
    if (all.isEmpty() || t.grid.size < 2) {
        Text("Nothing recorded.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        return
    }
    val lo = if (pace) all.first() else minOf(0.0, all.first())
    val hi = if (pace) all[minOf(all.size - 1, (all.size * 0.95).toInt())] * 1.15 else all.last()
    val span = (hi - lo).coerceAtLeast(1.0)
    val x0 = t.grid.first()
    val x1 = t.grid.last()
    val shade = MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.12f)
    fun label(v: Double) = if (pace) "%d:%02d".format(v.toInt() / 60, v.toInt() % 60) else Units.whole(v)
    val k = point.value?.let { ChartPlace.nearest(t.grid, it) }
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    fun reading(v: Double) = if (pace) label(v) else Units.upTo(v, decimals)
    Row(Modifier.testTag("chart-reading"), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        t.people.forEachIndexed { i, p ->
            Row(Modifier.weight(1f, fill = false), verticalAlignment = Alignment.CenterVertically) {
                Box(Modifier.size(8.dp).clip(CircleShape).background(colours[i]))
                Text(" ${p.rider ?: "?"}", Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis, style = MaterialTheme.typography.labelSmall)
                if (k != null) Text(" " + (values[i].getOrNull(k)?.let(::reading) ?: "–"), style = MaterialTheme.typography.labelMedium)
            }
        }
    }
    Text(k?.let { "at ${t.clock(t.grid[it])}" + if (t.together(t.grid[it])) "" else " (apart)" } ?: if (hint) "Drag along a chart to read a point." else "",
        Modifier.testTag("chart-moment"), style = MaterialTheme.typography.labelSmall, color = faint)
    val edges = remember { ChartEdges() }
    Row(Modifier.fillMaxWidth()) {
        Column(Modifier.height(150.dp).padding(end = 6.dp), verticalArrangement = Arrangement.SpaceBetween) {
            Text(label(if (pace) lo else hi), style = MaterialTheme.typography.labelSmall)
            Text(label(if (pace) hi else lo), style = MaterialTheme.typography.labelSmall)
        }
        Canvas(Modifier.weight(1f).height(150.dp).testTag("together-chart").readsAlong(t, edges) { f ->
            point.value = ChartPlace.nearest(t.grid, x0 + f * (x1 - x0))?.let(t.grid::get)
        }) {
            edges.width = size.width
            fun x(s: Double) = ((s - x0) / (x1 - x0) * size.width).toFloat()
            fun y(v: Double): Float {
                val f = ((v.coerceIn(lo, hi) - lo) / span).toFloat()
                return if (pace) f * size.height else size.height - f * size.height       // pace: faster at the top
            }
            t.apart.forEach { (a, b) -> drawRect(shade, Offset(x(a), 0f), Size(x(b) - x(a), size.height)) }
            values.forEachIndexed { i, vs ->
                var path: Path? = null
                vs.forEachIndexed { k, v ->
                    if (k >= t.grid.size) return@forEachIndexed
                    if (v == null) {
                        path?.let { drawPath(it, colours[i], style = Stroke(1.5.dp.toPx())) }
                        path = null
                    } else {
                        val px = x(t.grid[k])
                        val py = y(v)
                        path = (path ?: Path().apply { moveTo(px, py) }).apply { lineTo(px, py) }
                    }
                }
                path?.let { drawPath(it, colours[i], style = Stroke(1.5.dp.toPx())) }
            }
            k?.let { at ->
                drawLine(faint, Offset(x(t.grid[at]), 0f), Offset(x(t.grid[at]), size.height), 1.dp.toPx())
                values.forEachIndexed { i, vs -> vs.getOrNull(at)?.let { drawCircle(colours[i], 4.dp.toPx(), Offset(x(t.grid[at]), y(it))) } }
            }
        }
    }
    Row(Modifier.fillMaxWidth().padding(start = 36.dp), horizontalArrangement = Arrangement.SpaceBetween) {
        listOf(x0, (x0 + x1) / 2, x1).forEach { Text(t.clock(it), style = MaterialTheme.typography.labelSmall) }
    }
}
