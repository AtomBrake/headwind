package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.SegmentPage
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Polyline
import java.time.LocalDate
import java.time.temporal.ChronoUnit

/** How many of your efforts show before **Show all**. */
private const val SHORT_LIST = 10

/**
 * One segment (GET /api/v1/segments/<id>, api 6), from the list on an activity's page, as SegmentView in the iPhone app: its line on a map,
 * its figures, your times over the months, the leaderboard and your efforts, each of which opens its own screen
 * ([SegmentEffortScreen]; its activity with a server before api 40). The time that an athlete stood still in an effort shows below its time (api 26). It is only shown here: the web renames, hides and deletes it.
 */
@Composable
fun SegmentScreen(id: Int, name: String, only: String = "", onBack: () -> Unit) {
    val session = LocalSession.current
    var page by remember(id) { mutableStateOf<SegmentPage?>(null) }
    var error by remember(id) { mutableStateOf<AppError?>(null) }
    /** "" for each effort, or "bike" or "ebike": sent as ?only=. */
    var only by remember(id) { mutableStateOf(only) }
    var allMine by remember(id) { mutableStateOf(false) }
    var opened by remember(id) { mutableStateOf<ActivityItem?>(null) }
    var effort by remember(id) { mutableStateOf<Int?>(null) }
    var reverse by remember(id) { mutableStateOf<Int?>(null) }
    val scroll = rememberScrollState()

    opened?.let { item ->
        ActivityDetailScreen(item, onBack = { opened = null }, onDeleted = { opened = null })
        return
    }

    effort?.let {
        SegmentEffortScreen(id, it, page?.name ?: name, onBack = { effort = null })
        return
    }
    reverse?.let {
        SegmentScreen(it, "Segment", onBack = { reverse = null })
        return
    }
    fun open(e: SegmentPage.Effort) {
        if (session.info?.hasEffortScreen == true) effort = e.id
        else opened = ActivityItem(id = e.activityId, name = e.activityName, sport = e.sport, date = e.date.orEmpty(), rider = e.rider, own = e.own)
    }

    suspend fun load() {
        try {
            page = session.load("segments/$id", if (only.isEmpty()) emptyMap() else mapOf("only" to only))
            error = null
        } catch (e: AppError) {
            error = e
        }
    }
    LaunchedEffect(id, only) { load() }                     // and again on Back from an effort, whose activity can be deleted there
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(page?.name ?: name, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
        val p = page
        if (p == null) NotLoaded(error, ::load)
        else CardPage(::load, Modifier.testTag("segment-screen"), scroll) {
            error?.let { Text("Could not refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
            val line = p.line.orEmpty()
            if (line.size > 1 || p.start != null || p.end != null) {
                SegmentMap(p)
                if (line.size < 2) Text("Headwind could not find the line of this segment in the activity that it came from. Thus the map shows only its start and finish.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            val bikes = p.classes?.get("bike") ?: 0
            val ebikes = p.classes?.get("ebike") ?: 0
            if (bikes > 0 && ebikes > 0) {
                Segmented(listOf("" to "All (${bikes + ebikes})", "bike" to "Bike ($bikes)", "ebike" to "E-bike ($ebikes)"), only) { only = it }
            }
            p.notes.forEach { note -> CardContent("") { Text(note, style = MaterialTheme.typography.bodyMedium) } }
            CardContent(p.sportLabel?.let { "$it segment" } ?: "Segment") { StatGrid(segmentFigures(p, session.units, MaterialTheme.colorScheme.primary, LocalStatus.current), 3) }
            if (p.own.size > 1) CardContent("Your times") { TimesChart(p.own) }
            if (p.efforts.isEmpty()) CardContent("") {
                p.noEfforts?.let { why -> NoEffortsReason(why) { reverse = it } } ?: Text(p.emptyText, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (p.leaderboard.size > 1) CardContent("Leaderboard") {
                EffortRows(p.leaderboard, p.rate, session.units, showWho = true) { open(it) }
            }
            if (p.efforts.isNotEmpty()) CardContent("Your efforts") {
                if (p.own.isEmpty()) Text(if (p.isMine) "None of your efforts are in this list." else "You have no efforts on this segment yet.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                else {
                    EffortRows(if (allMine) p.own else p.own.take(SHORT_LIST), p.rate, session.units, showWho = false) { open(it) }
                    if (p.own.size > SHORT_LIST) TextButton(onClick = { allMine = !allMine }) {
                        Text(if (allMine) "Show the fastest $SHORT_LIST" else "Show all ${p.own.size}")
                    }
                }
            }
        }
    }
}

/** Why a segment has no efforts, as its web page says it, with the segment in the other direction if there is one. */
@Composable
private fun NoEffortsReason(why: SegmentPage.NoEfforts, onOpen: (Int) -> Unit) {
    Column(Modifier.testTag("no-efforts-reason"), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("No efforts yet.", style = MaterialTheme.typography.titleSmall)
        Text(why.rule, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        why.reasons.forEach { Text(it, style = MaterialTheme.typography.bodyMedium) }
        why.reverseId?.let { other ->
            TextButton(onClick = { onOpen(other) }, Modifier.testTag("segment-reverse"), contentPadding = PaddingValues(0.dp)) { Text("Open the segment in the other direction") }
        }
        why.onWeb?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

/** Distance, climb, gradient and difficulty; your PR and its speed or pace; the average of all efforts; and how many there are. */
internal fun segmentFigures(p: SegmentPage, units: Units, accent: Color = Color.Unspecified, status: StatusColours = LightStatus): List<Figure> = buildList {
    val word = if (p.rate == "speed" || p.rate == null) "speed" else "pace"
    p.distanceM?.takeIf { it > 0 }?.let {
        add(Figure(if (p.sport == "swim") units.distance(it, Sport.OpenWaterSwim) else units.segmentDistance(it), "Distance"))
    }
    p.elevGainM?.takeIf { it > 0 }?.let { add(Figure(units.elevation(it), "Climb")) }
    p.gradientPct?.let { add(Figure("${Units.number(it, 1)}%", "Avg gradient")) }
    p.difficulty?.let {
        add(Figure(it, "Difficulty", when (it) { "Easy" -> status.good; "Moderate" -> status.info; "Hard" -> status.caution; "Very Hard" -> status.bad; else -> status.extreme }))
    }
    val pr = p.own.firstOrNull { it.pr == true }
    add(Figure(pr?.let { Units.clock(it.elapsedS) } ?: "–", "Your PR", if (pr == null) Color.Unspecified else accent))
    add(Figure(pr?.avgSpeedMps?.let { units.rate(it, p.rate) } ?: "–", "PR $word"))
    add(Figure(p.stats?.avgS?.let { Units.clock(it) } ?: "–", "Avg time"))
    add(Figure(p.stats?.avgSpeedMps?.let { units.rate(it, p.rate) } ?: "–", "Avg $word"))
    add(Figure("${p.stats?.total ?: p.efforts.size}", "Efforts"))
}

/** "20 Oct 26 · 18.4 km/h", with the name of the activity on the leaderboard. */
internal fun effortDetails(e: SegmentPage.Effort, rate: String?, units: Units, showWho: Boolean): String =
    listOfNotNull(e.date?.let { ActivityDates.short(it) }, if (showWho) e.activityName else null,
        e.avgSpeedMps?.takeIf { it > 0 }?.let { units.rate(it, rate) }).joinToString(" · ")

/** Efforts in the sequence given: medals, then numbers. The leaderboard names the athlete, and your own list the activity. */
@Composable
private fun EffortRows(efforts: List<SegmentPage.Effort>, rate: String?, units: Units, showWho: Boolean, onOpen: (SegmentPage.Effort) -> Unit) {
    efforts.forEachIndexed { i, e ->
        if (i > 0) HorizontalDivider()
        Row(
            Modifier.fillMaxWidth().clickable { onOpen(e) }.padding(vertical = 6.dp).testTag(if (showWho) "leaderboard-row" else "effort-row"),
            verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp),
        ) {
            Text(listOf("🥇", "🥈", "🥉").getOrNull(i) ?: "${i + 1}", Modifier.widthIn(min = 26.dp), color = MaterialTheme.colorScheme.onSurfaceVariant)
            Column(Modifier.weight(1f)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text((if (e.ebike == true) "⚡ " else "") + if (showWho) e.rider ?: "Unknown" else e.activityName ?: "Activity",
                        Modifier.weight(1f, fill = false), style = MaterialTheme.typography.titleSmall, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    e.lap?.let { Text("lap $it", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    if (e.pr == true) PrBadge()
                }
                Text(effortDetails(e, rate, units, showWho), style = MaterialTheme.typography.bodySmall, maxLines = 1, overflow = TextOverflow.Ellipsis,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Column(horizontalAlignment = Alignment.End) {
                Text((if (e.approx == true) "≈ " else "") + Units.clock(e.elapsedS), style = MaterialTheme.typography.titleSmall,
                    color = if (e.pr == true && e.own != false) MaterialTheme.colorScheme.primary else Color.Unspecified)
                e.paused?.let { Text(it, Modifier.testTag("effort-paused"), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }
    }
}

/** Your times in the sequence done, a dot each, with the average of three efforts as a line. */
@Composable
private fun TimesChart(own: List<SegmentPage.Effort>) {
    val done = own.mapNotNull { e -> e.date?.let(ActivityDates::day)?.let { it to e } }.sortedWith(compareBy({ it.first }, { it.second.lap ?: 0 }))
    if (done.isEmpty()) return
    val average = done.indices.map { i -> done.subList(maxOf(0, i - 2), i + 1).map { it.second.elapsedS }.average() }
    val accent = Accent
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    DateChart(done.map { it.first }, done.map { it.second.elapsedS }, { Units.clock(it) }) { plot, at ->
        val path = Path()
        average.forEachIndexed { i, v -> plot.at(at(done[i].first), v).let { if (i == 0) path.moveTo(it.x, it.y) else path.lineTo(it.x, it.y) } }
        drawPath(path, faint, style = Stroke(1.5.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(12f, 9f))))
        done.forEach { (day, e) -> drawCircle(accent, 3.5.dp.toPx(), plot.at(at(day), e.elapsedS)) }
    }
}

/** A chart of times (in seconds) by date, with room at its sides for the dots. */
@Composable
internal fun DateChart(
    days: List<LocalDate>, seconds: List<Double>, yLabel: (Double) -> String,
    draw: androidx.compose.ui.graphics.drawscope.DrawScope.(Plot, (LocalDate) -> Double) -> Unit,
) {
    val first = days.min()
    val last = days.max()
    val span = ChronoUnit.DAYS.between(first, last).toDouble()
    fun at(d: LocalDate) = if (span == 0.0) 0.5 else 0.03 + ChronoUnit.DAYS.between(first, d) / span * 0.94
    val pad = ((seconds.max() - seconds.min()) * 0.1).coerceAtLeast(1.0)
    val lo = (seconds.min() - pad).coerceAtLeast(0.0)
    val hi = seconds.max() + pad
    fun label(d: LocalDate) = if (span > 300) ActivityDates.short(d.toString()) else ActivityDates.dayMonth(d)
    val labels = if (span == 0.0) listOf(0.5 to label(first))
        else listOf(0.03 to label(first), 0.5 to label(first.plusDays((span / 2).toLong())), 0.97 to label(last))
    Chart(lo, hi, timeTicks(lo, hi), yLabel, labels, height = 160.dp) { plot -> draw(plot, ::at) }
}

@Composable
private fun SegmentMap(p: SegmentPage) {
    val accent = Accent
    fun point(l: List<Double>?) = l?.takeIf { it.size >= 2 }?.let { GeoPoint(it[0], it[1]) }
    androidx.compose.runtime.key(p.id) {
        AndroidView(
            modifier = Modifier.fillMaxWidth().height(240.dp).clip(RoundedCornerShape(16.dp)).testTag("segment-map"),
            factory = { ctx ->
                MapView(ctx).apply {
                    useHeadwindTiles()
                    val line = p.line.orEmpty().mapNotNull(::point)
                    if (line.size > 1) overlays.add(Polyline().apply {
                        setPoints(line)
                        outlinePaint.color = accent.toArgb()
                        outlinePaint.strokeWidth = 5 * ctx.resources.displayMetrics.density
                        outlinePaint.strokeCap = android.graphics.Paint.Cap.ROUND
                    })
                    val ends = listOfNotNull(point(p.start)?.let { it to GOOD }, point(p.end)?.let { it to Color(0xFF212529) })
                    ends.forEach { (at, colour) -> overlays.add(MapDot(at, colour.toArgb())) }
                    val fit = line.ifEmpty { ends.map { it.first } }
                    if (fit.isNotEmpty()) fitTo(fit)
                }
            },
            onRelease = { it.onDetach() },
        )
    }
    MapCredit()
}

/** A dot with a white edge: where a line starts or finishes. */
internal class MapDot(private val at: GeoPoint, private val colour: Int) : org.osmdroid.views.overlay.Overlay() {
    private val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG)
    override fun draw(canvas: android.graphics.Canvas, projection: org.osmdroid.views.Projection) {
        val xy = projection.toPixels(at, null)
        val r = 7 * projection.let { android.content.res.Resources.getSystem().displayMetrics.density }
        paint.color = android.graphics.Color.WHITE
        canvas.drawCircle(xy.x.toFloat(), xy.y.toFloat(), r, paint)
        paint.color = colour
        canvas.drawCircle(xy.x.toFloat(), xy.y.toFloat(), r * 0.72f, paint)
    }
}

/** The map tiles of the app, with a zoom by two fingers and without the buttons that osmdroid adds. */
internal fun MapView.useHeadwindTiles() {
    org.osmdroid.config.Configuration.getInstance().userAgentValue = "Headwind Android (https://github.com/AtomBrake/headwind)"
    setTileSource(org.osmdroid.tileprovider.tilesource.XYTileSource(
        "Headwind CyclOSM", 0, 20, 256, ".png", arrayOf("https://a.tile-cyclosm.openstreetmap.fr/cyclosm/"), "CyclOSM · © OpenStreetMap contributors",
    ))
    setMultiTouchControls(true)
    zoomController.setVisibility(org.osmdroid.views.CustomZoomButtonsController.Visibility.NEVER)
    isTilesScaledToDpi = true
}

/** Moves the map to [points], after it has a size: zoomToBoundingBox never returns on a map that has not been laid out. Never closer than
 * approximately 300 m, for a line that is very short. */
internal fun MapView.fitTo(points: List<GeoPoint>, animated: Boolean = false) {
    val lat = points.minOf { it.latitude } to points.maxOf { it.latitude }
    val lng = points.minOf { it.longitude } to points.maxOf { it.longitude }
    val room = 0.00135
    val dLat = maxOf(room - (lat.second - lat.first) / 2, 0.0)
    val dLng = maxOf(room - (lng.second - lng.first) / 2, 0.0)
    val box = BoundingBox(lat.second + dLat, lng.second + dLng, lat.first - dLat, lng.first - dLng)
    val border = (20 * resources.displayMetrics.density).toInt()
    if (isLayoutOccurred && width > 0) zoomToBoundingBox(box, animated, border)
    else addOnFirstLayoutListener { _, _, _, _, _ -> zoomToBoundingBox(box, false, border) }
}

@Composable
internal fun MapCredit() {
    Text("CyclOSM · © OpenStreetMap contributors · map tiles need a connection", style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}
