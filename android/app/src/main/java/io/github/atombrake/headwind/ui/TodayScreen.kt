package io.github.atombrake.headwind.ui

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.NoticeStore
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Today
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.launch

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

    suspend fun load() {
        scope.launch { notices.load() }
        try {
            today = session.load("today")
            error = null
        } catch (e: AppError) {
            error = e
        }
    }
    androidx.compose.runtime.LaunchedEffect(Unit) { load() }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(today?.let { ActivityDates.dayTitle(it.date) } ?: "Today") }, actions = {
            if (notices.list != null) IconButton(onClick = onNotices, Modifier.testTag("notices")) {
                Icon(Icons.Filled.Notifications, contentDescription = "Notices")
            }
        })
        val data = today
        if (data == null) NotLoaded(error, ::load)
        else {
            val visible = todaySections(
                data, session.isOn(Feature.Nutrition), session.isOn(Feature.Steps),
                session.isOn(Feature.Weight), session.isOn(Feature.Goals), session.isOn(Feature.Challenges),
            )
            CardPage({ session.refreshInfo(); load() }, Modifier.testTag("today-screen")) {
                error?.let { Text("Could not refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
                notices.list?.let { NoticesCard(it, onNotices) }
                if (visible.isEmpty()) EmptyPanel("Nothing today yet", "This page shows your new activities, goals and weight.")
                if (TodaySection.Nutrition in visible) {
                    CaloriesCard(data)
                    MacrosCard(data)
                }
                if (TodaySection.Water in visible) CardContent("Water") {
                    GoalBar("", data.waterMl, data.waterGoalMl ?: data.goals?.water, " ml", WATER)
                }
                if (TodaySection.Steps in visible) CardContent("Steps") { GoalBar("", data.steps?.today, data.steps?.goal, tint = GOOD) }
                if (TodaySection.Goals in visible) GoalsCard(data.activityGoals.orEmpty())
                if (TodaySection.Challenges in visible) ChallengesCard(data.challenges.orEmpty())
                if (TodaySection.Weight in visible) WeightCard(data.weight!!, session.info?.hasWeightTrend == true, onWeight)
                if (TodaySection.Activities in visible) WorkoutsCard(data.workouts.orEmpty(), session.units)
                if (TodaySection.FoodDiary in visible) FoodDiaryCard(data.entries.orEmpty())
            }
        }
    }
}

internal val WATER = Color(0xFF1C7ED6)

/** The ring of what is left of the calorie goal (orange when over), with what was eaten, the goal and what was burned. */
@Composable
internal fun CaloriesCard(today: Today) {
    val eaten = today.eaten?.calories ?: 0.0
    val goal = today.goals?.cal
    val left = today.remaining?.calories ?: goal?.let { it - eaten }
    CardContent("Calories") {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(20.dp)) {
            val tint = if (eaten > (goal ?: Double.MAX_VALUE)) BEHIND else MaterialTheme.colorScheme.primary
            val part = (eaten / (goal ?: eaten).coerceAtLeast(1.0)).coerceIn(0.0, 1.0).toFloat()
            Box(Modifier.size(112.dp).semantics(mergeDescendants = true) {}.testTag("calories-ring"), contentAlignment = Alignment.Center) {
                Canvas(Modifier.fillMaxSize().padding(6.dp)) {
                    drawArc(tint.copy(alpha = 0.18f), 0f, 360f, false, style = Stroke(12.dp.toPx()))
                    drawArc(tint, -90f, 360f * part, false, style = Stroke(12.dp.toPx(), cap = StrokeCap.Round))
                }
                Column(horizontalAlignment = Alignment.CenterHorizontally) {
                    Text(Units.whole(left?.let { kotlin.math.abs(it) }), style = MaterialTheme.typography.titleLarge, fontWeight = FontWeight.Bold)
                    Text(if ((left ?: 0.0) < 0) "over" else "left", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            Column(verticalArrangement = Arrangement.spacedBy(10.dp)) {
                Stat(Units.whole(eaten), "Eaten")
                Stat(Units.whole(goal), "Goal")
                Stat(Units.whole(today.burned), today.burnSource?.let { "Burned · $it" } ?: "Burned")
            }
        }
    }
}

@Composable
internal fun MacrosCard(today: Today) {
    val eaten = today.eaten
    val goals = today.goals
    CardContent("Macros") {
        GoalBar("Protein", eaten?.protein, goals?.protein, " g", Color(0xFFE64980))
        GoalBar("Carbs", eaten?.carbs, goals?.carbs, " g", Color(0xFFD9B400))
        GoalBar("Fat", eaten?.fat, goals?.fat, " g", Color(0xFF9C4DCC))
        GoalBar("Fibre", eaten?.fibre, goals?.fibre, " g", GOOD)
        if (goals?.salt != null) {                               // a server that knows saturated fat and salt
            GoalBar("Saturated fat", eaten?.satFat, goals.satFat, " g", Color(0xFFA0703C))
            GoalBar("Salt", eaten?.salt, goals.salt, " g", Color(0xFF0C8599), places = 1)
        }
    }
}

/** Your goals: the bar is green when you reached one, and orange when you are behind an even pace. */
@Composable
private fun GoalsCard(goals: List<Today.ActivityGoal>) {
    CardContent("Goals") {
        goals.forEach { goal ->
            Column(Modifier.semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(listOfNotNull(goal.icon?.takeIf { it.isNotEmpty() }, goal.title).joinToString(" "), Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
                    Text(goal.doneText.orEmpty(), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
                Bar((goal.pct ?: 0.0) / 100, if (goal.reached) GOOD else if (goal.status == "behind") BEHIND else MaterialTheme.colorScheme.primary)
                Text(goal.caption, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

/** The challenges that you are in, and invitations: your place, your total and who leads. */
@Composable
private fun ChallengesCard(challenges: List<Today.ChallengeStanding>) {
    CardContent("Challenges") {
        challenges.forEach { c ->
            Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Column(Modifier.weight(1f)) {
                    Text("${c.icon ?: "🏅"} ${c.name}", style = MaterialTheme.typography.titleSmall)
                    c.standing?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
                    c.leaderLine?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                }
                if (c.invitation != true) c.daysLeft?.let {
                    Text(if (it == 1) "Last day" else "$it days left", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
        }
    }
}

@Composable
private fun WeightCard(weight: Today.WeightSnapshot, canOpenTrend: Boolean, onClick: () -> Unit) {
    val content: @Composable ColumnScope.() -> Unit = {
        Text("Weight", style = MaterialTheme.typography.titleMedium)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Stat(weight.trend?.let { Units.weight(it, weight.unit) } ?: "–", "Trend", Modifier.weight(1f))
            Stat(weight.raw?.let { Units.weight(it, weight.unit) } ?: "Not logged", "Today", Modifier.weight(1f))
            weight.bodyFat?.let { Stat("${Units.number(it, 1)}%", "Body fat", Modifier.weight(1f)) }
            if (canOpenTrend) Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = "Weight trend", tint = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
    val inside = Modifier.fillMaxWidth().padding(16.dp)
    if (canOpenTrend) Card(onClick = onClick, Modifier.testTag("weight-card")) { Column(inside, verticalArrangement = Arrangement.spacedBy(8.dp), content = content) }
    else Card { Column(inside, verticalArrangement = Arrangement.spacedBy(8.dp), content = content) }
}

/** The other activities of the day, each with its icon: distance where the sport has one, then time. */
@Composable
private fun WorkoutsCard(workouts: List<Today.Workout>, units: Units) {
    CardContent("Activities") {
        workouts.forEach { w ->
            Row(Modifier.fillMaxWidth().semantics(mergeDescendants = true) {}, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                Icon(sportIcon(w.sport), contentDescription = null, tint = MaterialTheme.colorScheme.primary)
                Column(Modifier.weight(1f)) {
                    Text(w.name ?: w.label ?: w.sport ?: "Activity", style = MaterialTheme.typography.bodyMedium)
                    if (w.name != null) (w.label ?: w.sport)?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                }
                val distance = w.distance?.takeIf { it > 0 }?.let { d -> Sport.of(w.sport)?.let { units.distance(d, it) } ?: units.distance(d) }
                Text(listOfNotNull(distance, w.movingTime?.let { Units.duration(it) }).joinToString(" · "),
                    style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
}

@Composable
private fun FoodDiaryCard(entries: List<Today.FoodEntry>) {
    CardContent("Food diary") {
        if (entries.isEmpty()) Text("Nothing logged yet today.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        val order = listOf("breakfast", "lunch", "dinner", "snacks")
        val grouped = entries.groupBy { it.mealType ?: "Other" }.toSortedMap(compareBy<String> { order.indexOf(it.lowercase()).let { index -> if (index < 0) 99 else index } }.thenBy { it })
        grouped.forEach { (meal, rows) ->
            Row(Modifier.fillMaxWidth()) {
                Text(meal.replaceFirstChar { it.uppercase() }, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall)
                Text("${Units.whole(rows.sumOf { it.calories ?: 0.0 })} kcal", style = MaterialTheme.typography.bodySmall)
            }
            rows.forEach { entry ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                    Text(entry.foodName + (entry.brand?.let { " · $it" } ?: ""), Modifier.weight(1f))
                    Text("${Units.whole(entry.calories)} kcal", color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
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
