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
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Card
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Snackbar
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import io.github.atombrake.headwind.core.DiaryDay
import io.github.atombrake.headwind.core.DiaryRow
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.Food
import io.github.atombrake.headwind.core.FoodLogBody
import io.github.atombrake.headwind.core.MealGuess
import io.github.atombrake.headwind.core.NoticeStore
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Today
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.delay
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

private sealed interface Said {
    /** An entry just deleted, while Undo is offered. */
    data class Deleted(val row: DiaryRow, val day: String) : Said
    data class Saved(val name: String) : Said
}

/** [meal] null: the whole day. */
private data class Copying(val meal: Today.Meal?, val day: String)
private data class SavingMeal(val label: String, val foods: List<FoodLogBody>)

/** The day's figures, goals and food (ios/Headwind/Today/TodayView.swift), from the diary, which has this phone's own changes in it. */
@Composable
internal fun TodayScreen(notices: NoticeStore, food: FoodNav, onWeight: () -> Unit, onNotices: () -> Unit) {
    val session = LocalSession.current
    val diary = LocalDiary.current
    val training = headwindApp().training
    val scope = rememberCoroutineScope()
    var said by remember { mutableStateOf<Said?>(null) }
    var copying by remember { mutableStateOf<Copying?>(null) }
    var saving by remember { mutableStateOf<SavingMeal?>(null) }
    val canLog = session.info?.canLogFood == true
    val wholeDiary = session.info?.hasWholeDiary == true

    suspend fun load() {
        scope.launch { notices.load() }
        scope.launch { training.load() }
        diary.refresh()
    }
    LaunchedEffect(Unit) { load() }

    fun save(name: String, foods: List<FoodLogBody>) = scope.launch {
        try {
            diary.saveMeal(name, foods)
            said = Said.Saved(name)
        } catch (e: AppError) {
            diary.problem = "Headwind could not save “$name” as a meal: ${e.message}"
        }
    }

    val data = diary.shown
    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(data?.let { ActivityDates.dayTitle(it.date) } ?: "Today") }, actions = {
            if (notices.list != null) IconButton(onClick = onNotices, Modifier.testTag("notices")) {
                Icon(Icons.Filled.Notifications, contentDescription = "Notices")
            }
            val meals = data?.meals.orEmpty()
            val meal = meals.firstOrNull { it.key == MealGuess.key() } ?: meals.firstOrNull()
            if (canLog && data != null && meal != null) IconButton(onClick = { food.open(FoodStep.Add(meal, data.date)) }, Modifier.testTag("add-food")) {
                Icon(Icons.Filled.Add, contentDescription = "Add food")
            }
        })
        if (data == null) NotLoaded(diary.error, ::load)
        else {
            val visible = todaySections(
                data, session.isOn(Feature.Nutrition), session.isOn(Feature.Steps),
                session.isOn(Feature.Weight), session.isOn(Feature.Goals), session.isOn(Feature.Challenges),
            )
            Box(Modifier.weight(1f)) {
                CardPage({ session.refreshInfo(); load() }, Modifier.testTag("today-screen")) {
                    if (TodaySection.Nutrition in visible && wholeDiary) DiaryDayBar(data.meals.orEmpty(), canLog) { copying = Copying(it, data.date) }
                    DiaryNotice()
                    if (diary.isToday) notices.list?.let { NoticesCard(it, onNotices) }
                    if (diary.isToday) TrainingTodayCard()
                    if (visible.isEmpty()) EmptyPanel("Nothing today yet", "This page shows your new activities, goals and weight.")
                    if (TodaySection.Nutrition in visible && diary.isLoaded) {      // a day that hasn't been loaded isn't one with nothing eaten
                        CaloriesCard(data)
                        MacrosCard(data)
                    }
                    if (TodaySection.Water in visible) WaterCard(data, canLog)
                    if (TodaySection.Steps in visible) CardContent("Steps") { GoalBar("", data.steps?.today, data.steps?.goal, tint = GOOD) }
                    if (TodaySection.Goals in visible) GoalsCard(data.activityGoals.orEmpty())
                    if (TodaySection.Challenges in visible) ChallengesCard(data.challenges.orEmpty())
                    if (TodaySection.Weight in visible) WeightCard(data.weight!!, diary.isToday, session.info?.hasWeightTrend == true, onWeight)
                    if (TodaySection.Activities in visible) WorkoutsCard(data.workouts.orEmpty(), session.units)
                    if (TodaySection.FoodDiary in visible) DiaryCard(
                        data.meals.orEmpty(), diary.rows, canLog,
                        onAdd = { food.open(FoodStep.Add(it, data.date)) },
                        onEdit = { row -> row.ref?.let { food.open(FoodStep.Card(Food.of(row.entry), row.entry.mealType ?: FoodLogBody.UNCATEGORISED, data.date, entry = it)) } },
                        // Deleted straight away with an Undo, as on the web: a mis-tap shouldn't cost an entry
                        onDelete = { row -> row.ref?.let { diary.delete(it, row.entry.foodName, data.date); said = Said.Deleted(row, data.date) } },
                        onSave = if (wholeDiary) { { section -> saving = SavingMeal(section.meal.label, section.rows.map { FoodLogBody.again(it.entry, data.date) }) } } else null,
                        onCopy = if (wholeDiary) { { copying = Copying(it, data.date) } } else null,
                    )
                }
                said?.let { now ->
                    LaunchedEffect(now) { delay(6000); said = null }
                    Snackbar(
                        Modifier.align(Alignment.BottomCenter).padding(12.dp),
                        action = { if (now is Said.Deleted) TextButton(onClick = { diary.log(FoodLogBody.again(now.row.entry, now.day)); said = null }, Modifier.testTag("undo-delete")) { Text("Undo") } },
                    ) { Text(when (now) { is Said.Deleted -> "Deleted ${now.row.entry.foodName}"; is Said.Saved -> "Saved “${now.name}” in Recipes" }) }
                }
            }
        }
    }
    copying?.let { c ->
        AlertDialog(
            onDismissRequest = { copying = null },
            title = { Text("Copy ${c.meal?.label ?: "whole day"} from ${diary.label(DiaryDay.move(c.day, -1))}?") },
            confirmButton = { TextButton(onClick = { copying = null; diary.copyDayBefore(c.meal, c.day) }) { Text("Copy") } },
            dismissButton = { TextButton(onClick = { copying = null }) { Text("Cancel") } },
        )
    }
    saving?.let { s ->
        val name = rememberTextFieldState()
        AlertDialog(
            onDismissRequest = { saving = null },
            title = { Text("Save as meal") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text("${s.label}: you find it in Recipes when you add food.")
                    WordRow("Meal name", name, "meal-name")
                }
            },
            confirmButton = { TextButton(onClick = { saving = null; save(name.words, s.foods) }, enabled = name.words.isNotEmpty()) { Text("Save") } },
            dismissButton = { TextButton(onClick = { saving = null }) { Text("Cancel") } },
        )
    }
    diary.problem?.let {
        AlertDialog(onDismissRequest = { diary.problem = null }, title = { Text("Food diary") }, text = { Text(it) },
            confirmButton = { TextButton(onClick = { diary.problem = null }) { Text("OK") } })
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
            val tint = if (eaten > (goal ?: Double.MAX_VALUE)) BEHIND else Accent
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
                Bar((goal.pct ?: 0.0) / 100, if (goal.reached) GOOD else if (goal.status == "behind") BEHIND else Accent)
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
private fun WeightCard(weight: Today.WeightSnapshot, isToday: Boolean, canOpenTrend: Boolean, onClick: () -> Unit) {
    val content: @Composable ColumnScope.() -> Unit = {
        Text("Weight", style = MaterialTheme.typography.titleMedium)
        Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            Stat(weight.trend?.let { Units.weight(it, weight.unit) } ?: "–", "Trend", Modifier.weight(1f))
            Stat(weight.raw?.let { Units.weight(it, weight.unit) } ?: "Not logged", if (isToday) "Today" else "That day", Modifier.weight(1f))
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
internal fun CardContent(title: String, content: @Composable ColumnScope.() -> Unit) {
    Card {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            if (title.isNotEmpty()) Text(title, style = MaterialTheme.typography.titleMedium)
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
