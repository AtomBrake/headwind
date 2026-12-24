package io.github.atombrake.headwind.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CardDefaults
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.NoticeStore
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Today
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.launch
import java.time.LocalDate

internal enum class TodaySection { Nutrition, Water, Steps, Goals, Challenges, Weight, FoodDiary, Activities }

internal fun todaySections(today: Today, nutrition: Boolean, steps: Boolean, weight: Boolean, goals: Boolean, challenges: Boolean): Set<TodaySection> =
    buildSet {
        if (nutrition) { add(TodaySection.Nutrition); add(TodaySection.Water); add(TodaySection.FoodDiary) }
        if (steps && today.steps != null) add(TodaySection.Steps)
        if (goals && !today.activityGoals.isNullOrEmpty()) add(TodaySection.Goals)
        if (challenges && !today.challenges.isNullOrEmpty()) add(TodaySection.Challenges)
        if ((weight || nutrition) && today.weight?.let { it.raw != null || it.trend != null } == true) add(TodaySection.Weight)
        if (!today.workouts.isNullOrEmpty()) add(TodaySection.Activities)
    }

@Composable
fun TodayScreen(notices: NoticeStore, onWeight: () -> Unit, onNotices: () -> Unit) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var today by remember { mutableStateOf<Today?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var loading by remember { mutableStateOf(false) }

    suspend fun load() {
        loading = true
        scope.launch { notices.load() }
        try {
            today = session.load("today")
            error = null
        } catch (e: AppError) {
            error = e
        } finally {
            loading = false
        }
    }
    androidx.compose.runtime.LaunchedEffect(Unit) { load() }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(today?.let { todayTitle(it.date) } ?: "Today") }, actions = {
            if (notices.list != null) IconButton(onClick = onNotices, Modifier.testTag("notices")) {
                Icon(Icons.Filled.Notifications, contentDescription = "Notices")
            }
        })
        when {
            today == null && loading -> CenterMessage { CircularProgressIndicator() }
            today == null && error != null -> CenterMessage {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Couldn't load Today")
                    Text(error?.message.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            today != null -> {
                val data = today!!
                val visible = todaySections(
                    data, session.isOn(Feature.Nutrition), session.isOn(Feature.Steps),
                    session.isOn(Feature.Weight), session.isOn(Feature.Goals), session.isOn(Feature.Challenges),
                )
                Column(
                    Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp),
                ) {
                    error?.let { Text("Couldn't refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
                    notices.list?.let { NoticesCard(it, onNotices) }
                    if (visible.isEmpty()) EmptyPanel("Nothing today yet", "Your activities, goals and weight show here as they come in.")
                    if (TodaySection.Nutrition in visible) NutritionCards(data)
                    if (TodaySection.Water in visible) {
                        ProgressCard("Water", data.waterMl ?: 0.0, data.waterGoalMl ?: data.goals?.water, "ml", MaterialTheme.colorScheme.primary)
                    }
                    if (TodaySection.Steps in visible) {
                        val steps = data.steps!!
                        ProgressCard("Steps", steps.today ?: 0.0, steps.goal, "steps", MaterialTheme.colorScheme.tertiary)
                    }
                    if (TodaySection.Goals in visible) GoalsCard(data.activityGoals.orEmpty())
                    if (TodaySection.Challenges in visible) ChallengesCard(data.challenges.orEmpty())
                    if (TodaySection.Weight in visible) WeightCard(data.weight!!, session.info?.hasWeightTrend == true, onWeight)
                    if (TodaySection.Activities in visible) WorkoutsCard(data.workouts.orEmpty(), session.units)
                    if (TodaySection.FoodDiary in visible) FoodDiaryCard(data.entries.orEmpty())
                    OutlinedButton(onClick = { scope.launch { load() } }, Modifier.fillMaxWidth().testTag("today-refresh")) {
                        Text(if (loading) "Refreshing…" else "Refresh")
                    }
                }
            }
        }
    }
}

@Composable
private fun NutritionCards(today: Today) {
    val eaten = today.eaten
    val goal = today.goals?.cal
    val calories = eaten?.calories ?: 0.0
    Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
        CardContent("Calories") {
            Text("${Units.whole(calories)} kcal eaten", style = MaterialTheme.typography.titleMedium)
            if (goal != null) {
                LinearProgressIndicator(progress = { (calories / goal.coerceAtLeast(1.0)).coerceIn(0.0, 1.0).toFloat() }, Modifier.fillMaxWidth())
                val remaining = today.remaining?.calories ?: (goal - calories)
                Text(if (remaining < 0) "${Units.whole(kotlin.math.abs(remaining))} kcal over · goal ${Units.whole(goal)}"
                    else "${Units.whole(remaining)} kcal left · goal ${Units.whole(goal)}")
            }
            today.burned?.let { Text("${Units.whole(it)} kcal burned${today.burnSource?.let { source -> " · $source" } ?: ""}") }
        }
        CardContent("Macros") {
            MacroLine("Protein", eaten?.protein, today.goals?.protein)
            MacroLine("Carbs", eaten?.carbs, today.goals?.carbs)
            MacroLine("Fat", eaten?.fat, today.goals?.fat)
            MacroLine("Fibre", eaten?.fibre, today.goals?.fibre)
            if (today.goals?.salt != null) {
                MacroLine("Saturated fat", eaten?.satFat, today.goals.satFat)
                MacroLine("Salt", eaten?.salt, today.goals.salt)
            }
        }
    }
}

@Composable
private fun MacroLine(label: String, value: Double?, goal: Double?) {
    val amount = value ?: 0.0
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Text(label, Modifier.weight(1f))
        Text("${Units.whole(amount)} / ${Units.whole(goal)} g", color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
    if (goal != null && goal > 0) LinearProgressIndicator(progress = { (amount / goal).coerceIn(0.0, 1.0).toFloat() }, Modifier.fillMaxWidth())
}

@Composable
private fun ProgressCard(title: String, value: Double, goal: Double?, unit: String, tint: androidx.compose.ui.graphics.Color) {
    CardContent(title) {
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
            Text("${Units.whole(value)} $unit")
            Text(goal?.let { "Goal ${Units.whole(it)} $unit" } ?: "No goal set", color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        if (goal != null && goal > 0) LinearProgressIndicator(
            progress = { (value / goal).coerceIn(0.0, 1.0).toFloat() },
            modifier = Modifier.fillMaxWidth(),
            color = tint,
        )
    }
}

@Composable
private fun GoalsCard(goals: List<Today.ActivityGoal>) {
    CardContent("Goals") {
        goals.forEachIndexed { index, goal ->
            if (index > 0) HorizontalDivider()
            Text("${goal.icon.orEmpty()} ${goal.title}", style = MaterialTheme.typography.titleSmall)
            goal.doneText?.let { Text(it, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            LinearProgressIndicator(
                progress = { ((goal.pct ?: 0.0) / 100).coerceIn(0.0, 1.0).toFloat() },
                Modifier.fillMaxWidth(),
                color = if (goal.status == "done") MaterialTheme.colorScheme.tertiary else MaterialTheme.colorScheme.primary,
            )
            Text(if (goal.status == "done") "Reached" else listOfNotNull(goal.toGoText?.let { "$it to go" }, goal.daysLeft?.let { "$it days left" }).joinToString(" · "),
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun ChallengesCard(challenges: List<Today.ChallengeStanding>) {
    CardContent("Challenges") {
        challenges.forEachIndexed { index, challenge ->
            if (index > 0) HorizontalDivider()
            Text("${challenge.icon ?: "🏅"} ${challenge.name}", style = MaterialTheme.typography.titleSmall)
            val standing = when {
                challenge.invitation == true -> "Invitation${challenge.creator?.let { " from $it" } ?: ""}"
                challenge.place != null -> "${challenge.place} of ${challenge.of ?: challenge.place}${challenge.text?.let { " · $it" } ?: ""}"
                else -> challenge.text
            }
            standing?.let { Text(it) }
            challenge.leader?.let { Text(if (challenge.leaderIsMe == true) "You lead" else "$it leads${challenge.leaderText?.let { text -> " · $text" } ?: ""}",
                style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            challenge.daysLeft?.let { Text(if (it == 1) "Last day" else "$it days left", style = MaterialTheme.typography.bodySmall) }
        }
    }
}

@Composable
private fun WeightCard(weight: Today.WeightSnapshot, canOpenTrend: Boolean, onClick: () -> Unit) {
    val content: @Composable ColumnScope.() -> Unit = {
        Text("Weight", style = MaterialTheme.typography.titleMedium)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(20.dp)) {
            Text("Trend\n${weight.trend?.let { Units.weight(it, weight.unit) } ?: "–"}")
            Text("Today\n${weight.raw?.let { Units.weight(it, weight.unit) } ?: "Not logged"}")
            weight.bodyFat?.let { Text("Body fat\n${Units.number(it, 1)}%") }
        }
        if (canOpenTrend) Text("View trend", style = MaterialTheme.typography.labelLarge, color = MaterialTheme.colorScheme.primary)
    }
    if (canOpenTrend) Card(onClick = onClick, colors = CardDefaults.cardColors()) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            content()
        }
    } else Card {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) { content() }
    }
}

@Composable
private fun WorkoutsCard(workouts: List<Today.Workout>, units: Units) {
    CardContent("Activities") {
        workouts.forEachIndexed { index, item ->
            if (index > 0) HorizontalDivider()
            Text(item.name ?: item.label ?: item.sport ?: "Activity", style = MaterialTheme.typography.titleSmall)
            val distance = item.distance?.takeIf { it > 0 }?.let { d ->
                Sport.of(item.sport)?.let { units.distance(d, it) } ?: units.distance(d)
            }
            Text(listOfNotNull(item.label, distance, item.movingTime?.let { Units.duration(it) }).distinct().joinToString(" · "),
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun FoodDiaryCard(entries: List<Today.FoodEntry>) {
    CardContent("Food diary") {
        if (entries.isEmpty()) Text("Nothing logged yet today.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        val order = listOf("breakfast", "lunch", "dinner", "snacks")
        val grouped = entries.groupBy { it.mealType ?: "Other" }.toSortedMap(compareBy { order.indexOf(it.lowercase()).let { index -> if (index < 0) 99 else index } })
        grouped.forEach { (meal, rows) ->
            Text(meal.replaceFirstChar { it.uppercase() }, style = MaterialTheme.typography.titleSmall)
            rows.forEach { entry ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(entry.foodName + (entry.brand?.let { " · $it" } ?: ""), Modifier.weight(1f))
                    Text("${Units.whole(entry.calories)} kcal", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            Text("${Units.whole(rows.sumOf { it.calories ?: 0.0 })} kcal", style = MaterialTheme.typography.bodySmall)
        }
    }
}

@Composable
internal fun CardContent(title: String, content: @Composable ColumnScope.() -> Unit) {
    Card {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            content()
        }
    }
}

@Composable
internal fun EmptyPanel(title: String, detail: String) {
    Card {
        Column(Modifier.fillMaxWidth().padding(20.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(title, style = MaterialTheme.typography.titleMedium)
            Text(detail, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
internal fun CenterMessage(content: @Composable () -> Unit) {
    Column(Modifier.fillMaxSize().padding(28.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
        content()
    }
}

private fun todayTitle(date: String): String = runCatching {
    val day = LocalDate.parse(date.take(10))
    if (day == LocalDate.now()) "Today" else day.toString()
}.getOrDefault("Today")
