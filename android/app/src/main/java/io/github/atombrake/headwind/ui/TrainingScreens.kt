package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Cancel
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.FiberManualRecord
import androidx.compose.material.icons.filled.SkipPrevious
import androidx.compose.material.icons.filled.Star
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.BiasAlignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.PlannedWorkout
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.TargetCheck
import io.github.atombrake.headwind.core.TrainingPage
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.WorkoutRun
import kotlin.math.ceil

internal enum class TrainingSection(val key: String, val label: String) { Training("training", "Training"), Overview("overview", "Overview") }

/** The tab with Training and the Overview (ios/Headwind/Training/TrainingView.swift). Without Training on the server, it is only the Overview. */
@Composable
internal fun TrainingTab() {
    if (LocalSession.current.info?.hasTraining == true && MainActivity.section == TrainingSection.Training) TrainingScreens() else OverviewScreen()
}

/** The switch between Training and Overview at the top, if the server has Training; else the title. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun TrainingBar(title: String) {
    val both = LocalSession.current.info?.hasTraining == true
    TopAppBar(title = {
        if (!both) Text(title)
        else Box(Modifier.widthIn(max = 320.dp).padding(end = 16.dp).testTag("training-switch")) {
            Segmented(TrainingSection.entries.map { it.key to it.label }, MainActivity.section.key) { key -> MainActivity.section = TrainingSection.entries.first { it.key == key } }
        }
    })
}

@Composable
private fun TrainingScreens() {
    var open by rememberSaveable { mutableStateOf<Int?>(null) }
    val holder = rememberSaveableStateHolder()              // Back finds the weeks at the same place
    val training = headwindApp().training
    val id = open
    if (id != null) WorkoutScreen(id, onBack = { open = null })
    else holder.SaveableStateProvider("weeks") { TrainingScreen(onOpen = { open = it }) }
    training.problem?.let {
        AlertDialog(
            onDismissRequest = { training.problem = null }, title = { Text("Headwind could not change it") }, text = { Text(it.message) },
            confirmButton = { TextButton(onClick = { training.problem = null }) { Text("OK") } },
        )
    }
}

/** This week and the next: the form, the suggestions and the planned workouts. */
@Composable
private fun TrainingScreen(onOpen: (Int) -> Unit) {
    val training = headwindApp().training
    LaunchedEffect(Unit) { training.load() }
    Column(Modifier.fillMaxSize()) {
        TrainingBar("Training")
        val page = training.page
        if (page == null) NotLoaded(training.error, training::load)
        else CardPage(training::load, Modifier.testTag("training-screen")) {
            if (training.error != null) Small("No connection. This is the last copy.")
            page.suggestions.forEach { SuggestionCard(it) }
            page.start?.let { CardContent("Plan") { TrainingStart(it) } }
            FormCard(page)
            page.weeks.filter { it.workouts.isNotEmpty() }.forEach { WeekCard(it, page.today, onOpen) }
            if (page.workouts.isEmpty() && page.start == null) EmptyPanel("No planned workouts", "Make a workout or a plan on the Training page of the web. It then shows here.")
        }
    }
}

@Composable
private fun SuggestionCard(suggestion: TrainingPage.Suggestion) {
    val app = headwindApp()
    CardContent("Suggestion") {
        Text(suggestion.title, style = MaterialTheme.typography.titleSmall)
        Text(suggestion.reason, style = MaterialTheme.typography.bodyMedium)
        Text(suggestion.text + (suggestion.to?.let { " ${ActivityDates.weekday(it)}." } ?: ""), style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant)
        Button(onClick = { app.run { app.training.accept(suggestion) } }, Modifier.testTag("suggestion-accept"), enabled = !app.training.changing) { Text("Accept") }
    }
}

/** "+3", "0" or "-3". */
internal fun signed(value: Double): String = Units.whole(value).let { if (value >= 0.5) "+$it" else it }

@Composable
private fun FormCard(page: TrainingPage) {
    val form = page.form
    if (form == null) {
        if (page.pending) CardContent("Form") { Small("Headwind calculates the load of your past activities. This occurs one time only.") }
        return
    }
    Box(Modifier.testTag("training-form")) {
        CardContent("Form") {
            Text(form.words, style = MaterialTheme.typography.titleSmall)
            StatGrid(listOf(Figure(Units.whole(form.fitness), "Fitness"), Figure(Units.whole(form.fatigue), "Fatigue"), Figure(signed(form.form), "Form")), 3)
            page.plan?.let { plan ->
                HorizontalDivider()
                Text(plan.name, style = MaterialTheme.typography.titleSmall)
                Small("${plan.done} of ${plan.due} workouts done" + if (plan.daysLeft >= 0) " · ${plan.daysLeft} days left" else "")
                plan.goals.forEach { GoalLines(it) }
            }
        }
    }
}

/** A goal of the plan, with its predicted time or its thresholds. */
@Composable
private fun GoalLines(goal: TrainingPage.Goal) = Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
    Text(goal.title, style = MaterialTheme.typography.bodyMedium)
    goal.lines.forEach { line ->
        Text(buildAnnotatedString {
            withStyle(SpanStyle(fontWeight = FontWeight.SemiBold)) { append("${line.label}: ") }
            append(line.text)
        }, style = MaterialTheme.typography.bodySmall)
        line.pct?.let { pct ->
            LinearProgressIndicator(progress = { (pct / 100).toFloat().coerceIn(0f, 1f) }, color = LocalStatus.current.good,
                modifier = Modifier.fillMaxWidth().semantics { contentDescription = "${Units.whole(pct)}% of the way to the target" })
        }
        line.hint?.let { Small(it) }
    }
}

@Composable
private fun WeekCard(week: TrainingPage.Week, today: String, onOpen: (Int) -> Unit) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Card {
        Column(Modifier.fillMaxWidth().padding(vertical = 12.dp)) {
            Row(Modifier.padding(horizontal = 16.dp, vertical = 4.dp)) {
                Text(week.title, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall, color = quiet)
                Text("Load ${week.doneLoad?.let { "${Units.whole(it)} of " }.orEmpty()}${Units.whole(week.plannedLoad)}", style = MaterialTheme.typography.bodySmall, color = quiet)
            }
            week.other?.let { Text(it, Modifier.padding(horizontal = 16.dp, vertical = 4.dp), style = MaterialTheme.typography.bodySmall, color = quiet) }
            week.workouts.forEachIndexed { i, workout ->
                if (i > 0) HorizontalDivider(Modifier.padding(horizontal = 16.dp))
                WorkoutRow(workout, workout.day == today) { onOpen(workout.id) }
            }
        }
    }
}

@Composable
private fun PlannedWorkout.statusColour(): Color = when (status) {
    "done" -> LocalStatus.current.good
    "partly", "missed" -> LocalStatus.current.caution
    else -> MaterialTheme.colorScheme.onSurfaceVariant
}

@Composable
private fun WorkoutRow(workout: PlannedWorkout, isToday: Boolean, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).testTag("workout-${workout.id}").padding(horizontal = 16.dp, vertical = 10.dp),
        horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
    ) {
        Icon(sportIcon(workout.sport), contentDescription = workout.sportLabel, tint = MaterialTheme.colorScheme.primary)
        Column(Modifier.weight(1f)) {
            Text(workout.title, style = MaterialTheme.typography.titleSmall, textDecoration = if (workout.skipped) TextDecoration.LineThrough else null)
            Small("${if (isToday) "Today" else ActivityDates.weekday(workout.day)} · ${Units.duration(workout.secs)} · load ${Units.whole(workout.load)}")
        }
        if (workout.status != "planned" && workout.status != "today") Text(workout.statusText, style = MaterialTheme.typography.labelMedium, color = workout.statusColour())
        else if (workout.important) Icon(Icons.Filled.Star, contentDescription = "Important", Modifier.size(16.dp), tint = LocalStatus.current.caution)
        Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** One workout: what it is for, its steps, and Start. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun WorkoutScreen(id: Int, onBack: () -> Unit) {
    val training = headwindApp().training
    val workout = training.page?.workout(id)
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(workout?.title ?: "Training") }, navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
        if (workout == null) CenterMessage { Text("This workout is not in your plan now", style = MaterialTheme.typography.titleMedium) }
        else CardPage(training::load, Modifier.testTag("workout-screen")) {
            AboutCard(workout)
            StepsCard(workout.outline)
            WorkoutButtons(workout)
        }
    }
}

@Composable
private fun AboutCard(workout: PlannedWorkout) {
    val units = LocalSession.current.units
    CardContent("") {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(sportIcon(workout.sport), contentDescription = null, Modifier.size(20.dp), tint = MaterialTheme.colorScheme.primary)
            Text("${workout.sportLabel} · ${ActivityDates.weekday(workout.day)}", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        StatGrid(listOfNotNull(
            Figure(Units.duration(workout.secs), "Time"), workout.metres?.let { Figure(units.distance(it), "Distance") },
            Figure(Units.whole(workout.load), "Load"), Figure(workout.statusText, "Status"),
        ), if (workout.metres == null) 3 else 2)
        workout.why?.takeIf { it.isNotBlank() }?.let { Text(it, style = MaterialTheme.typography.bodyMedium) }
        workout.changed?.let { Small("Changed: $it") }
        workout.activity?.let { Small("You did this: ${it.name ?: "activity"}, ${Units.duration(it.secs)}.") }
    }
}

@Composable
private fun StepsCard(outline: List<PlannedWorkout.Line>) = CardContent("Steps") {
    outline.forEach { line ->
        Row(Modifier.fillMaxWidth().padding(start = if (line.inside) 16.dp else 0.dp).semantics(mergeDescendants = true) {}, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Text(line.label, style = MaterialTheme.typography.bodyMedium, fontWeight = if (line.kind == "work" || line.kind == "repeat") FontWeight.SemiBold else null)
            Text(line.text, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant, textAlign = TextAlign.End)
        }
    }
}

@Composable
private fun WorkoutButtons(workout: PlannedWorkout) {
    val app = headwindApp()
    val training = app.training
    if (workout.isOpen) {
        val sport = workout.recordAs
        if (sport == null) Small("The app cannot record this sport. Headwind finds the activity when it arrives.")
        else {
            Button(
                onClick = {
                    app.recorder.choose(sport)
                    app.workouts.choose(workout)
                    MainActivity.openTab = Tab.Record
                },
                Modifier.fillMaxWidth().heightIn(min = 56.dp).testTag("workout-start"), enabled = !app.recorder.isRecording,
            ) {
                Icon(Icons.Filled.FiberManualRecord, contentDescription = null, Modifier.padding(end = 8.dp))
                Text("Start", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            }
            if (app.recorder.isRecording) Small("Finish the recording in progress first.")
        }
    }
    if (workout.canUndo) OutlinedButton(onClick = { app.run { training.undo(workout) } }, Modifier.testTag("workout-undo"), enabled = !training.changing) { Text("Undo the change") }
    if (workout.activity == null) OutlinedButton(onClick = { app.run { training.skip(workout, !workout.skipped) } }, Modifier.testTag("workout-skip"), enabled = !training.changing) {
        Text(if (workout.skipped) "Do not skip" else "Skip this workout")
    }
}

// On the Record screen (ios/Headwind/Training/WorkoutCard.swift)

/** Before Start: the workout that the recording will do, with a button to leave it out. */
@Composable
internal fun ChosenWorkoutRow(sport: Sport) {
    val workouts = headwindApp().workouts
    val workout = workouts.chosen ?: return
    Surface(Modifier.fillMaxWidth().testTag("workout-chosen"), shape = RoundedCornerShape(12.dp), tonalElevation = 3.dp, shadowElevation = 1.dp) { Column {
        Row(Modifier.padding(start = 12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Filled.CalendarMonth, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
            Column(Modifier.weight(1f).padding(vertical = 10.dp)) {
                Text(workout.title, style = MaterialTheme.typography.titleSmall)
                Small(if (workouts.workoutFor(sport) == null) "Not for this sport" else workout.steps.firstOrNull()?.let { "First: ${it.label}, ${it.text}" }.orEmpty())
            }
            IconButton(onClick = { workouts.choose(null) }, Modifier.testTag("workout-clear")) {
                Icon(Icons.Filled.Cancel, contentDescription = "Record without the workout", tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
        if (workout.steps.any { it.reps != null && it.aboutSecs != null }) Row(
            Modifier.fillMaxWidth().toggleable(workouts.handsFree, role = Role.Switch, onValueChange = workouts::goOnByItself).testTag("workout-hands-free").padding(horizontal = 12.dp, vertical = 8.dp),
            horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
        ) {
            Column(Modifier.weight(1f)) {
                Text("Timer for repetitions", style = MaterialTheme.typography.bodyMedium)
                Small("The next step starts after the usual time of a set. If this is off, select Done after each set.")
            }
            Switch(checked = workouts.handsFree, onCheckedChange = null)
        }
    } }
}

/** Whether the recording is a timed one that follows a workout: the steps then fill the screen, and it stays on. */
@Composable
internal fun followsWorkout(recorder: RideRecorder): Boolean =
    recorder.isRecording && !recorder.sport.usesGps && headwindApp().workouts.run?.isFinished == false

/** During a recording: the step, what is left of it and of the workout, its target and the next step. [large]: to read from the floor. */
@Composable
internal fun WorkoutCard(units: Units, large: Boolean = false) {
    val workouts = headwindApp().workouts
    val run = workouts.run ?: return
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(16.dp), tonalElevation = 3.dp, shadowElevation = 2.dp) {
        Column(Modifier.padding(if (large) 16.dp else 12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            val step = run.step
            if (step == null) {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
                    Icon(Icons.Filled.CheckCircle, contentDescription = null, tint = LocalStatus.current.good)
                    Text("The workout is done", Modifier.testTag("workout-done"), style = MaterialTheme.typography.titleMedium, color = LocalStatus.current.good)
                }
                Small("The recording continues until you finish it.")
                return@Column
            }
            WholeWorkout(run)
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(step.label, Modifier.weight(1f).testTag("workout-step"), style = if (large) MaterialTheme.typography.headlineSmall else MaterialTheme.typography.titleMedium)
                step.round?.let { Text(it, Modifier.testTag("workout-round"), style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
            StepLeft(run, step, units, large)
            step.target?.let { target -> workouts.reading?.value(target.metric)?.let { TargetGauge(target, it, workouts.side) } }
            NextStep(run, large)
            StepButtons(run, step, large)
            if (large) run.exercise?.let {
                HorizontalDivider()
                ExerciseHelp(it)
            }
        }
    }
}

/** The time of all the workout, what is left of it, and how many steps are done. */
@Composable
private fun WholeWorkout(run: WorkoutRun) {
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    val style = MaterialTheme.typography.bodyMedium.copy(fontFeatureSettings = "tnum")
    Row(Modifier.fillMaxWidth()) {
        Text(Units.clock(run.elapsed), Modifier.weight(1f).testTag("workout-elapsed"), style = style, color = quiet)
        Text("Step ${run.index + 1} of ${run.workout.steps.size}", style = style, color = quiet)
        Text(run.totalLeft?.let { "${if (run.isEstimate) "about " else ""}${Units.clock(ceil(it))} left" }.orEmpty(), Modifier.weight(1f).testTag("workout-total-left"),
            style = style, color = quiet, textAlign = TextAlign.End)
    }
    run.progress?.let { LinearProgressIndicator(progress = { it.toFloat() }, Modifier.fillMaxWidth().semantics { contentDescription = "Progress of the workout" }) }
}

@Composable
private fun StepLeft(run: WorkoutRun, step: PlannedWorkout.Step, units: Units, large: Boolean) {
    val timed = run.left is WorkoutRun.Left.Time
    val size = if (!large) MaterialTheme.typography.headlineLarge else if (timed) MaterialTheme.typography.displayLarge.copy(fontSize = 88.sp, lineHeight = 92.sp) else MaterialTheme.typography.displaySmall
    @Composable fun left(modifier: Modifier) = Text(run.leftText(units), modifier.testTag("workout-left"), fontWeight = FontWeight.SemiBold,
        style = size.copy(fontFeatureSettings = "tnum"), textAlign = if (large) TextAlign.Center else null)
    @Composable fun target() = step.target?.let { Text(it.text, Modifier.testTag("workout-target"), style = MaterialTheme.typography.titleSmall, color = headwindApp().workouts.side.colour()) }
    if (large) Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
        left(Modifier.fillMaxWidth())
        if (timed && step.reps != null) Text(step.amount.orEmpty(), style = MaterialTheme.typography.titleLarge)
        target()
    } else Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        left(Modifier.weight(1f))
        target()
    }
    run.usualLeft?.let { Small(if (it > 0) "Usual time: ${Units.clock(ceil(it))} left" else "Select Done when you finish the set.", tag = "workout-usual") }
}

@Composable
private fun NextStep(run: WorkoutRun, large: Boolean) {
    val next = run.next ?: return
    fun words(s: PlannedWorkout.Step) = listOfNotNull(s.label, s.amount ?: s.text, s.round?.takeIf { it.startsWith("Set") }?.lowercase()).joinToString(", ")
    val style = if (large) MaterialTheme.typography.titleMedium else MaterialTheme.typography.bodySmall
    val quiet = MaterialTheme.colorScheme.onSurfaceVariant
    Text("Next: ${words(next)}", Modifier.testTag("workout-next"), style = style, color = quiet)
    run.afterRest?.let { Text("Then: ${words(it)}", Modifier.testTag("workout-then"), style = style, color = quiet) }
}

@Composable
private fun StepButtons(run: WorkoutRun, step: PlannedWorkout.Step, large: Boolean) = Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
    val workouts = headwindApp().workouts
    val byHand = run.left == WorkoutRun.Left.ByHand
    val tall = if (large) Modifier.heightIn(min = 56.dp) else Modifier
    OutlinedButton(onClick = workouts::back, tall.testTag("workout-back-step")) { Icon(Icons.Filled.SkipPrevious, contentDescription = "Start this step again, or go back") }
    if (run.left is WorkoutRun.Left.Time) OutlinedButton(onClick = workouts::extend, tall.testTag("workout-extend")) { Text("+1 min") }
    val words = if (run.next == null) "End the workout" else if (byHand && step.reps != null) "Done" else "Next step"
    if (byHand) Button(onClick = workouts::skip, tall.weight(1f).testTag("workout-skip-step")) { Text(words) }
    else OutlinedButton(onClick = workouts::skip, tall.weight(1f).testTag("workout-skip-step")) { Text(words) }
}

@Composable
private fun TargetCheck.Side?.colour(): Color = when (this) {
    TargetCheck.Side.Inside -> LocalStatus.current.good
    TargetCheck.Side.Low, TargetCheck.Side.High -> LocalStatus.current.caution
    null -> Color.Unspecified
}

/** Where the athlete is against the target of a step: the middle third is the target. */
@Composable
private fun TargetGauge(target: PlannedWorkout.Target, value: Double, side: TargetCheck.Side?) {
    val position = TargetCheck.position(value, target) ?: return
    val words = when (side) { TargetCheck.Side.Low -> "Below the target"; TargetCheck.Side.High -> "Above the target"; else -> "In the target" }
    Box(Modifier.fillMaxWidth().height(16.dp).testTag("target-gauge").semantics { contentDescription = words }, contentAlignment = Alignment.Center) {
        Box(Modifier.fillMaxWidth().height(10.dp).background(MaterialTheme.colorScheme.onSurfaceVariant.copy(alpha = 0.3f), CircleShape))
        Row(Modifier.fillMaxWidth().height(10.dp)) {
            Box(Modifier.weight(1f))
            Box(Modifier.weight(1f).fillMaxHeight().background(GOOD.copy(alpha = 0.6f)))
            Box(Modifier.weight(1f))
        }
        Box(Modifier.align(BiasAlignment((position * 2 - 1).toFloat(), 0f)).size(16.dp).background(MaterialTheme.colorScheme.surface, CircleShape).padding(2.dp)
            .background(if (side == TargetCheck.Side.Inside) GOOD else BEHIND, CircleShape))
    }
}
