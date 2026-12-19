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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.WeightHistory
import kotlinx.coroutines.launch
import java.time.LocalDate

private val weightPeriods = listOf("W" to "Week", "M" to "Month", "3M" to "3 months", "6M" to "6 months", "Y" to "Year", "ALL" to "All")

@Composable
fun WeightTrendScreen(onBack: () -> Unit) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var period by rememberSaveable { mutableStateOf("M") }
    var history by remember { mutableStateOf<WeightHistory?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var loading by remember { mutableStateOf(false) }

    suspend fun load() {
        loading = true
        try {
            history = session.load("weight", mapOf("period" to period))
            error = null
        } catch (e: AppError) {
            error = e
        } finally {
            loading = false
        }
    }
    LaunchedEffect(period) { load() }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Weight") }, navigationIcon = {
            androidx.compose.material3.TextButton(onClick = onBack) { Text("Back") }
        })
        when {
            history == null && loading -> CenterMessage { CircularProgressIndicator() }
            history == null && error != null -> CenterMessage {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Couldn't load weight trend")
                    Text(error?.message.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            history != null -> {
                val data = history!!
                Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    error?.let { Text("Couldn't refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
                    Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        weightPeriods.forEach { (key, label) ->
                            if (key == period) Button(onClick = { period = key }) { Text(label) }
                            else OutlinedButton(onClick = { period = key }) { Text(label) }
                        }
                    }
                    if (data.trend.isEmpty()) {
                        EmptyPanel("No weigh-ins yet", "Log one on the web, or turn on Weight in settings, and your trend shows here.")
                    } else {
                        CardContent("Weight trend") {
                            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                TrendStat("Trend", data.trend.lastOrNull()?.kg?.let { Units.weight(it, data.unit) } ?: "–")
                                TrendStat("This period", data.summary?.let { weightChange(it.changeKg, data.unit) } ?: "–")
                                TrendStat("A week", data.summary?.let { weightChange(it.weeklyRateKg, data.unit) } ?: "–")
                            }
                            WeightChart(data)
                            if (data.raw.isEmpty()) Text("No weigh-ins in this period: the trend carries on from the last one.", style = MaterialTheme.typography.bodySmall)
                        }
                        if (data.raw.isNotEmpty()) CardContent("Weigh-ins") {
                            data.raw.asReversed().take(30).forEach { reading ->
                                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                                    Text(reading.date.take(10))
                                    Text(Units.weight(reading.kg, data.unit))
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}

@Composable
private fun TrendStat(label: String, value: String) {
    Column(horizontalAlignment = Alignment.Start) {
        Text(value, style = MaterialTheme.typography.titleSmall)
        Text(label, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun WeightChart(history: WeightHistory) {
    val trend = history.trend
    val values = trend.map { if (history.unit == "kg") it.kg else it.kg * 2.20462 } +
        history.raw.map { if (history.unit == "kg") it.kg else it.kg * 2.20462 }
    val low = values.minOrNull() ?: return
    val high = values.maxOrNull() ?: (low + 1)
    val span = (high - low).coerceAtLeast(if (history.unit == "kg") 2.0 else 4.0)
    Canvas(Modifier.fillMaxWidth().height(260.dp).testTag("weight-trend-chart")) {
        val points = trend.mapIndexed { index, point ->
            val x = if (trend.size < 2) size.width / 2 else size.width * index / (trend.size - 1)
            val value = if (history.unit == "kg") point.kg else point.kg * 2.20462
            Offset(x, (size.height - (value - low + span * 0.1) / (span * 1.2) * size.height).toFloat())
        }
        points.zipWithNext().forEach { (a, b) ->
            drawLine(Color(0xFF8E44AD), a, b, strokeWidth = 3.dp.toPx())
        }
        history.raw.forEach { reading ->
            val day = parseDay(reading.date)
            val index = trend.indexOfFirst { parseDay(it.date) == day }
            if (index >= 0) drawCircle(Color(0xFF43A047), 4.dp.toPx(), points[index])
        }
        history.goalWeightKg?.let { goal ->
            val value = if (history.unit == "kg") goal else goal * 2.20462
            val y = (size.height - (value - low + span * 0.1) / (span * 1.2) * size.height).toFloat()
            drawLine(Color(0xFF43A047).copy(alpha = .7f), Offset(0f, y), Offset(size.width, y), strokeWidth = 1.dp.toPx(), pathEffect = androidx.compose.ui.graphics.PathEffect.dashPathEffect(floatArrayOf(6f, 5f)))
        }
        if (points.size == 1) drawCircle(Color(0xFF8E44AD), 4.dp.toPx(), points.single())
    }
    Text("Trend · weigh-in dots · ${history.periodStart.orEmpty()} – ${history.periodEnd.orEmpty()}",
        style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

private fun parseDay(date: String): LocalDate? = runCatching { LocalDate.parse(date.take(10)) }.getOrNull()
private fun weightChange(kg: Double, unit: String?): String {
    val value = if (unit == "kg") kg else kg * 2.20462
    val sign = if (value > 0) "+" else if (value < 0) "−" else ""
    return "$sign${Units.number(kotlin.math.abs(value), 1)} ${if (unit == "kg") "kg" else "lb"}"
}
