package io.github.atombrake.headwind.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.ScrollState
import androidx.compose.foundation.background
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.gestures.awaitHorizontalTouchSlopOrCancellation
import androidx.compose.foundation.gestures.horizontalDrag
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.SegmentedButton
import androidx.compose.material3.SegmentedButtonDefaults
import androidx.compose.material3.SingleChoiceSegmentedButtonRow
import androidx.compose.material3.Text
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.drawscope.DrawScope
import androidx.compose.ui.graphics.drawscope.clipRect
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.drawText
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.rememberTextMeasurer
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Units
import kotlin.math.ceil
import kotlin.math.floor
import kotlin.math.log10
import kotlin.math.pow
import kotlinx.coroutines.launch

/** The colours that the web and the iPhone app use for good, behind and bad, on bars, dots and lines. Text has those of [LocalStatus]. */
internal val GOOD = Color(0xFF2E9E4F)
internal val BEHIND = Color(0xFFF08C00)
internal val BAD = Color(0xFFE03131)

/** A number with its caption below, for a grid of figures (the iPhone's Stat). TalkBack reads the two together. */
@Composable
internal fun Stat(value: String, caption: String, modifier: Modifier = Modifier, tint: Color = Color.Unspecified) {
    Column(modifier.semantics(mergeDescendants = true) {}.testTag("stat-$caption")) {
        Text(value, style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.SemiBold, color = tint, maxLines = 1, overflow = TextOverflow.Ellipsis)
        Text(caption, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

internal data class Figure(val value: String, val caption: String, val tint: Color = Color.Unspecified)

/** The figures in rows of [columns], each column as wide as the others. */
@Composable
internal fun StatGrid(figures: List<Figure>, columns: Int = 2) {
    figures.chunked(columns).forEach { row ->
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            row.forEach { Stat(it.value, it.caption, Modifier.weight(1f), it.tint) }
            repeat(columns - row.size) { Spacer(Modifier.weight(1f)) }
        }
    }
}

/** A bar with "value / goal" (the iPhone's GoalBar): orange when over the goal. [places]: decimals, for salt. */
@Composable
internal fun GoalBar(label: String, value: Double?, goal: Double?, unit: String = "", tint: Color = Accent, places: Int = 0) {
    fun shown(v: Double?) = if (places > 0 && v != null) Units.upTo(v, places) else Units.whole(v)
    Column(Modifier.semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(Modifier.fillMaxWidth()) {
            Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            Text(shown(value) + (goal?.let { " / ${shown(it)}" } ?: "") + unit, style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Bar((value ?: 0.0) / (goal ?: 1.0).coerceAtLeast(1.0), if (goal != null && (value ?: 0.0) > goal) BEHIND else tint)
    }
}

/** A progress bar without the dot and the gap that Material draws at its end. */
@Composable
internal fun Bar(fraction: Double, tint: Color) {
    LinearProgressIndicator(
        progress = { fraction.coerceIn(0.0, 1.0).toFloat() }, modifier = Modifier.fillMaxWidth(), color = tint,
        trackColor = tint.copy(alpha = 0.18f), gapSize = 0.dp, drawStopIndicator = {},
    )
}

/** Round numbers from [lo] to [hi] for the lines of a chart, approximately [count] of them: steps of 1, 2 or 5 and their tens. */
internal fun ticks(lo: Double, hi: Double, count: Int = 4): List<Double> {
    if (!(hi > lo)) return listOf(lo)
    val rough = (hi - lo) / count
    val power = 10.0.pow(floor(log10(rough)))
    val step = power * when { rough / power < 1.5 -> 1; rough / power < 3.5 -> 2; rough / power < 7.5 -> 5; else -> 10 }
    val first = ceil(lo / step - 1e-9)
    return generateSequence(0) { it + 1 }.map { (first + it) * step }.takeWhile { it <= hi + step * 1e-9 }.toList()
}

/** Round times for an axis in seconds: steps of 1, 2, 5, 10, 15 or 30 s, and the same in minutes and hours. */
internal fun timeTicks(lo: Double, hi: Double, count: Int = 4): List<Double> {
    if (!(hi > lo)) return listOf(lo)
    val steps = listOf(1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 18000, 36000)
    val step = (steps.firstOrNull { (hi - lo) / it <= count + 0.5 } ?: 86400).toDouble()
    return generateSequence(ceil(lo / step)) { it + 1 }.map { it * step }.takeWhile { it <= hi }.toList()
}

/** Where a chart draws: fractions of its width, and values of its axis, as places on the canvas. */
internal class Plot(val scope: DrawScope, private val left: Float, private val right: Float, private val top: Float, private val bottom: Float,
                    private val lo: Double, private val hi: Double) {
    val width get() = right - left
    fun x(fraction: Double): Float = left + (fraction * width).toFloat()
    fun y(value: Double): Float = bottom - ((value - lo) / (hi - lo).coerceAtLeast(1e-9) * (bottom - top)).toFloat()
    val floor get() = bottom
    val ceiling get() = top
    fun at(fraction: Double, value: Double) = Offset(x(fraction), y(value))
}

/**
 * A chart's axes: a faint line and a label for each of [yTicks], and the [xLabels] below at their fractions of the width. [draw] draws in
 * between. Label text follows the theme, thus it can be read on a dark screen.
 */
@Composable
internal fun Chart(
    lo: Double, hi: Double, yTicks: List<Double>, yLabel: (Double) -> String, xLabels: List<Pair<Double, String>>,
    modifier: Modifier = Modifier, height: Dp = 160.dp, draw: DrawScope.(Plot) -> Unit,
) {
    val measurer = rememberTextMeasurer()
    val style = TextStyle(color = MaterialTheme.colorScheme.onSurfaceVariant, fontSize = 11.sp)
    val line = MaterialTheme.colorScheme.outlineVariant
    Canvas(modifier.fillMaxWidth().height(height)) {
        val labels = yTicks.map { it to measurer.measure(yLabel(it), style, maxLines = 1) }
        val left = (labels.maxOfOrNull { it.second.size.width } ?: 0) + 6.dp.toPx()
        val texts = xLabels.map { it.first to measurer.measure(it.second, style, maxLines = 1) }
        val below = (texts.maxOfOrNull { it.second.size.height } ?: 0).let { if (it > 0) it + 4.dp.toPx() else 4.dp.toPx() }
        val above = (labels.maxOfOrNull { it.second.size.height } ?: 0) / 2f
        val plot = Plot(this, left, size.width, above, size.height - below, lo, hi)
        labels.forEach { (value, text) ->
            val y = plot.y(value)
            drawLine(line, Offset(left, y), Offset(size.width, y), 1f)
            drawText(text, topLeft = Offset(left - 6.dp.toPx() - text.size.width, y - text.size.height / 2f))
        }
        clipRect(left, 0f, size.width, plot.floor + 3.dp.toPx()) { this@Canvas.draw(plot) }
        var end = Float.NEGATIVE_INFINITY                      // one that would touch the label before it is left out
        texts.forEach { (at, text) ->
            val x = (plot.x(at) - text.size.width / 2f).coerceIn(left, (size.width - text.size.width).coerceAtLeast(left))
            if (x > end + 6.dp.toPx()) {
                drawText(text, topLeft = Offset(x, size.height - text.size.height))
                end = x + text.size.width
            }
        }
    }
}

@Composable
internal fun PrBadge() {
    Text("PR", style = MaterialTheme.typography.labelSmall, fontWeight = FontWeight.Bold, color = MaterialTheme.colorScheme.onPrimary,
        modifier = Modifier.background(MaterialTheme.colorScheme.primary, RoundedCornerShape(4.dp)).padding(horizontal = 5.dp, vertical = 1.dp))
}


/** Where a chart's lines start, and how wide they are, in pixels: known when it has drawn. */
internal class ChartEdges(var left: Float = 0f, var width: Float = 1f)

/** Gives the place under a finger that drags along a chart or taps it, 0 at the start and 1 at the end. Sideways only, thus the page still
 * scrolls. [key]: what the chart shows. */
internal fun Modifier.readsAlong(key: Any?, edges: ChartEdges, onRead: (Double) -> Unit): Modifier = pointerInput(key) {
    awaitEachGesture {
        val down = awaitFirstDown(requireUnconsumed = false)
        fun read(x: Float) = onRead(((x - edges.left) / edges.width).toDouble().coerceIn(0.0, 1.0))
        val drag = awaitHorizontalTouchSlopOrCancellation(down.id) { change, _ -> change.consume(); read(change.position.x) }
        if (drag != null) horizontalDrag(drag.id) { it.consume(); read(it.position.x) }
        else if (currentEvent.changes.any { it.id == down.id && !it.pressed && !it.isConsumed }) read(down.position.x)      // a tap, and not a scroll
    }
}

/** A page of cards that scrolls and that you pull down to load again, as each page of the iPhone app. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun CardPage(
    onRefresh: suspend () -> Unit, modifier: Modifier = Modifier,
    scroll: ScrollState = rememberScrollState(),
    content: @Composable ColumnScope.() -> Unit,
) {
    val scope = rememberCoroutineScope()
    var refreshing by remember { mutableStateOf(false) }
    PullToRefreshBox(
        isRefreshing = refreshing,
        onRefresh = {
            scope.launch {
                refreshing = true
                try { onRefresh() } finally { refreshing = false }
            }
        },
        modifier = modifier.fillMaxSize(),
    ) {
        Column(Modifier.fillMaxSize().verticalScroll(scroll).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp), content = content)
    }
}

/** What a page shows before it has its data: a spinner, or why it could not load with **Try again**. */
@Composable
internal fun NotLoaded(error: AppError?, retry: suspend () -> Unit) {
    val scope = rememberCoroutineScope()
    CenterMessage {
        if (error == null) CircularProgressIndicator()
        else Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
            Text("Could not connect to Headwind", style = MaterialTheme.typography.titleMedium)
            Text(error.message, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Button(onClick = { scope.launch { retry() } }) { Text("Try again") }
        }
    }
}

/** A choice of a few, side by side (the iPhone's segmented picker). */
@Composable
internal fun Segmented(choices: List<Pair<String, String>>, chosen: String, onPick: (String) -> Unit) {
    SingleChoiceSegmentedButtonRow(Modifier.fillMaxWidth()) {
        choices.forEachIndexed { i, (key, label) ->
            SegmentedButton(
                selected = key == chosen, onClick = { onPick(key) },
                shape = SegmentedButtonDefaults.itemShape(i, choices.size), icon = {},
                modifier = Modifier.testTag("choice-$key"),
            ) { Text(label, maxLines = 1, style = MaterialTheme.typography.labelLarge) }
        }
    }
}
