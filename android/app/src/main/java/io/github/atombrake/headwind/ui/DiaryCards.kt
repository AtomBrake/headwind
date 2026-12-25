package io.github.atombrake.headwind.ui

import androidx.compose.foundation.combinedClickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowLeft
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.DiaryDay
import io.github.atombrake.headwind.core.DiaryRow
import io.github.atombrake.headwind.core.FoodDiary
import io.github.atombrake.headwind.core.FoodLogBody
import io.github.atombrake.headwind.core.Today
import io.github.atombrake.headwind.core.Units
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

internal data class DiarySection(val meal: Today.Meal, val rows: List<DiaryRow>)

/** The server's meals in its order (every one when they can be added to), then any other an entry has, Uncategorised last. */
internal fun diarySections(meals: List<Today.Meal>, rows: List<DiaryRow>, canLog: Boolean): List<DiarySection> {
    val grouped = rows.groupBy { it.entry.mealType ?: FoodLogBody.UNCATEGORISED }
    val known = meals.map { DiarySection(it, grouped[it.key].orEmpty()) }.filter { canLog || it.rows.isNotEmpty() }
    val others = (grouped.keys - meals.map { it.key }.toSet()).sortedWith(compareBy({ it == FoodLogBody.UNCATEGORISED }, { it }))
    return known + others.map { key ->
        DiarySection(Today.Meal(key, key.split('_').joinToString(" ") { word -> word.replaceFirstChar { it.uppercase() } }), grouped.getValue(key))
    }
}

/**
 * The day's food by meal (ios/Headwind/Food/DiaryCard.swift). With [canLog] every meal has an Add button, and an entry opens to change it or is
 * deleted from its menu. A meal with something in it can be kept as a saved meal, or have the day before's added to it: [onSave] and [onCopy], null
 * from a server that can't.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun DiaryCard(
    meals: List<Today.Meal>, rows: List<DiaryRow>, canLog: Boolean, onAdd: (Today.Meal) -> Unit, onEdit: (DiaryRow) -> Unit, onDelete: (DiaryRow) -> Unit,
    onSave: ((DiarySection) -> Unit)?, onCopy: ((Today.Meal) -> Unit)?,
) = CardContent("Food diary") {
    val sections = diarySections(meals, rows, canLog)
    if (sections.isEmpty()) Note("Nothing logged yet.")
    sections.forEachIndexed { i, section ->
        if (i > 0) HorizontalDivider()
        val meal = section.meal
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(meal.label, Modifier.weight(1f), style = MaterialTheme.typography.titleSmall,
                color = if (section.rows.isEmpty()) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface)
            if (section.rows.isNotEmpty()) Note("${Units.whole(section.rows.sumOf { it.entry.calories ?: 0.0 })} kcal")
            if (canLog && meal in meals) OutlinedButton(onClick = { onAdd(meal) }, modifier = Modifier.testTag("add-to-${meal.key}").semantics { contentDescription = "Add to ${meal.label}" }) { Text("+ Add") }
        }
        section.rows.forEach { row -> DiaryEntry(row, canLog && row.ref != null, { onEdit(row) }, { onDelete(row) }) }
        if (canLog && section.rows.isNotEmpty() && (onSave != null || onCopy != null)) FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (onSave != null) TextButton(onClick = { onSave(section) }, modifier = Modifier.testTag("save-as-meal-${meal.key}").semantics { contentDescription = "Save ${meal.label} as a meal" }) { Text("Save as meal") }
            if (onCopy != null && meal in meals) TextButton(onClick = { onCopy(meal) }, modifier = Modifier.testTag("copy-yd-${meal.key}").semantics { contentDescription = "Copy ${meal.label} from the day before" }) { Text("Copy yd") }
        }
    }
}

@Composable
private fun DiaryEntry(row: DiaryRow, canChange: Boolean, onEdit: () -> Unit, onDelete: () -> Unit) {
    var menu by remember { mutableStateOf(false) }
    val tap = if (canChange) Modifier.combinedClickable(onLongClickLabel = "Edit or delete", onLongClick = { menu = true }, onClickLabel = "Edit", onClick = onEdit) else Modifier
    Box {
        Row(tap.fillMaxWidth().padding(vertical = 4.dp).semantics(mergeDescendants = true) {}.testTag("diary-entry"), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Column(Modifier.weight(1f)) {
                Text(row.entry.foodName, style = MaterialTheme.typography.bodyMedium)
                row.entry.brand?.takeIf { it.isNotEmpty() }?.let { Note(it) }
                row.entry.meta.takeIf { it.isNotEmpty() }?.let { Note(it) }
            }
            if (row.waiting) Icon(Icons.Filled.Schedule, contentDescription = "Not sent yet", Modifier.size(16.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(Units.whole(row.entry.calories), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
            DropdownMenuItem(text = { Text("Edit") }, onClick = { menu = false; onEdit() })
            DropdownMenuItem(text = { Text("Delete", color = MaterialTheme.colorScheme.error) }, onClick = { menu = false; onDelete() })
        }
    }
}

/** The day on screen, with the days either side of it, and Copy yd for the whole day or one meal (the Nutrition page's top line). */
@Composable
internal fun DiaryDayBar(meals: List<Today.Meal>, canLog: Boolean, onCopy: (Today.Meal?) -> Unit) {
    val diary = LocalDiary.current
    var menu by remember { mutableStateOf(false) }
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
        IconButton(onClick = { diary.step(-1) }, Modifier.testTag("previous-day")) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowLeft, contentDescription = "Previous day") }
        TextButton(onClick = { diary.go(null) }, enabled = !diary.isToday, modifier = Modifier.testTag("diary-day")) { Text(diary.label(diary.day)) }
        IconButton(onClick = { diary.step(1) }, Modifier.testTag("next-day"), enabled = diary.hasNextDay) { Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = "Next day") }
        if (canLog) Box(Modifier.weight(1f), contentAlignment = Alignment.CenterEnd) {
            TextButton(onClick = { menu = true }, Modifier.testTag("copy-yd").semantics { contentDescription = "Copy from the day before" }) { Text("Copy yd") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                Note("Copy from ${diary.label(DiaryDay.move(diary.day, -1))}", Modifier.padding(horizontal = 12.dp, vertical = 4.dp))
                DropdownMenuItem(text = { Text("Copy whole day") }, onClick = { menu = false; onCopy(null) })
                meals.forEach { DropdownMenuItem(text = { Text("Copy ${it.label}") }, onClick = { menu = false; onCopy(it) }) }
            }
        }
    }
}

private val WATER_AMOUNTS = listOf(150.0, 250.0, 500.0)

/** The day's water, and with [canLog] the Nutrition page's amounts to add, and Undo for the last. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun WaterCard(today: Today, canLog: Boolean) = CardContent("Water") {
    val diary = LocalDiary.current
    GoalBar("", today.waterMl, today.waterGoalMl ?: today.goals?.water, " ml", WATER)
    if (canLog) FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        WATER_AMOUNTS.forEach { ml ->
            OutlinedButton(onClick = { diary.addWater(ml) }, modifier = Modifier.testTag("water-${ml.toInt()}").semantics { contentDescription = "Add ${Units.whole(ml)} millilitres" }) { Text("+${Units.whole(ml)}ml") }
        }
        TextButton(onClick = { diary.undoWater() }, enabled = diary.lastWater != null, modifier = Modifier.testTag("water-undo").semantics { contentDescription = "Undo the last water" }) { Text("Undo") }
    }
}

/** What a Today screen that isn't up to date says at its top: when it's from, and what's waiting to be sent. null when there's nothing to say. */
internal fun diaryNotice(diary: FoodDiary, now: Instant = Instant.now(), zone: ZoneId = ZoneId.systemDefault()): String? {
    val n = diary.waitingCount
    val waiting = if (n == 0) null else "$n food diary change${if (n == 1) "" else "s"} not sent yet."
    val error = diary.error
    val at = diary.shownAt
    return when {
        !diary.isLoaded && (error != null || diary.offline) -> listOfNotNull(
            if (error == null || error.isNetwork) "Could not connect to Headwind, and this day is not on the phone." else "Headwind could not load this day: ${error.message}",
            "The app keeps what you add here.", waiting,
        ).joinToString(" ")
        diary.offline && at != null -> {
            val then = at.atZone(zone)
            val isToday = then.toLocalDate() == now.atZone(zone).toLocalDate()
            val time = then.format(DateTimeFormatter.ofPattern(if (isToday) "HH:mm" else "d MMM, HH:mm", Locale.UK))
            listOfNotNull("Could not connect to Headwind. The last update was at $time.", waiting).joinToString(" ")
        }
        error != null -> waiting
        else -> null
    }
}

@Composable
internal fun DiaryNotice() {
    val diary = LocalDiary.current
    val text = diaryNotice(diary)
    if (text != null) Note(text, Modifier.testTag("diary-notice"))
    else if (!diary.isLoaded) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
        Note("Loading ${diary.label(diary.day)}…")
    }
}
