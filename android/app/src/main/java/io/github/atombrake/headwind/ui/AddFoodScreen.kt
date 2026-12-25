package io.github.atombrake.headwind.ui

import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.LazyListScope
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.AddCircle
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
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
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalSoftwareKeyboardController
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.input.ImeAction
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Food
import io.github.atombrake.headwind.core.FoodDiary
import io.github.atombrake.headwind.core.FoodList
import io.github.atombrake.headwind.core.FoodLogBody
import io.github.atombrake.headwind.core.FoodNumber
import io.github.atombrake.headwind.core.FoodPhoto
import io.github.atombrake.headwind.core.MyFood
import io.github.atombrake.headwind.core.RecentFoods
import io.github.atombrake.headwind.core.SavedMeal
import io.github.atombrake.headwind.core.Serving
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.barcodeDigits
import io.github.atombrake.headwind.core.photoTerms
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch

/** The add screen's lists, with the Nutrition page's names. [source] is the entry's, as the web sends it (nutrition.js, sourceMap). */
internal enum class AddFoodTab(val label: String, val source: String) {
    Recent("Recent", "recent"), GoTos("Go-Tos", "favourite"), Recipes("Recipes", "saved_meal"), MyFoods("My Foods", "custom_food")
}

private sealed interface Search {
    data object Busy : Search
    data class Found(val text: String, val foods: List<Food>) : Search
    data class Failed(val why: String) : Search
}

/**
 * Add a food to a meal: from what's logged often, the Go-Tos, saved meals and My Foods, a search, a barcode, or typed in
 * (ios/Headwind/Food/AddFoodView.swift). As an ingredient it finds one for a meal being built instead, and logs nothing.
 */
@Composable
internal fun AddFoodScreen(step: FoodStep.Add, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val scope = rememberCoroutineScope()
    val keyboard = LocalSoftwareKeyboardController.current
    var tab by rememberSaveable { mutableStateOf(AddFoodTab.Recent) }
    val query = rememberTextFieldState()
    var search by remember { mutableStateOf<Search?>(null) }
    var searched by rememberSaveable { mutableStateOf("") }
    var scanning by rememberSaveable { mutableStateOf(false) }
    var deleting by remember { mutableStateOf<Deleting?>(null) }
    var problem by remember { mutableStateOf<String?>(null) }

    val lists = remember { FoodLists() }
    val recent = lists.recent
    LaunchedEffect(tab, nav.changes) {
        when (tab) {
            AddFoodTab.Recent -> recent.load(diary, step.meal.key, more = false)
            AddFoodTab.GoTos -> lists.goTos.load(diary, FoodList.goTos, diary.today?.favourites)
            AddFoodTab.MyFoods -> lists.myFoods.load(diary, FoodList.myFoods)
            AddFoodTab.Recipes -> lists.meals.load(diary, FoodList.savedMeals)
        }
    }

    fun find(text: String) {
        if (text.isEmpty()) return
        keyboard?.hide()
        searched = text
        search = Search.Busy
        scope.launch {
            val answer = try {
                Search.Found(text, diary.search(text))
            } catch (e: AppError) {
                Search.Failed(if (e.isNetwork) "A search needs a connection. You can still log your recent foods, Go-Tos and saved meals. The app sends them later." else e.message)
            }
            if (searched == text) search = answer
        }
    }
    LaunchedEffect(Unit) { if (searched.isNotEmpty() && search == null) find(searched) }        // back from a card, its results are looked up again
    LaunchedEffect(query.words.isEmpty()) { if (query.words.isEmpty()) { search = null; searched = "" } }

    /** Its card. */
    fun open(food: Food, source: String) = nav.open(FoodStep.Card(food, step.meal.key, step.day, source, ingredient = step.ingredient))

    /** The + button: logged as it is in the list, with no card. */
    fun add(food: Food, source: String) = nav.use(FoodLogBody.of(Serving.quick(food), step.day, step.meal.key, source), step.ingredient, diary)
    fun manual(name: String) = nav.open(FoodStep.Manual(name, step.meal.key, step.day, step.ingredient))
    val canEstimate = LocalSession.current.info?.canEstimateMeal == true
    val canChange = LocalSession.current.info?.hasWholeDiary == true

    FoodPage(if (step.ingredient) "Add ingredient" else "Add to ${step.meal.label}", "Cancel", onBack) {
        OutlinedTextField(
            state = query, lineLimits = TextFieldLineLimits.SingleLine, placeholder = { Text("Search foods") },
            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
            trailingIcon = { if (query.text.isNotEmpty()) IconButton(onClick = { query.clearText() }) { Icon(Icons.Filled.Clear, contentDescription = "Clear") } },
            keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), onKeyboardAction = { find(query.words) },
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp).testTag("search-foods"),
        )
        LazyColumn(Modifier.fillMaxSize().testTag("add-food-list"), contentPadding = PaddingValues(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            item(key = "ways") {
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { scanning = true }, Modifier.weight(1f).testTag("add-food-scan")) { Text("Scan", maxLines = 1) }
                    OutlinedButton(onClick = { manual("") }, Modifier.weight(1f).testTag("add-food-manual")) { Text("Manual", maxLines = 1) }
                    if (!step.ingredient && !diary.shown?.drinks.isNullOrEmpty())
                        OutlinedButton(onClick = { nav.open(FoodStep.Drink(step.meal.key, step.day)) }, Modifier.weight(1f).testTag("add-food-drink")) { Text("Drink", maxLines = 1) }
                }
            }
            if (!step.ingredient && canEstimate) item(key = "photo") {
                OutlinedButton(onClick = { nav.open(FoodStep.MealPhoto(step.meal.key, step.day)) }, Modifier.fillMaxWidth().testTag("add-food-photo")) { Text("Photo or description") }
            }
            when (val now = search) {
                null -> {
                    item(key = "tabs") {
                        Segmented(AddFoodTab.entries.filter { !step.ingredient || it != AddFoodTab.Recipes }.map { it.name to it.label }, tab.name) { tab = AddFoodTab.valueOf(it) }
                    }
                    when (tab) {
                        AddFoodTab.Recent -> {
                            heading(if (recent.fallback) "Nothing logged for ${step.meal.label} yet. These are your recent foods" else "Recent ${step.meal.label}")
                            state(recent.foods?.isEmpty(), recent.error)
                            foods(recent.foods, tab.source, ::open, ::add)
                            if (recent.hasMore) item(key = "more") { TextButton(onClick = { scope.launch { recent.load(diary, step.meal.key, more = true) } }) { Text("Load more") } }
                        }
                        AddFoodTab.GoTos -> {
                            heading("Your Go-To foods")
                            state(lists.goTos.items?.isEmpty(), lists.goTos.error)
                            foods(lists.goTos.items, tab.source, ::open, ::add, onDelete = if (canChange) { { deleting = Deleting.OfFood(it, FoodList.goTos) } } else null)
                        }
                        AddFoodTab.MyFoods -> {
                            heading("Foods that you made")
                            if (canChange) item(key = "create") { TextButton(onClick = { nav.open(FoodStep.MyFoodForm(null)) }, Modifier.testTag("create-food")) { Text("Create food") } }
                            state(lists.myFoods.items?.isEmpty(), lists.myFoods.error)
                            foods(lists.myFoods.items, tab.source, ::open, ::add,
                                onEdit = if (canChange) { { nav.open(FoodStep.MyFoodForm(it)) } } else null,
                                onDelete = if (canChange) { { deleting = Deleting.OfFood(it, FoodList.myFoods) } } else null)
                        }
                        AddFoodTab.Recipes -> {
                            heading("Saved meals")
                            if (canChange) item(key = "create") { TextButton(onClick = { nav.open(FoodStep.BuildMeal(step.meal, step.day)) }, Modifier.testTag("create-meal")) { Text("Create meal") } }
                            state(lists.meals.items?.isEmpty(), lists.meals.error, "No saved meals yet.")
                            itemsIndexed(lists.meals.items.orEmpty(), key = { _, m -> "meal-${m.id}" }) { _, meal ->
                                SavedMealRow(meal, step.meal.key, onDelete = if (canChange) { { deleting = Deleting.OfMeal(meal) } } else null) { scale, to ->
                                    diary.log(meal, scale, to, step.day)
                                    nav.close()
                                }
                                HorizontalDivider()
                            }
                        }
                    }
                }
                Search.Busy -> item(key = "busy") {
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) { CircularProgressIndicator(); Note("Searching…") }
                }
                is Search.Found -> {
                    heading("Results for “${now.text}”")
                    if (now.foods.isEmpty()) item(key = "none") {
                        Note("No results with calorie data. Try Manual entry.")
                        TextButton(onClick = { manual(query.words) }) { Text("Manual entry") }
                    }
                    foods(now.foods, "barcode", ::open, ::add)
                }
                is Search.Failed -> item(key = "failed") {
                    Note(now.why)
                    TextButton(onClick = { manual(query.words) }) { Text("Manual entry") }
                }
            }
        }
    }
    if (scanning) BarcodeDialog(onClose = { scanning = false }) { code, food, checked ->
        scanning = false
        if (food != null) open(food, "barcode") else manual("Barcode $code (${if (checked) "not found" else "not checked"})")
    }
    deleting?.let { what ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Delete “${what.name}”?") },
            confirmButton = {
                TextButton(onClick = {
                    deleting = null
                    scope.launch {
                        try {
                            when (what) {
                                is Deleting.OfFood -> what.food.id?.let { diary.deleteFood(it, what.list) }
                                is Deleting.OfMeal -> diary.deleteSavedMeal(what.meal)
                            }
                            nav.changes++
                        } catch (e: AppError) {
                            problem = e.message
                        }
                    }
                }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text("Cancel") } },
        )
    }
    problem?.let {
        AlertDialog(onDismissRequest = { problem = null }, title = { Text("Headwind could not delete it") }, text = { Text(it) },
            confirmButton = { TextButton(onClick = { problem = null }) { Text("OK") } })
    }
}

private sealed interface Deleting {
    val name: String
    data class OfFood(val food: Food, val list: FoodList<List<Food>>) : Deleting { override val name get() = food.name }
    data class OfMeal(val meal: SavedMeal) : Deleting { override val name get() = meal.name }
}

/** The lists as they were last loaded: the copy on the phone shows at once, and stays when there's no connection. */
private class FoodLists {
    class Kept<T> {
        var items by mutableStateOf<List<T>?>(null)
        var error by mutableStateOf<AppError?>(null)

        suspend fun load(diary: FoodDiary, list: FoodList<List<T>>, instead: List<T>? = null) {
            if (items == null) items = diary.saved(list) ?: instead
            try {
                items = diary.fetch(list)
                error = null
            } catch (e: AppError) {
                error = e
            }
        }
    }

    /** What's been logged for a meal before, most often and latest first. */
    class Recent {
        var foods by mutableStateOf<List<Food>?>(null)
        var hasMore by mutableStateOf(false)
        var fallback by mutableStateOf(false)
        var error by mutableStateOf<AppError?>(null)

        suspend fun load(diary: FoodDiary, meal: String, more: Boolean) {
            val offset = if (more) foods?.size ?: 0 else 0
            fun show(page: RecentFoods) {
                foods = foods.orEmpty().take(offset) + page.items
                hasMore = page.hasMore ?: false
                fallback = page.fallback ?: false
            }
            val list = FoodList.recent(meal, offset)
            if (foods == null) diary.saved(list)?.let(::show)
            try {
                show(diary.fetch(list))
                error = null
            } catch (e: AppError) {
                if (foods == null) diary.today?.recent?.takeIf { it.isNotEmpty() }?.let { show(RecentFoods(it, fallback = true)) }
                error = e
            }
        }
    }

    val recent = Recent()
    val goTos = Kept<Food>()
    val myFoods = Kept<Food>()
    val meals = Kept<SavedMeal>()
}

private fun LazyListScope.heading(text: String) = item(key = "heading") { Text(text, style = MaterialTheme.typography.titleSmall) }

/** Loading, nothing there, or why it couldn't load, at the top of a list. With a kept list on screen, only that it's a kept one. */
private fun LazyListScope.state(isEmpty: Boolean?, error: AppError?, empty: String = "Nothing here yet.") {
    if (error == null && isEmpty == false) return
    item(key = "state") {
        when {
            error != null -> Note(if (isEmpty != null && error.isNetwork) "No connection. This is the last list that the app loaded." else error.message)
            isEmpty == null -> CircularProgressIndicator()
            else -> Note(empty)
        }
    }
}

private fun LazyListScope.foods(
    foods: List<Food>?, source: String, open: (Food, String) -> Unit, add: (Food, String) -> Unit, onEdit: ((Food) -> Unit)? = null, onDelete: ((Food) -> Unit)? = null,
) = itemsIndexed(foods.orEmpty()) { _, food ->
    FoodRow(food, { open(food, source) }, { add(food, source) }, onEdit?.takeIf { food.id != null }?.let { { it(food) } }, onDelete?.takeIf { food.id != null }?.let { { it(food) } })
}

/** A food in a list: tap it for its card, or + to log it as it is. */
@Composable
private fun FoodRow(food: Food, onOpen: () -> Unit, onAdd: () -> Unit, onEdit: (() -> Unit)?, onDelete: (() -> Unit)?) {
    var menu by remember { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Row(Modifier.weight(1f).clickable(onClick = onOpen).testTag("food-row"), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            FoodThumb(food.imageUrl)
            Column {
                food.brand?.let { Note(it) }
                Text(food.name, maxLines = 2, overflow = TextOverflow.Ellipsis)
                Note(listOfNotNull(food.meta, food.sharedFrom?.let { "from $it" }).filter { it.isNotEmpty() }.joinToString(" · "))
            }
        }
        IconButton(onClick = onAdd, Modifier.testTag("quick-add")) { Icon(Icons.Filled.AddCircle, contentDescription = "Add ${food.name}", tint = MaterialTheme.colorScheme.primary) }
        if (onDelete != null) Box {
            IconButton(onClick = { menu = true }, Modifier.testTag("food-menu")) { Icon(Icons.Filled.MoreVert, contentDescription = "Change ${food.name}") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                if (onEdit != null) DropdownMenuItem(text = { Text("Edit") }, onClick = { menu = false; onEdit() })
                DropdownMenuItem(text = { Text("Delete", color = MaterialTheme.colorScheme.error) }, onClick = { menu = false; onDelete() })
            }
        }
    }
}

@Composable
private fun SavedMealRow(saved: SavedMeal, startMeal: String, onDelete: (() -> Unit)?, onLog: (Double, String) -> Unit) {
    var scale by rememberSaveable(saved.id) { mutableStateOf(1.0) }
    var meal by rememberSaveable(saved.id) { mutableStateOf(startMeal) }
    Column(Modifier.fillMaxWidth().padding(vertical = 4.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(saved.name)
        Note("${Units.whole(saved.totalCal)} kcal · ${saved.items.joinToString(", ") { it.foodName }}")
        Segmented(SavedMeal.scales.map { "$it" to "${FoodNumber.text(it)}×" }, "$scale") { scale = it.toDouble() }
        MealPicker(meal, "Add to") { meal = it }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { onLog(scale, meal) }, enabled = saved.items.isNotEmpty(), modifier = Modifier.testTag("log-saved-meal").semantics { contentDescription = "Log ${saved.name}" }) { Text("Log") }
            if (onDelete != null) TextButton(onClick = onDelete, modifier = Modifier.testTag("delete-saved-meal").semantics { contentDescription = "Delete ${saved.name}" }) {
                Text("Delete", color = MaterialTheme.colorScheme.error)
            }
        }
    }
}

/** Scan a product's barcode, or type its number, and look it up. [onFound] gets the code, the food when there's one, and whether the server was asked. */
@Composable
private fun BarcodeDialog(onClose: () -> Unit, onFound: (String, Food?, Boolean) -> Unit) {
    val diary = LocalDiary.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val typed = rememberTextFieldState()
    var looking by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    fun lookUp(text: String) {
        val code = barcodeDigits(text)                      // it goes into the address of the request, so only what one can hold
        if (code.isEmpty() || looking) return
        looking = true
        scope.launch {                                      // gone with the dialog: closed while looking, what it finds isn't wanted
            try {
                onFound(code, diary.lookUp(code), true)
            } catch (_: AppError) {
                // With no connection, one logged before can still be found among the foods kept on the phone.
                onFound(code, diary.kept(code), false)
            } finally {
                looking = false
            }
        }
    }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("Scan a barcode") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Button(onClick = { error = null; scanBarcode(context, ::lookUp) { error = "The app could not open the scanner. Enter the number below the barcode." } },
                    enabled = !looking, modifier = Modifier.fillMaxWidth()) { Text("Open the scanner") }
                OutlinedTextField(
                    state = typed, lineLimits = TextFieldLineLimits.SingleLine, label = { Text("Number below the barcode") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number), modifier = Modifier.fillMaxWidth().testTag("barcode-number"),
                )
                if (looking) Note("Looking up…")
                error?.let { Problem(it) }
            }
        },
        confirmButton = { TextButton(onClick = { lookUp(typed.words) }, enabled = !looking && barcodeDigits(typed.words).length >= 6) { Text("Look up") } },
        dismissButton = { TextButton(onClick = onClose) { Text("Cancel") } },
    )
}

/** Create food or Edit food: one of the athlete's own, per 100 g. */
@Composable
internal fun MyFoodScreen(step: FoodStep.MyFoodForm, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val scope = rememberCoroutineScope()
    val was = step.food
    val name = rememberTextFieldState(was?.name.orEmpty())
    val brand = rememberTextFieldState(was?.brand.orEmpty())
    val kcal = numberState(was?.nutrients?.calories, 2)
    val protein = numberState(was?.nutrients?.protein, 2)
    val carbs = numberState(was?.nutrients?.carbs, 2)
    val fat = numberState(was?.nutrients?.fat, 2)
    val serving = numberState(was?.servingG, 2)
    var photo by rememberSaveable { mutableStateOf(was?.imageUrl) }
    var naming by remember { mutableStateOf(false) }
    var saving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    fun save() {
        val calories = kcal.number ?: return
        saving = true
        scope.launch {
            try {
                diary.saveMyFood(MyFood(name.words, brand.words.ifEmpty { null }, calories, protein.number, carbs.number, fat.number, serving.number?.takeIf { it > 0 }, photo), was?.id)
                nav.changes++
                nav.back()
            } catch (e: AppError) {
                error = "Headwind could not save it. ${e.message}"
            } finally {
                saving = false
            }
        }
    }
    FoodPage(if (was == null) "Create food" else "Edit food", "Cancel", onBack, "Save", "save-my-food", name.words.isNotEmpty() && kcal.number != null && !saving, ::save) {
        FormColumn {
            photo?.let { FoodThumb(it, 72.dp) }
            WordRow("Name", name, "my-food-name", "e.g. Mum's flapjack", Modifier.onFocusChanged {
                val title = name.words
                if (naming && !it.isFocused && photo == null && title.isNotEmpty()) scope.launch {
                    val found = diary.stockPhoto(title)
                    if (photo == null && title == name.words) photo = found
                }
                naming = it.isFocused
            })
            WordRow("Brand (optional)", brand, "my-food-brand")
            Text("Values per 100g", style = MaterialTheme.typography.titleSmall)
            NumberRow("Calories (kcal)", kcal, "my-food-kcal")
            NumberRow("Protein (g)", protein, "my-food-protein", "optional")
            NumberRow("Carbs (g)", carbs, "my-food-carbs", "optional")
            NumberRow("Fat (g)", fat, "my-food-fat", "optional")
            Note("Enter a name and the calories (per 100g).")
            NumberRow("Default serving (g)", serving, "my-food-serving", "optional")
            error?.let { Problem(it, Modifier.testTag("my-food-error")) }
        }
    }
}

/** Build a meal: a name and its ingredients, each found as a food is for the diary, kept as a saved meal under Recipes. Nothing is logged. */
@Composable
internal fun BuildMealScreen(step: FoodStep.BuildMeal, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val scope = rememberCoroutineScope()
    val name = rememberTextFieldState()
    var saving by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }
    FoodPage("Build a meal", "Cancel", onBack, "Save meal", "save-meal", name.words.isNotEmpty() && nav.ingredients.isNotEmpty() && !saving, onAction = {
        saving = true
        scope.launch {
            try {
                diary.saveMeal(name.words, nav.ingredients)
                nav.changes++
                nav.back()
            } catch (e: AppError) {
                error = "Headwind could not save the meal. ${e.message}"
            } finally {
                saving = false
            }
        }
    }) {
        FormColumn {
            WordRow("Meal name", name, "build-name", "e.g. Post-ride recovery")
            Text("Ingredients", style = MaterialTheme.typography.titleSmall)
            if (nav.ingredients.isEmpty()) Note("No ingredients yet")
            nav.ingredients.forEachIndexed { i, food ->
                Row(Modifier.testTag("ingredient"), verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(food.name)
                        food.servingG?.let { Note("${FoodNumber.text(it / food.quantity)}g × ${FoodNumber.text(food.quantity, 2)}") }
                    }
                    Note("${Units.whole(food.calories ?: 0.0)} kcal")
                    IconButton(onClick = { nav.ingredients = nav.ingredients.filterIndexed { n, _ -> n != i } }) { Icon(Icons.Filled.Close, contentDescription = "Remove ${food.name}") }
                }
            }
            OutlinedButton(onClick = { nav.open(FoodStep.Add(step.meal, step.day, ingredient = true)) }, Modifier.testTag("add-ingredient")) { Text("Add ingredient") }
            Text("${Units.whole(nav.ingredients.sumOf { it.calories ?: 0.0 })} kcal", Modifier.testTag("build-total"), style = MaterialTheme.typography.titleMedium)
            error?.let { Problem(it, Modifier.testTag("build-error")) }
        }
    }
}

/** Choose a photo for a food: one the server finds, or the athlete's own. The server puts it on every entry of the food. */
@OptIn(ExperimentalLayoutApi::class)
@Composable
internal fun FoodPhotoScreen(step: FoodStep.Photo, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val terms = rememberTextFieldState(photoTerms(step.food))
    var found by remember { mutableStateOf(emptyList<FoodPhoto>()) }
    var status by remember { mutableStateOf("Searching…") }
    var saving by remember { mutableStateOf(false) }
    var search by remember { mutableStateOf<Job?>(null) }

    /** The first search is by every term the server works out; an edited box is searched for as it is. */
    fun look(words: String?) {
        search?.cancel()
        found = emptyList()
        status = "Searching…"
        search = scope.launch {
            try {
                found = diary.photos(step.food, words)
                status = if (found.isEmpty()) "No photos found. Try different words, or take a photo." else "Tap the correct one"
            } catch (e: AppError) {
                status = "Search failed. ${e.message}"
            }
        }
    }

    fun save(send: suspend () -> String) {
        if (saving) return
        saving = true
        status = "Saving…"
        scope.launch {
            try {
                val url = send()
                nav.back()
                nav.photo = step.food to url
                diary.refreshSoon()                         // the server has put it on the entries of this food
            } catch (e: AppError) {
                status = "Headwind could not save it. ${e.message}"
            } finally {
                saving = false
            }
        }
    }
    LaunchedEffect(Unit) { look(null) }
    val library = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null) save { diary.upload(PhotoPrep.jpeg(context, uri, keepPlace = false), step.food) }
    }
    val camera = rememberCamera { uri -> save { diary.upload(PhotoPrep.jpeg(context, uri, keepPlace = false), step.food) } }

    FoodPage("Choose a photo", "Cancel", onBack) {
        Column(Modifier.padding(horizontal = 16.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    state = terms, lineLimits = TextFieldLineLimits.SingleLine, label = { Text("Search terms") },
                    keyboardOptions = KeyboardOptions(imeAction = ImeAction.Search), onKeyboardAction = { look(terms.words) }, modifier = Modifier.weight(1f).testTag("photo-terms"),
                )
                Button(onClick = { look(terms.words) }, enabled = !saving) { Text("Search") }
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (camera != null) OutlinedButton(onClick = camera, enabled = !saving) { Text("Take a photo") }
                OutlinedButton(onClick = { library.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) }, enabled = !saving,
                    modifier = Modifier.testTag("photo-library")) { Text("Choose from library") }
            }
            Note(status, Modifier.testTag("photo-status"))
        }
        LazyVerticalGrid(GridCells.Adaptive(100.dp), contentPadding = PaddingValues(16.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(found, key = { it.url }) { photo ->
                Column(Modifier.clickable(enabled = !saving) { save { diary.setPhoto(photo.url, step.food) } }.testTag("photo-choice").semantics(mergeDescendants = true) {
                    contentDescription = photo.title ?: "Photo"
                }, horizontalAlignment = Alignment.CenterHorizontally) {
                    Surface(Modifier.fillMaxWidth().aspectRatio(1f), shape = RoundedCornerShape(10.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
                        // one that won't load isn't offered
                        FoodImage(photo.url, 400, Modifier.fillMaxSize(), onLoaded = { loaded -> if (!loaded) found = found.filterNot { it.url == photo.url } })
                    }
                    Note(photo.source.orEmpty())
                }
            }
        }
    }
}
