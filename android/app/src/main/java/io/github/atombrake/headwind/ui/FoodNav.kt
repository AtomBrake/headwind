package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.lifecycle.ViewModel
import androidx.lifecycle.viewModelScope
import io.github.atombrake.headwind.core.EntryRef
import io.github.atombrake.headwind.core.Food
import io.github.atombrake.headwind.core.FoodDiary
import io.github.atombrake.headwind.core.FoodLogBody
import io.github.atombrake.headwind.core.Today

/** One of the food screens, open over Today. Each keeps the day it was opened for: what's added goes on it even when midnight passes meanwhile. */
internal sealed interface FoodStep {
    val key: String

    /** Add a food to a meal. As [ingredient] it finds one for a meal being built instead, and logs nothing. */
    data class Add(val meal: Today.Meal, val day: String, val ingredient: Boolean = false) : FoodStep { override val key get() = "add-$ingredient" }

    /** A food's card, to choose how much. [source] is what the diary keeps as where it came from; with [entry] it changes that one. */
    data class Card(val food: Food, val meal: String, val day: String, val source: String = "manual", val entry: EntryRef? = null, val ingredient: Boolean = false) : FoodStep {
        override val key get() = "card-${food.hashCode()}-$entry"
    }
    data class Manual(val name: String, val meal: String, val day: String, val ingredient: Boolean) : FoodStep { override val key get() = "manual-$name" }

    /** Beer, wine or a spirit, for its alcohol units. */
    data class Drink(val meal: String, val day: String) : FoodStep { override val key get() = "drink" }

    /** Create food, or with [food] Edit food: one of the athlete's own. */
    data class MyFoodForm(val food: Food?) : FoodStep { override val key get() = "my-food-${food?.id}" }
    data class BuildMeal(val meal: Today.Meal, val day: String) : FoodStep { override val key get() = "build" }
    /** A meal from photos or a description, estimated by the AI. */
    data class MealPhoto(val meal: String, val day: String) : FoodStep { override val key get() = "meal-photo" }
    data class Photo(val food: Food) : FoodStep { override val key get() = "photo" }
}

/** The food screens that are open, the last on top. A ViewModel, so that they stay when the phone turns. */
internal class FoodNav : ViewModel() {
    var steps by mutableStateOf(emptyList<FoodStep>())
        private set

    /** Of the meal being built. */
    var ingredients by mutableStateOf(emptyList<FoodLogBody>())

    /** Goes up when a saved food or meal is made, changed or deleted, for the lists to load again. */
    var changes by mutableIntStateOf(0)

    /** The photo just chosen for a food, for its card. */
    var photo by mutableStateOf<Pair<Food, String>?>(null)

    /** The estimate being made or checked, while its screen is open. */
    var asking: MealAsk? = null
        private set

    fun open(step: FoodStep) {
        if (step is FoodStep.MealPhoto) asking = MealAsk(step.meal, viewModelScope)
        if (step is FoodStep.BuildMeal) ingredients = emptyList()
        photo = null
        steps = steps + step
    }

    fun back() {
        if (steps.lastOrNull() is FoodStep.MealPhoto) stopAsking()
        steps = steps.dropLast(1)
    }

    fun close() {
        stopAsking()
        steps = emptyList()
    }

    private fun stopAsking() {
        asking?.cancel()
        asking = null
    }

    /** What was chosen: into the diary, and back to Today; or into the meal being built, and back to it. */
    fun use(body: FoodLogBody, ingredient: Boolean, diary: FoodDiary) {
        if (ingredient) {
            ingredients = ingredients + body
            steps = steps.take(steps.indexOfLast { it is FoodStep.BuildMeal } + 1)
        } else {
            diary.log(body)
            close()
        }
    }
}

@Composable
internal fun FoodScreens(nav: FoodNav) {
    val step = nav.steps.lastOrNull() ?: return
    val holder = rememberSaveableStateHolder()
    // A meal with ingredients isn't thrown away by one swipe
    var leaving by remember { mutableStateOf(false) }
    val back = { if (step is FoodStep.BuildMeal && nav.ingredients.isNotEmpty()) leaving = true else nav.back() }
    BackHandler(onBack = back)                              // a screen below may take it first
    holder.SaveableStateProvider("${nav.steps.size}-${step.key}") {
        when (step) {
            is FoodStep.Add -> AddFoodScreen(step, nav, back)
            is FoodStep.Card -> FoodCardScreen(step, nav, back)
            is FoodStep.Manual -> ManualFoodScreen(step, nav, back)
            is FoodStep.Drink -> DrinkScreen(step, nav, back)
            is FoodStep.MyFoodForm -> MyFoodScreen(step, nav, back)
            is FoodStep.BuildMeal -> BuildMealScreen(step, nav, back)
            is FoodStep.MealPhoto -> nav.asking?.let { MealPhotoScreen(step, it, nav, back) }
            is FoodStep.Photo -> FoodPhotoScreen(step, nav, back)
        }
    }
    if (leaving) AlertDialog(
        onDismissRequest = { leaving = false },
        title = { Text("Discard this meal?") },
        text = { Text("Headwind did not save it.") },
        confirmButton = { TextButton(onClick = { leaving = false; nav.back() }) { Text("Discard", color = MaterialTheme.colorScheme.error) } },
        dismissButton = { TextButton(onClick = { leaving = false }) { Text("Cancel") } },
    )
}
