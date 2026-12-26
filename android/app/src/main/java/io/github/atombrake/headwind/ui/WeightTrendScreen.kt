package io.github.atombrake.headwind.ui

import android.content.Context
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.awaitHorizontalTouchSlopOrCancellation
import androidx.compose.foundation.gestures.horizontalDrag
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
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
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.core.content.edit
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.WeightHistory
import java.time.LocalDate
import java.time.temporal.ChronoUnit
import kotlin.math.abs

private val weightPeriods = listOf("W" to "W", "M" to "M", "3M" to "3M", "6M" to "6M", "Y" to "Y", "ALL" to "All")

/** The newest weigh-ins that the list shows; the Weight page on the web lists all of them. */
private const val SHOWN = 60

/** The colour of the trend: not the green and orange of the weigh-ins. */
private val TREND = Color(0xFF9C4DCC)

/** The weight trend, from the Weight card of Today (GET /api/v1/weight), as WeightView in the iPhone app: the graph for a week to all time, the
 * change over the period, and the weigh-ins. */
@Composable
fun WeightTrendScreen(onBack: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("ui", Context.MODE_PRIVATE) }
    var period by remember { mutableStateOf(prefs.getString("weight-period", null)?.takeIf { p -> weightPeriods.any { it.first == p } } ?: "M") }
    var history by remember { mutableStateOf<WeightHistory?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }

    suspend fun load() {
        try {
            history = session.load("weight", mapOf("period" to period))
            error = null
        } catch (e: AppError) {
            error = e
        }
    }
    LaunchedEffect(period) { load() }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Weight") }, navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
        val data = history
        if (data == null) NotLoaded(error, ::load)
        else CardPage(::load, Modifier.testTag("weight-screen")) {
            error?.let { Text("Could not refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
            Segmented(weightPeriods, period) {
                period = it
                prefs.edit { putString("weight-period", it) }
            }
            if (data.trend.isEmpty()) EmptyPanel("No weigh-ins yet", "Log a weigh-in on the web. Your trend then shows here.")
            else {
                CardContent("Weight trend") {
                    StatGrid(weightFigures(data), 3)
                    WeightChart(data)
                    if (data.raw.isEmpty()) Text("No weigh-ins in this period. The trend continues from the last one.",
                        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                if (data.raw.isNotEmpty()) WeighIns(data)
            }
        }
    }
}

/** The trend and its changes, then how far the goal is and the change since the start of the diet, when the server has them. */
internal fun weightFigures(h: WeightHistory): List<Figure> = buildList {
    add(Figure(h.latestTrendKg?.let { Units.weight(it, h.unit) } ?: "–", "Trend"))
    add(Figure(h.summary?.let { Units.weightChange(it.changeKg, h.unit) } ?: "–", "This period"))
    add(Figure(h.summary?.let { Units.weightChange(it.weeklyRateKg, h.unit) } ?: "–", "A week"))
    h.toGoal?.let { add(Figure(it, "To goal")) }
    val start = h.dietStartDate?.let(ActivityDates::day)
    val since = h.summary?.changeSinceDietStartKg
    if (start != null && since != null) {
        add(Figure(Units.weightChange(since, h.unit), "Since ${ActivityDates.medium(start)}"))
        h.summary.dietWeeklyRateKg?.let { add(Figure(Units.weightChange(it, h.unit), "A week since then")) }
    }
}

/** The lowest and highest weight of the chart, in its unit: a little room above and below, and never less than 2 kg (or 4 lb), because a week
 * without change must not look like a large one. */
internal fun weightRange(h: WeightHistory): Pair<Double, Double> {
    val values = (h.trend.map { it.kg } + h.raw.map { it.kg }).map { Units.weightValue(it, h.unit) }
    val lo = values.minOrNull() ?: return 0.0 to 1.0
    val hi = values.max()
    val pad = (hi - lo) * 0.12
    val extra = ((if (h.unit == "kg") 2.0 else 4.0) - (hi - lo) - 2 * pad).coerceAtLeast(0.0) / 2
    return lo - pad - extra to hi + pad + extra
}

/** The trend as a line, and each weigh-in as a dot joined to it: green below the trend, orange above it. The goal and the milestones show when
 * they are inside the weights. Drag along the chart to read a day. */
@Composable
private fun WeightChart(h: WeightHistory) {
    val trend = remember(h) { h.trend.mapNotNull { t -> ActivityDates.day(t.date)?.let { it to Units.weightValue(t.kg, h.unit) } } }
    if (trend.isEmpty()) return
    val first = h.periodStart?.let(ActivityDates::day) ?: trend.first().first
    val last = maxOf(h.periodEnd?.let(ActivityDates::day) ?: trend.last().first, first)
    val days = ChronoUnit.DAYS.between(first, last).coerceAtLeast(1).toDouble()
    fun at(day: LocalDate) = ChronoUnit.DAYS.between(first, day) / days
    val (lo, hi) = weightRange(h)
    val weighIns = remember(h) { h.raw.mapNotNull { w -> ActivityDates.day(w.date)?.let { it to w } } }
    val joined = weighIns.size <= 200                          // hundreds of dots hide the lines to the trend
    var reading by remember(h) { mutableStateOf<Double?>(null) }
    val chosen = reading?.let { r -> trend.minBy { abs(at(it.first) - r) } }
    val weighed = chosen?.let { c -> weighIns.firstOrNull { it.first == c.first }?.second }

    // Above the chart, thus the finger does not cover it; the line is always there, so that the chart does not move
    Text(
        chosen?.let { (day, value) ->
            val kg = if (h.unit == "kg") value else value / 2.20462
            ActivityDates.weekday(day.toString()) + " · Trend " + Units.weight(kg, h.unit) + (weighed?.let { " · Weighed " + Units.weight(it.kg, h.unit) } ?: "")
        } ?: "Drag along the chart to read a day.",
        Modifier.testTag("weight-reading"), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant,
    )
    val measurer = rememberTextMeasurer()
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    val good = LocalStatus.current.good
    val small = TextStyle(color = faint, fontSize = 10.sp)
    val middle = first.plusDays((days / 2).toLong())
    val far = days > 300
    fun label(d: LocalDate) = if (far) ActivityDates.short(d.toString()) else ActivityDates.dayMonth(d)
    var left by remember { mutableStateOf(0f) }
    var width by remember { mutableStateOf(1f) }
    Chart(
        lo, hi, ticks(lo, hi, 5), { Units.weightAxis(it, h.unit) }, listOf(0.0 to label(first), 0.5 to label(middle), 1.0 to label(last)),
        Modifier.testTag("weight-trend-chart").pointerInput(h) {
            awaitEachGesture {                                  // sideways only, thus the page still scrolls
                val down = awaitFirstDown(requireUnconsumed = false)
                fun read(x: Float) { reading = ((x - left) / width).toDouble().coerceIn(0.0, 1.0) }
                val drag = awaitHorizontalTouchSlopOrCancellation(down.id) { change, _ -> change.consume(); read(change.position.x) }
                if (drag != null) horizontalDrag(drag.id) { it.consume(); read(it.position.x) } else read(down.position.x)
            }
        },
        height = 240.dp,
    ) { plot ->
        left = plot.x(0.0)
        width = plot.width
        val lines = h.milestones.orEmpty().map { Triple(Units.weightValue(it.kg, h.unit), it.label, false) } +
            listOfNotNull(h.goalWeightKg?.let { Triple(Units.weightValue(it, h.unit), "Goal", true) })
        lines.filter { it.first in lo..hi }.forEach { (value, name, goal) ->
            val y = plot.y(value)
            val colour = if (goal) GOOD else faint.copy(alpha = 0.6f)
            drawLine(colour, Offset(plot.x(0.0), y), Offset(plot.x(1.0), y), 1.dp.toPx(), pathEffect = PathEffect.dashPathEffect(floatArrayOf(10f, 10f)))
            drawText(measurer.measure(name, if (goal) small.copy(color = good) else small), topLeft = Offset(plot.x(0.0) + 4.dp.toPx(), y - 15.sp.toPx()))
        }
        weighIns.forEach { (day, w) ->
            val value = Units.weightValue(w.kg, h.unit)
            val own = w.trendKg?.let { Units.weightValue(it, h.unit) }
            if (joined && own != null) drawLine(faint.copy(alpha = 0.35f), plot.at(at(day), value), plot.at(at(day), own), 1.dp.toPx())
            drawCircle(if (value > (own ?: value)) BEHIND else GOOD, (if (joined) 3.dp else 1.5.dp).toPx(), plot.at(at(day), value))
        }
        val path = Path()
        trend.forEachIndexed { i, (day, value) -> plot.at(at(day), value).let { if (i == 0) path.moveTo(it.x, it.y) else path.lineTo(it.x, it.y) } }
        drawPath(path, TREND, style = Stroke(2.5.dp.toPx()))
        if (trend.size == 1) drawCircle(TREND, 4.dp.toPx(), plot.at(at(trend[0].first), trend[0].second))
        chosen?.let { (day, value) ->
            drawLine(faint, Offset(plot.x(at(day)), plot.ceiling), Offset(plot.x(at(day)), plot.floor), 1.dp.toPx())
            drawCircle(TREND, 5.dp.toPx(), plot.at(at(day), value))
        }
    }
}

/** The weigh-ins of the period, newest first, each with the change since the one before and where it came from. */
@Composable
private fun WeighIns(h: WeightHistory) {
    CardContent("Weigh-ins") {
        h.raw.asReversed().take(SHOWN).forEach { w ->
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    Text(ActivityDates.weekday(w.date), style = MaterialTheme.typography.bodyMedium)
                    Text(w.from, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(1.dp)) {
                    Text(Units.weight(w.kg, h.unit), style = MaterialTheme.typography.titleSmall)
                    w.changeKg?.let {
                        Text(Units.weightChange(it, h.unit), style = MaterialTheme.typography.bodySmall,
                            color = if (it > 0) LocalStatus.current.caution else if (it < 0) LocalStatus.current.good else MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
        if (h.raw.size > SHOWN) Text("This is the newest $SHOWN of ${h.raw.size}. The Weight page on the web shows all of them.",
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
