package io.github.atombrake.headwind.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.SameRoute
import io.github.atombrake.headwind.core.Units

/** The Same route card of the web (templates/_matched.html) and the iPhone: the other times this way, by moving time. A row opens its activity. */
@Composable
internal fun SameRouteCard(m: SameRoute, onOpen: (ActivityItem) -> Unit) {
    var open by rememberSaveable { mutableStateOf(false) }
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    val accent = MaterialTheme.colorScheme.primary
    CardContent("Same route") {
        Text("${m.total} times since ${ActivityDates.short(m.first)}, by moving time", Modifier.testTag("same-route"),
            style = MaterialTheme.typography.bodySmall, color = faint)
        val delta = m.deltaS
        val median = m.medianS
        StatGrid(listOf(
            Figure(Units.ordinal(m.rank), "quickest of ${m.total}"),
            if (delta != null && median != null) Figure(Units.gap(delta), "vs your last ${m.recentCount} (typical ${Units.clock(median)})",
                if (delta < 0) LocalStatus.current.good else if (delta > 0) LocalStatus.current.bad else androidx.compose.ui.graphics.Color.Unspecified)
            else Figure("First", "time this way"),
        ))
        val times = m.series.mapNotNull { p -> ActivityDates.day(p.date)?.let { it to p } }
        if (times.isNotEmpty()) DateChart(times.map { it.first }, times.map { it.second.movingS }, { Units.clock(it) }) { plot, at ->
            times.sortedBy { it.second.current }.forEach { (day, p) ->
                drawCircle(if (p.current) accent else faint.copy(alpha = 0.6f), (if (p.current) 6.dp else 3.dp).toPx(), plot.at(at(day), p.movingS))
            }
        }
        Text("Quickest: ${Units.clock(m.best.movingS)} on ${ActivityDates.short(m.best.date)}" + if (m.rank == 1) " (this one was quicker)" else "",
            style = MaterialTheme.typography.bodySmall, color = faint)
        if (m.recent.isNotEmpty()) {
            TextButton(onClick = { open = !open }, Modifier.testTag("same-route-times")) {
                Text(if (open) "Hide the times" else if (m.recentCount > 0) "Your last ${m.recentCount} here, newest first" else "Since then, newest first")
            }
            val now = m.series.firstOrNull { it.current }?.movingS
            if (open) m.recent.forEachIndexed { i, o ->
                if (i > 0) HorizontalDivider()
                Row(Modifier.fillMaxWidth().clickable { onOpen(ActivityItem(id = o.id, name = o.name, sport = o.sport, date = o.date)) }.padding(vertical = 6.dp).testTag("same-route-row"),
                    horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(o.name ?: "Activity", style = MaterialTheme.typography.bodyMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(listOfNotNull(ActivityDates.short(o.date), o.wind).joinToString(" · "), style = MaterialTheme.typography.bodySmall, color = faint)
                    }
                    Column(horizontalAlignment = Alignment.End) {
                        Text(Units.clock(o.movingS), style = MaterialTheme.typography.titleSmall)
                        now?.let { Text("${Units.gap(o.movingS - it)} vs this", style = MaterialTheme.typography.bodySmall, color = faint) }
                    }
                }
            }
        }
    }
}
