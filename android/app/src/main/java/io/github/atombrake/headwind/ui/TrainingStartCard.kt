package io.github.atombrake.headwind.ui

import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.NoticeDestination
import io.github.atombrake.headwind.core.TrainingPage
import io.github.atombrake.headwind.core.Units

/** The way to a plan when there is none: the words of the server, and buttons that open its pages. Plans are made on the web only. */
@Composable
internal fun TrainingStart(start: TrainingPage.Start) {
    val context = LocalContext.current
    val server = LocalSession.current.pairing?.server
    Column(Modifier.fillMaxWidth().testTag("training-start"), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text(start.title, style = MaterialTheme.typography.titleSmall)
        Text(start.text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            start.actions.forEachIndexed { i, action ->
                val url = server?.let { NoticeDestination.page(action.url, external = false, it) } ?: return@forEachIndexed
                if (i == 0) Button(onClick = { openWeb(context, url) }) { Text(action.label) }
                else OutlinedButton(onClick = { openWeb(context, url) }) { Text(action.label) }
            }
        }
    }
}

/** Training on Today, as the card of the web's dashboard: the next workouts, and the plan or the way to one. */
@Composable
internal fun TrainingTodayCard() {
    if (LocalSession.current.info?.hasTraining != true) return
    val page = headwindApp().training.page ?: return
    val coming = page.coming
    if (coming.isEmpty() && page.plan == null && page.start == null) return
    CardContent("Training") {
        if (coming.isNotEmpty() || page.plan != null) Row(
            Modifier.fillMaxWidth().clickable { MainActivity.section = TrainingSection.Training; MainActivity.openTab = Tab.Overview }.testTag("training-today"),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                coming.forEach { workout ->
                    Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                        Icon(sportIcon(workout.sport), contentDescription = workout.sportLabel, tint = MaterialTheme.colorScheme.primary)
                        Column {
                            Text(workout.title, style = MaterialTheme.typography.titleSmall)
                            Small("${if (workout.day == page.today) "Today" else ActivityDates.weekday(workout.day)} · ${Units.duration(workout.secs)}")
                        }
                    }
                }
                page.plan?.let { Small("${it.name}: ${it.done} of ${it.due} workouts done") }
            }
            Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        page.start?.let { TrainingStart(it) }
    }
}
