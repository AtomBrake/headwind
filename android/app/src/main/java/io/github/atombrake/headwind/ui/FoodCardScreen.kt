package io.github.atombrake.headwind.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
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
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.DrinkEntry
import io.github.atombrake.headwind.core.Food
import io.github.atombrake.headwind.core.FoodLogBody
import io.github.atombrake.headwind.core.FoodNumber
import io.github.atombrake.headwind.core.Nutrients
import io.github.atombrake.headwind.core.Serving
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/** The boxes of Edit nutrition, in the figures' order and to their places. */
private enum class NutrientBox(val label: String, val unit: String, val places: Int, val get: (Nutrients) -> Double?) {
    Calories("Calories", "kcal", 1, { it.calories }), Protein("Protein", "g", 1, { it.protein }), Carbs("Carbs", "g", 1, { it.carbs }),
    Fats("Fats", "g", 1, { it.fat }), Fibre("Fibre", "g", 1, { it.fibre }), Sugar("Total sugar", "g", 1, { it.sugar }),
    Saturates("Saturates", "g", 1, { it.satFat }), Salt("Salt", "g", 2, { it.salt });

    val tag get() = "nutrition-" + label.lowercase().replace(' ', '-')
}

private enum class Saving { No, Now, Done }

/**
 * A food's card: how much of it, for which meal, and what that comes to (ios/Headwind/Food/FoodCardView.swift). Adds it, changes an entry already in
 * the diary, or hands it on as an ingredient of a meal being built. Its own figures and photo can be put right here too, for every time it's logged
 * from then on.
 */
@Composable
internal fun FoodCardScreen(step: FoodStep.Card, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    val focus = LocalFocusManager.current
    val isEdit = step.entry != null
    val first = remember { Serving.of(step.food) }
    // What the boxes don't hold: the food's own figures once they are put right, and the weight that they are for
    var base by remember { mutableStateOf(first) }
    var meal by rememberSaveable { mutableStateOf(step.meal) }
    val grams = numberState(first.grams)
    val quantity = numberState(first.quantity, 2)
    val abv = numberState(first.abv)
    val serving = base.copy(grams = grams.number, quantity = quantity.number?.takeIf { it > 0 } ?: 1.0, abv = abv.number)
    val food = serving.food
    val total = serving.total

    var goTo by remember { mutableStateOf(Saving.No) }
    var goToError by remember { mutableStateOf<String?>(null) }
    var deleting by remember { mutableStateOf(false) }
    var correcting by rememberSaveable { mutableStateOf(false) }
    // The weight the typed figures are for mustn't change under them
    var holdsAmount by rememberSaveable { mutableStateOf(false) }
    var saved by remember { mutableStateOf(Saving.No) }
    var error by remember { mutableStateOf<String?>(null) }
    val boxes = NutrientBox.entries.associateWith { rememberTextFieldState() }

    LaunchedEffect(nav.photo) {
        val (of, url) = nav.photo ?: return@LaunchedEffect
        if (of.name == food.name) base = base.copy(food = base.food.copy(imageUrl = url))
    }

    /** The first weight given to an entry that had none is what its figures weigh. Taken when the box is left, not at each key: 2, 25 and 250 mustn't
     * each scale them. */
    fun settled(): Serving {
        val g = serving.grams
        if (!serving.needsBase || g == null || g <= 0) return serving
        base = base.copy(baseGrams = g)
        return serving.copy(baseGrams = g)
    }

    fun body(of: Serving, source: String) = FoodLogBody.of(of, step.day, meal, source)

    fun save() {
        val now = settled()
        if (step.entry != null) {
            diary.change(step.entry, body(now, "manual"))
            nav.close()
        } else nav.use(body(now, step.source), step.ingredient, diary)
    }

    fun beginCorrecting() {
        focus.clearFocus()
        val now = settled().total.nutrients
        boxes.forEach { (box, state) -> state.setTextAndPlaceCursorAtEnd(box.get(now)?.let { FoodNumber.text(FoodNumber.round(it, box.places), box.places) }.orEmpty()) }
        saved = Saving.No
        error = null
        holdsAmount = settled().total.grams != null
        correcting = true
    }

    fun saveNutrition() {
        fun typed(box: NutrientBox) = boxes.getValue(box).number
        val figures = Nutrients(
            typed(NutrientBox.Calories), typed(NutrientBox.Protein), typed(NutrientBox.Carbs), typed(NutrientBox.Fats), typed(NutrientBox.Fibre),
            typed(NutrientBox.Sugar), typed(NutrientBox.Saturates), typed(NutrientBox.Salt),
        )
        if (figures.calories == null) { error = "Enter the calories."; return }
        val now = settled()
        val correction = now.correction(figures)
        if (correction == null) { error = "First enter a serving size in grams. Headwind saves the values per 100g."; return }
        saved = Saving.Now
        error = null
        scope.launch {
            try {
                diary.save(correction)
            } catch (e: AppError) {
                saved = Saving.No
                error = "Headwind could not save it. Try again. ${e.message}"
                return@launch
            }
            val right = now.corrected(figures)
            base = right
            correcting = false
            saved = Saving.Done
            step.entry?.let { diary.change(it, body(right, "manual")) }                      // the entry itself is put right too
            delay(2500)
            if (saved == Saving.Done) saved = Saving.No
        }
    }

    FoodPage(
        food.name, if (isEdit) "Cancel" else "Back", onBack, if (isEdit) "Update" else if (step.ingredient) "Add to meal" else "Add", actionOn = saved != Saving.Now,
        // While the figures are being put right it saves those, as the web's does, so that they aren't left behind
        onAction = { if (correcting) saveNutrition() else save() },
    ) {
        FormColumn {
            FoodHeader(food)
            HorizontalDivider()
            Text(if (isEdit) "Edit your food" else if (step.ingredient) "Add ingredient" else "Add your food", style = MaterialTheme.typography.titleMedium)
            val open = !correcting || !holdsAmount
            NumberRow("Serving (g)", grams, "serving-grams", "grams", enabled = open, onLeave = { settled() })
            NumberRow("Quantity", quantity, "serving-quantity", "1", "servings", enabled = open)
            if (food.isDrink) NumberRow("Strength (% ABV)", abv, "serving-abv", "e.g. 40", total.nutrients.alcoholUnits?.let { "= ${FoodNumber.text(it)} units" }, enabled = open)
            if (!step.ingredient) MealPicker(meal) { meal = it }
            Note(if (serving.needsBase) "This entry has no weight. Enter the weight of this portion one time. After that, if you change the weight, the macros change with it."
                else "If you change the weight, the calories and macros change with it.")
            if (food.isDrink && food.abv == null && food.nutrients.alcoholUnits == null)
                Note("This is probably a drink. Enter the strength from the bottle, and Headwind counts the units. Headwind keeps the strength for the next time.")
            HorizontalDivider()
            if (correcting) NutrientBox.entries.forEach { NumberRow(it.label, boxes.getValue(it), it.tag, "not known", it.unit) } else NutrientGrid(total.nutrients)
            if (session.info?.hasWholeDiary == true) {
                NutritionButtons(correcting, saved, onEdit = ::beginCorrecting, onSave = ::saveNutrition, onCancel = { correcting = false; error = null },
                    onPhoto = { nav.open(FoodStep.Photo(food)) })
                error?.let { Problem(it, Modifier.testTag("nutrition-error")) }
            }
            // Go-Tos has it already when it was opened from there
            if (!step.ingredient && step.source != AddFoodTab.GoTos.source) {
                HorizontalDivider()
                TextButton(enabled = goTo == Saving.No, modifier = Modifier.testTag("add-to-go-tos"), onClick = {
                    val now = settled()
                    goTo = Saving.Now
                    goToError = null
                    scope.launch {
                        try {
                            diary.addToGoTos(now)
                            goTo = Saving.Done
                        } catch (e: AppError) {
                            goTo = Saving.No
                            goToError = e.message
                        }
                    }
                }) { Text(if (goTo == Saving.Done) "Added to Go-Tos ✓" else "Add to Go-Tos") }
                goToError?.let { Problem(it) }
            }
            if (isEdit) TextButton(onClick = { deleting = true }, modifier = Modifier.testTag("delete-entry")) { Text("Delete entry", color = MaterialTheme.colorScheme.error) }
        }
    }
    if (deleting) AlertDialog(
        onDismissRequest = { deleting = false },
        title = { Text("Delete this entry?") },
        confirmButton = {
            TextButton(onClick = {
                deleting = false
                step.entry?.let { diary.delete(it, food.name, step.day) }
                nav.close()
            }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
        },
        dismissButton = { TextButton(onClick = { deleting = false }) { Text("Cancel") } },
    )
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun NutritionButtons(correcting: Boolean, saved: Saving, onEdit: () -> Unit, onSave: () -> Unit, onCancel: () -> Unit, onPhoto: () -> Unit) {
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { if (correcting) onSave() else onEdit() }, enabled = saved != Saving.Now, modifier = Modifier.testTag("edit-nutrition")) {
            Text(if (correcting) "Save nutrition" else if (saved == Saving.Done) "✓ Saved to your database" else "Edit nutrition")
        }
        if (correcting) TextButton(onClick = onCancel, modifier = Modifier.testTag("cancel-nutrition")) { Text("Cancel") }
        else OutlinedButton(onClick = onPhoto, modifier = Modifier.testTag("update-photo")) { Text("Update photo") }
    }
}

@Composable
private fun FoodHeader(food: Food) {
    val badges = listOfNotNull(if (food.verified) "✓ Verified" else null, food.sharedFrom?.let { "From $it" }, food.nutriScoreLabel) + food.tags.map { it.label }
    Row(Modifier.semantics(mergeDescendants = true) {}, verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
        FoodThumb(food.imageUrl, 72.dp)
        Column {
            food.brand?.let { Note(it) }
            Text(food.name, style = MaterialTheme.typography.titleMedium)
            if (badges.isNotEmpty()) Note(badges.joinToString(" · "))
        }
    }
}

/** The figures, with the Nutrition page's names for them. */
@Composable
private fun NutrientGrid(n: Nutrients) {
    fun g(v: Double?, places: Int = 0) = v?.let { FoodNumber.text(it, places) + "g" } ?: "–"
    StatGrid(listOf(
        Figure(Units.whole(n.calories), "Calories"), Figure(g(n.protein), "Protein"), Figure(g(n.carbs), "Carbs"), Figure(g(n.fat), "Fats"),
        Figure(g(n.fibre, 1), "Fibre"), Figure(g(n.sugar, 1), "Total sugar"), Figure(g(n.satFat, 1), "Saturates"), Figure(g(n.salt, 2), "Salt"),
    ), columns = 4)
}

/** A food typed in, for one no list or barcode has. */
@Composable
internal fun ManualFoodScreen(step: FoodStep.Manual, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val name = rememberTextFieldState(step.name)
    var meal by rememberSaveable { mutableStateOf(step.meal) }
    val kcal = numberState(null)
    val grams = numberState(null)
    val protein = numberState(null)
    val carbs = numberState(null)
    val fat = numberState(null)
    FoodPage(
        "Manual entry", "Back", onBack, if (step.ingredient) "Add to meal" else "Log it", actionOn = name.words.isNotEmpty() && kcal.number != null,
        onAction = {
            val n = Nutrients(calories = kcal.number, protein = protein.number, carbs = carbs.number, fat = fat.number)
            nav.use(FoodLogBody.of(step.day, name.words, n, grams.number?.takeIf { it > 0 }, meal = meal, source = "manual"), step.ingredient, diary)
        },
    ) {
        FormColumn {
            WordRow("Name", name, "manual-name", "e.g. Banana, Chicken breast")
            NumberRow("Calories (kcal)", kcal, "manual-kcal", "e.g. 90")
            NumberRow("Serving (g)", grams, "manual-grams", "optional")
            NumberRow("Protein (g)", protein, "manual-protein", "optional")
            NumberRow("Carbs (g)", carbs, "manual-carbs", "optional")
            NumberRow("Fat (g)", fat, "manual-fat", "optional")
            if (!step.ingredient) MealPicker(meal) { meal = it }
            Note("Enter a name and the calories.")
        }
    }
}

/** Drink: a preset or a size and a strength, for its alcohol units (the Nutrition page's Log a drink). DrinkEntry has the sums. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun DrinkScreen(step: FoodStep.Drink, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val shown = diary.shown
    val name = rememberTextFieldState()
    val count = rememberTextFieldState("1")
    val ml = rememberTextFieldState()
    val abv = rememberTextFieldState()
    val kcal = rememberTextFieldState()
    var meal by rememberSaveable { mutableStateOf(step.meal) }
    val sizes = DrinkEntry(name.words, count.number, ml.number, abv.number, kcalPerUnit = shown?.kcalPerUnit ?: DrinkEntry().kcalPerUnit)
    val drink = sizes.copy(kcal = kcal.number)

    // A new size, strength or count fills the calories in again
    var filledFor by rememberSaveable { mutableStateOf("") }
    val asked = "${sizes.count} ${sizes.ml} ${sizes.abv}"
    LaunchedEffect(asked) {
        if (filledFor != asked) kcal.fill(sizes.kcalFromAlcohol)
        filledFor = asked
    }
    FoodPage("Log a drink", "Back", onBack, "Log drink", actionOn = drink.canLog, onAction = { drink.body(step.day, meal)?.let { nav.use(it, false, diary) } }) {
        FormColumn {
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                shown?.drinks.orEmpty().forEach { preset ->
                    OutlinedButton(modifier = Modifier.testTag("drink-preset"), onClick = {
                        val picked = sizes.pick(preset)
                        name.setTextAndPlaceCursorAtEnd(picked.name)
                        count.fill(1.0)
                        ml.fill(preset.ml)
                        abv.fill(preset.abv)
                        kcal.fill(picked.kcal)
                    }) {
                        Column(horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(preset.name, maxLines = 1)
                            Note("${Units.whole(preset.ml)} ml · ${FoodNumber.text(preset.abv)}% · ${FoodNumber.text(preset.ml * preset.abv / 1000, 2)} u")
                        }
                    }
                }
            }
            WordRow("Drink", name, "drink-name", "e.g. Pint of lager")
            NumberRow("How many", count, "drink-count", "1")
            NumberRow("Each (ml)", ml, "drink-ml")
            NumberRow("Strength (% ABV)", abv, "drink-abv")
            NumberRow("Calories (kcal, each)", kcal, "drink-kcal")
            drink.summary?.let { Text(it, Modifier.testTag("drink-summary"), style = MaterialTheme.typography.titleMedium) }
            MealPicker(meal) { meal = it }
            Note("Headwind calculates this from the alcohol only (approximately 55 kcal a unit). Beer, cider and mixers also have sugars. If you know the figure on the label, enter it.")
            Note("One UK unit is 10 ml of pure alcohol, thus units = ml × strength ÷ 1000. The quantity in a glass is not always the same, thus the total is an estimate.")
        }
    }
}

private fun TextFieldState.fill(v: Double?) = setTextAndPlaceCursorAtEnd(v?.let { FoodNumber.text(it) }.orEmpty())
