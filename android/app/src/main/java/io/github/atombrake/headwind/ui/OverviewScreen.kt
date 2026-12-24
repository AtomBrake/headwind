package io.github.atombrake.headwind.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.selectable
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Overview
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.launch

private val chartColors = listOf(Color(0xFF1976D2), Color(0xFF8E44AD), Color(0xFF00A6A6), Color(0xFF43A047), Color(0xFFF57C00), Color(0xFFE91E63))

@Composable
fun OverviewScreen() {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var overview by remember { mutableStateOf<Overview?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var loading by remember { mutableStateOf(false) }
    var period by rememberSaveable { mutableStateOf("week") }
    var chartChoice by rememberSaveable { mutableStateOf("all") }

    suspend fun load() {
        loading = true
        try {
            overview = session.load("overview")
            error = null
        } catch (e: AppError) {
            error = e
        } finally {
            loading = false
        }
    }
    LaunchedEffect(Unit) { load() }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Overview") })
        when {
            overview == null && loading -> CenterMessage { CircularProgressIndicator() }
            overview == null && error != null -> CenterMessage {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Could not load Overview")
                    Text(error?.message.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            overview != null -> {
                val data = overview!!
                Column(
                    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    error?.let { Text("Could not refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
                    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        listOf("week", "month", "year", "all").forEach { key ->
                            val info = data.periods?.get(key)
                            val label = info?.short ?: when (key) { "all" -> "All time"; else -> key.replaceFirstChar { it.uppercase() } }
                            if (key == period) Button(onClick = { period = key }) { Text(label) }
                            else OutlinedButton(onClick = { period = key }) { Text(label) }
                        }
                    }
                    data.periods?.get(period)?.let { Text("${it.label} · ${it.dates}", color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    if (data.groups.isEmpty()) EmptyPanel("No activities yet", "Record an activity, or import your history on the web. The totals then show here.")
                    data.groups.forEach { group ->
                        val totals = group.totals[period] ?: Overview.GroupTotals()
                        GroupSummary(group, totals, session.units)
                    }
                    data.recovery?.let { RecoverySummary(it) }
                    if (data.groups.isNotEmpty()) {
                        CardContent("Last 12 weeks") {
                            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                                listOf("all" to "Every sport").plus(data.groups.map { it.key to it.label }).forEach { (key, label) ->
                                    if (chartChoice == key) Button(onClick = { chartChoice = key }) { Text(label) }
                                    else OutlinedButton(onClick = { chartChoice = key }) { Text(label) }
                                }
                            }
                            WeeklyChart(data.weeklyAll, data.groups, chartChoice, session.units)
                        }
                    }
                    OutlinedButton(onClick = { scope.launch { load() } }, Modifier.fillMaxWidth().testTag("overview-refresh")) {
                        Text(if (loading) "Refreshing…" else "Refresh")
                    }
                }
            }
        }
    }
}

@Composable
private fun GroupSummary(group: Overview.SportGroup, totals: Overview.GroupTotals, units: Units) {
    CardContent(group.label) {
        val hasDistance = group.hasDistance != false
        if (hasDistance) {
            val distance = if (group.key == "swim") units.distance(totals.distanceM, Sport.PoolSwim) else units.distance(totals.distanceM)
            Text("Distance  $distance")
        }
        Text("${totals.count} ${if (totals.count == 1) "activity" else "activities"}")
        Text("Time  ${Units.duration(totals.movingS)}")
        if (hasDistance && totals.movingS > 0) {
            val rate = when (group.style) {
                "pace" -> units.pace(totals.distanceM / totals.movingS)
                "swim" -> units.swimPace(totals.distanceM / totals.movingS)
                "speed" -> units.speed(totals.distanceM / totals.movingS)
                else -> null
            }
            rate?.let { Text("${if (group.style == "speed") "Avg speed" else "Avg pace"}  $it") }
        }
        if (group.key == "ride" || group.key == "foot") Text("Climbing  ${units.elevation(totals.elevM)}")
        Text("Calories  ${Units.whole(totals.calories)}")
    }
}

@Composable
private fun RecoverySummary(recovery: Overview.Recovery) {
    val stats = buildList {
        recovery.restingHR?.let { add("${Units.whole(it)} bpm · Resting HR") }
        recovery.hrv?.let { add("${Units.whole(it)} ms · ${if (recovery.hrvKind == "sdnn") "HRV (SDNN)" else "HRV"}") }
        recovery.sleepHours?.let { add("${Units.duration(it * 3600)} · Sleep") }
        recovery.sleepScore?.let { add("${Units.whole(it)} · Sleep score") }
        recovery.bodyBattery?.let { add("${Units.whole(it)} · Body battery") }
        recovery.steps?.let { add("${Units.whole(it)} · Steps") }
    }
    if (stats.isNotEmpty()) CardContent("Latest recovery${recovery.date?.let { " · $it" } ?: ""}") {
        stats.forEach { Text(it) }
        recovery.source?.let { Text("From ${it.replace('_', ' ')}", color = MaterialTheme.colorScheme.onSurfaceVariant) }
    }
}

@Composable
private fun WeeklyChart(
    weeks: List<Overview.WeekAll>,
    groups: List<Overview.SportGroup>,
    choice: String,
    units: Units,
) {
    val chosen = groups.firstOrNull { it.key == choice }
    val isDistance = chosen?.hasDistance != false && chosen != null
    Canvas(Modifier.fillMaxWidth().height(220.dp).testTag("overview-weekly-chart")) {
        val padLeft = 8.dp.toPx()
        val padBottom = 24.dp.toPx()
        val usableHeight = size.height - padBottom - 8.dp.toPx()
        val barWidth = (size.width - padLeft) / (weeks.size.coerceAtLeast(1) * 1.65f)
        val step = (size.width - padLeft) / weeks.size.coerceAtLeast(1)
        val values = weeks.map { week ->
            if (chosen != null) {
                val v = week.by[chosen.key] ?: Overview.GroupWeek()
                listOf(chartValue(v, chosen, units))
            } else groups.map { g ->
                val v = week.by[g.key] ?: Overview.GroupWeek()
                v.movingS / 3600.0
            }
        }
        val max = values.maxOfOrNull { it.sum() }?.coerceAtLeast(1.0) ?: 1.0
        weeks.forEachIndexed { index, week ->
            var yBottom = usableHeight
            values[index].forEachIndexed { colorIndex, value ->
                val h = (usableHeight * value / max).toFloat()
                drawRect(
                    color = if (week.current) chartColors[colorIndex % chartColors.size] else chartColors[colorIndex % chartColors.size].copy(alpha = 0.58f),
                    topLeft = Offset(padLeft + step * index + (step - barWidth) / 2, yBottom - h),
                    size = Size(barWidth, h),
                )
                yBottom -= h
            }
            if (index % 3 == 0 || index == weeks.lastIndex) {
                drawContext.canvas.nativeCanvas.drawText(
                    week.label, padLeft + step * index, size.height - 4.dp.toPx(),
                    android.graphics.Paint().apply { color = android.graphics.Color.DKGRAY; textSize = 10.dp.toPx(); textAlign = android.graphics.Paint.Align.CENTER },
                )
            }
        }
    }
    Text(if (chosen == null) "Hours · sports stacked" else if (isDistance) {
        if (chosen.key == "swim") "Distance · ${if (units.metric) "m" else "yd"}" else "Distance · ${if (units.metric) "km" else "mi"}"
    } else "Hours", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

private fun chartValue(week: Overview.GroupWeek, group: Overview.SportGroup, units: Units): Double =
    when {
        group.hasDistance == false -> week.movingS / 3600.0
        group.key == "swim" -> if (units.metric) week.distanceM else week.distanceM / 0.9144
        else -> if (units.metric) week.distanceM / 1000 else week.distanceM / 1609.344
    }
