package io.github.atombrake.headwind.ui

import io.github.atombrake.headwind.HeadwindApplication
import androidx.compose.ui.platform.LocalContext
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Overview
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units

/** The sports of the 12-week chart, in the order of the iPhone's palette. */
private val chartColors = listOf(Color(0xFFFC4C02), Color(0xFF9C4DCC), Color(0xFF00A6C8), Color(0xFF2E9E4F), Color(0xFFF08C00), Color(0xFFE64980), Color(0xFFD9B400), Color(0xFF868E96))

private val periodNames = listOf("week" to "Week", "month" to "Month", "year" to "Year", "all" to "All time")

/** The totals of each sport group for a week to all time, the latest recovery and the last 12 weeks (GET /api/v1/overview), as OverviewView in
 * the iPhone app. */
@Composable
fun OverviewScreen() {
    val session = LocalSession.current
    var overview by remember { mutableStateOf<Overview?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var period by rememberSaveable { mutableStateOf("week") }

    val context = LocalContext.current.applicationContext
    val widgets = (context as HeadwindApplication).widgets
    suspend fun load() {
        try {
            overview = session.load("overview")
            overview?.let { widgets.fromOverview(it); WidgetWork.redraw(context) }
            error = null
        } catch (e: AppError) {
            error = e
        }
    }
    LaunchedEffect(Unit) { load() }

    Column(Modifier.fillMaxSize()) {
        TrainingBar("Overview")
        val data = overview
        if (data == null) NotLoaded(error, ::load)
        else CardPage(::load, Modifier.testTag("overview-screen")) {
            error?.let { Text("Could not refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
            Segmented(periodNames.map { (key, name) -> key to (data.periods?.get(key)?.short ?: name) }, period) { period = it }
            data.periods?.get(period)?.let {
                Text(it.caption, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (data.groups.isEmpty()) EmptyPanel("No activities yet", "Record an activity, or import your history on the web. The totals then show here.")
            data.groups.forEach { GroupCard(it, it.totals[period] ?: Overview.GroupTotals(), session.units) }
            data.recovery?.let { RecoveryCard(it) }
            if (data.groups.isNotEmpty()) WeeksCard(data.weeklyAll, data.groups, session.units)
        }
    }
}

/** The figures of a group for the period: distance and its average speed or pace only for a group with a distance. */
internal fun groupFigures(group: Overview.SportGroup, t: Overview.GroupTotals, units: Units): List<Figure> = buildList {
    val hasDistance = group.hasDistance != false
    if (hasDistance) add(Figure(if (group.key == "swim") units.distance(t.distanceM, Sport.PoolSwim) else units.distance(t.distanceM), "Distance"))
    add(Figure("${t.count}", if (t.count == 1) "Activity" else "Activities"))
    add(Figure(Units.duration(t.movingS), "Time"))
    val rate = if (hasDistance && t.movingS > 0) units.rate(t.distanceM / t.movingS, group.style) else null
    rate?.let { add(Figure(it, if (group.style == "speed") "Avg speed" else "Avg pace")) }
    if (group.key == "ride" || group.key == "foot") add(Figure(units.elevation(t.elevM), "Climbing"))
    add(Figure(Units.whole(t.calories), "Calories"))
}

@Composable
private fun GroupCard(group: Overview.SportGroup, totals: Overview.GroupTotals, units: Units) {
    Card(Modifier.testTag("group-${group.key}")) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                val icon = when (group.key) { "ride" -> "Ride"; "foot" -> "Run"; "swim" -> "Swim"; else -> group.key }
                Icon(sportIcon(icon), contentDescription = null, Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
                Text(group.label, style = MaterialTheme.typography.titleSmall)
            }
            StatGrid(groupFigures(group, totals, units), 3)
        }
    }
}

/** Only the figures that the day has: Apple Health has no sleep score and no body battery. */
internal fun recoveryFigures(r: Overview.Recovery): List<Figure> = buildList {
    r.restingHR?.let { add(Figure("${Units.whole(it)} bpm", "Resting HR")) }
    // The HRV of Apple is SDNN and that of Garmin is RMSSD: the two cannot be compared, thus the caption says which it is
    r.hrv?.let { add(Figure("${Units.whole(it)} ms", if (r.hrvKind == "sdnn") "HRV (SDNN)" else "HRV")) }
    r.sleepHours?.let { add(Figure(Units.duration(it * 3600), "Sleep")) }
    r.sleepScore?.let { add(Figure(Units.whole(it), "Sleep score")) }
    r.bodyBattery?.let { add(Figure(Units.whole(it), "Body battery")) }
    r.steps?.let { add(Figure(Units.whole(it), "Steps")) }
}

@Composable
private fun RecoveryCard(r: Overview.Recovery) {
    val figures = recoveryFigures(r)
    val readiness = r.shownReadiness
    val vitals = r.vitals.orEmpty()
    if (figures.isEmpty() && readiness == null && vitals.isEmpty()) return
    val day = r.date?.let { ActivityDates.dayTitle(it) }
    CardContent(when (day) { null -> "Recovery"; "Today" -> "Recovery · today"; else -> "Recovery · $day" }) {
        readiness?.let { Readiness(it, r.readinessWord, r.readinessReasons.orEmpty()) }
        StatGrid(figures, 3)
        if (vitals.isNotEmpty()) {
            HorizontalDivider()
            Vitals(vitals)
        }
        when (r.source) { "apple_health" -> "From Apple Health"; "apple_health+garmin" -> "From Garmin and Apple Health"; else -> null }?.let {
            Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** What TalkBack says for the readiness: the ring and the lines beside it are one thing. */
internal fun readinessWords(score: Double, word: String?, reasons: List<String>): String =
    (listOfNotNull("Readiness ${Units.whole(score)} of 100", word) + reasons + "From Headwind").joinToString(". ")

/** Headwind's own readiness figure: a ring with the colours of the web dashboard, and what moved it. The name tells whose figure it is, because
 * it is not Garmin's Body Battery. */
@Composable
private fun Readiness(score: Double, word: String?, reasons: List<String>) {
    val tint = if (score < 40) BAD else if (score < 60) BEHIND else GOOD
    val said = readinessWords(score, word, reasons)
    Row(
        Modifier.fillMaxWidth().testTag("readiness").clearAndSetSemantics { contentDescription = said; testTag = "readiness" },
        horizontalArrangement = Arrangement.spacedBy(14.dp),
    ) {
        Box(contentAlignment = Alignment.Center) {
            CircularProgressIndicator(
                progress = { (score / 100).coerceIn(0.0, 1.0).toFloat() }, modifier = Modifier.size(56.dp), color = tint, strokeWidth = 6.dp,
                trackColor = tint.copy(alpha = 0.18f), gapSize = 0.dp,
            )
            Text(Units.whole(score), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold)
        }
        Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(word?.let { "Readiness: $it" } ?: "Readiness", style = MaterialTheme.typography.titleSmall)
            reasons.forEach { Text(it, style = MaterialTheme.typography.bodySmall) }
            Text("From Headwind. A usual day is 70. This is not a medical measurement.", style = MaterialTheme.typography.labelSmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

/** The vitals of the night, each with a note when it is out of the athlete's usual range. */
@Composable
private fun Vitals(vitals: List<Overview.Vital>) {
    Text("Vitals in the night", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    vitals.forEach { v ->
        Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}.testTag("vital-${v.key}")) {
            Text(v.label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            Column(horizontalAlignment = Alignment.End) {
                Text(v.text, style = MaterialTheme.typography.bodyMedium)
                v.unusual?.let {
                    Text(if (it == "high") "Above your usual range" else "Below your usual range", style = MaterialTheme.typography.bodySmall, color = LocalStatus.current.caution)
                }
            }
        }
    }
    if (vitals.any { it.unusual != null }) Text("One unusual night has many possible causes. These figures are not a diagnosis.",
        style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

/** The last 12 weeks: one group by distance (or time, for a group without), or all sports by time, because the metres of a swim and the miles of a
 * ride do not add up. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun WeeksCard(weeks: List<Overview.WeekAll>, groups: List<Overview.SportGroup>, units: Units) {
    var choice by rememberSaveable { mutableStateOf("all") }
    var open by remember { mutableStateOf(false) }
    val chosen = groups.firstOrNull { it.key == choice }
    val byDistance = chosen != null && chosen.hasDistance != false
    val unit = when {
        !byDistance -> "hours"
        chosen.key == "swim" -> if (units.metric) "m" else "yd"
        else -> if (units.metric) "km" else "mi"
    }
    val shown = if (chosen != null) listOf(chosen) else groups
    val values = weeks.map { w -> shown.map { g -> chartValue(w.by[g.key] ?: Overview.GroupWeek(), g.key, byDistance, units) } }
    // With all sports, only those with a time in these weeks are in the key. The colours go to the sports of these weeks in turn
    val inKey = if (chosen == null) groups.filterIndexed { i, _ -> values.any { it[i] > 0 } } else emptyList()
    val colours = chartColours(weeks, groups.map { it.key })
    Card(Modifier.testTag("overview-weeks")) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text("Last 12 weeks · $unit", Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
                Box {
                    TextButton(onClick = { open = true }, Modifier.testTag("weeks-sport")) {
                        Text(chosen?.label ?: "Every sport")
                        Icon(Icons.Filled.ArrowDropDown, contentDescription = null)
                    }
                    DropdownMenu(open, onDismissRequest = { open = false }) {
                        (listOf("all" to "Every sport") + groups.map { it.key to it.label }).forEach { (key, label) ->
                            DropdownMenuItem(text = { Text(label) }, onClick = { choice = key; open = false })
                        }
                    }
                }
            }
            val top = (values.maxOfOrNull { it.sum() } ?: 0.0).coerceAtLeast(if (byDistance) 1.0 else 0.5)
            // Each third week, from this one back: twelve dates are too many for the width of a phone
            val labels = weeks.mapIndexedNotNull { i, w -> if ((weeks.lastIndex - i) % 3 == 0) (i + 0.5) / weeks.size to w.label else null }
            Chart(0.0, top * 1.05, ticks(0.0, top, 4), { Units.upTo(it, 1) }, labels, Modifier.testTag("overview-weekly-chart"), height = 200.dp) { plot ->
                val bar = plot.width / weeks.size * 0.62f
                weeks.forEachIndexed { i, w ->
                    var base = 0.0
                    values[i].forEachIndexed { k, v ->
                        val colour = chartColors[(colours[shown[k].key] ?: 0) % chartColors.size]
                        if (v > 0) drawRect(colour.copy(alpha = if (w.current) 1f else 0.6f),
                            Offset(plot.x((i + 0.5) / weeks.size) - bar / 2, plot.y(base + v)), Size(bar, plot.y(base) - plot.y(base + v)))
                        base += v
                    }
                }
            }
            if (groups.size > 1 && inKey.isNotEmpty()) FlowRow(horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                inKey.forEach { g ->
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
                        Box(Modifier.size(8.dp).background(chartColors[(colours[g.key] ?: 0) % chartColors.size], CircleShape))
                        Text(g.label, style = MaterialTheme.typography.labelSmall)
                    }
                }
            }
        }
    }
}

/** Each sport group with something in these weeks, and the place of its colour. The others get none, so colours do not repeat because of them. */
internal fun chartColours(weeks: List<Overview.WeekAll>, keys: List<String>): Map<String, Int> =
    keys.filter { key -> weeks.any { w -> w.by[key]?.let { it.movingS > 0 || it.distanceM > 0 } == true } }.withIndex().associate { (i, key) -> key to i }

internal fun chartValue(week: Overview.GroupWeek, key: String, byDistance: Boolean, units: Units): Double = when {
    !byDistance -> week.movingS / 3600
    key == "swim" -> if (units.metric) week.distanceM else week.distanceM / 0.9144
    else -> if (units.metric) week.distanceM / 1000 else week.distanceM / 1609.344
}
