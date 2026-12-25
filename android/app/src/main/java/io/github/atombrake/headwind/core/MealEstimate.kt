package io.github.atombrake.headwind.core

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.time.Instant
import java.util.UUID

/** POST /nutrition/api/estimate-meal's reply (services/food_vision.estimate_meal): what the AI made of the photos and the note. */
@Serializable
data class MealEstimate(
    val name: String,
    val items: List<Item>,
    val confidence: String? = null,
    val assumptions: String? = null,
    val caloriesLow: Double? = null,
    val caloriesHigh: Double? = null,
    /** The first photo, as the server keeps it for the entry. */
    val imageUrl: String? = null,
) {
    @Serializable
    data class Item(
        val name: String,
        /** "food", "alcohol", "water" or "drink". */
        val kind: String? = null, val portion: String? = null,
        val calories: Double? = null, val protein: Double? = null, val carbs: Double? = null, val fat: Double? = null, val fibre: Double? = null,
        val sugar: Double? = null, val satFat: Double? = null, val salt: Double? = null,
        val ml: Double? = null, val abv: Double? = null, val grams: Double? = null, val alcoholUnits: Double? = null,
    )
}

/**
 * The review of an estimate before it's logged: the Nutrition page's (static/js/nutrition.js, pmRenderReview to pmEntries) and the iPhone's
 * (ios/Headwind/Food/MealEstimate.swift), with the same sums. The items are the AI's at 1×, renamed, removed or re-weighed here; [scale]
 * multiplies everything at the end.
 */
data class MealReview(
    val name: String,
    val items: List<Item>,
    val countWater: Boolean,
    val save: Save = Save.No,
    val scale: Double = 1.0,
    val split: Boolean = false,
    /** Totals typed over, for one entry only; changing the items drops them. */
    val typedTotals: Nutrients? = null,
    val aiName: String,
    val confidence: String,
    val assumptions: String,
    val low: Double,
    val high: Double,
    val imageUrl: String?,
    /** "photo_ai" or "text_ai", as the web sends it. */
    val source: String,
) {
    data class Item(
        val id: Int, val name: String, val kind: String, val portion: String, val ml: Double?, val abv: Double?, val grams: Double?, val units: Double?,
        val nutrients: Nutrients,
        /** The AI's own figures, which a new kcal scales: a 0 on the way to another number mustn't lose the macros. */
        val given: Nutrients = nutrients,
    ) {
        val kcal: Double get() = nutrients.calories ?: 0.0

        /** A drink that can count towards the day's water. */
        val isFluid: Boolean get() = kind == "water" || kind == "drink"

        /** Plain water counted as water isn't logged as food too. */
        val isJustWater: Boolean get() = kind == "water" && kcal <= 0
    }

    /** How it's kept for next time: what can be is what's logged. */
    enum class Save(val label: String) { No("Don't save"), GoTo("As a Go-To"), Food("In My Foods (per 100 g)"), Meal("As a saved meal (these items)") }

    /** One of the figures of the total. A figure the AI may not give can be unknown; the rest are none when their box is empty. */
    enum class Figure(val label: String, val places: Int, val mayBeUnknown: Boolean, val get: (Nutrients) -> Double?, val set: (Nutrients, Double?) -> Nutrients) {
        Kcal("kcal", 0, false, { it.calories }, { n, v -> n.copy(calories = v) }),
        Protein("Protein g", 1, false, { it.protein }, { n, v -> n.copy(protein = v) }),
        Carbs("Carbs g", 1, false, { it.carbs }, { n, v -> n.copy(carbs = v) }),
        Fat("Fat g", 1, false, { it.fat }, { n, v -> n.copy(fat = v) }),
        Fibre("Fibre g", 1, false, { it.fibre }, { n, v -> n.copy(fibre = v) }),
        Sugar("Sugar g (total)", 1, true, { it.sugar }, { n, v -> n.copy(sugar = v) }),
        Saturates("Saturates g", 1, true, { it.satFat }, { n, v -> n.copy(satFat = v) }),
        Salt("Salt g", 2, true, { it.salt }, { n, v -> n.copy(salt = v) }),
    }

    // Changes

    /** A new kcal for an item, at the portion shown: its macros follow in proportion. Its volume and units don't: a pint is still a pint. */
    fun withKcal(shown: Double?, id: Int): MealReview {
        if (shown == null || items.none { it.id == id }) return this
        val kcal = shown / scale
        return copy(typedTotals = null, items = items.map { i ->
            if (i.id != id) return@map i
            val was = i.given.calories ?: 0.0
            i.copy(nutrients = (if (was > 0) i.given.scaled(kcal / was) else i.nutrients).copy(calories = kcal))
        })
    }

    fun renamed(id: Int, name: String) = copy(items = items.map { if (it.id == id) it.copy(name = name) else it })

    fun without(id: Int): MealReview {
        if (items.size < 2) return this
        val left = items.filter { it.id != id }
        return copy(items = left, typedTotals = null, split = split && left.size > 1).settled()
    }

    fun splitUp(on: Boolean) = copy(split = on && items.size > 1, typedTotals = null).settled()

    /** A total typed over, at the portion shown, so the portion buttons scale the typed figure. */
    fun withTotal(figure: Figure, shown: Double?): MealReview =
        if (split) this else copy(typedTotals = figure.set(totals, shown?.div(scale) ?: if (figure.mayBeUnknown) null else 0.0))

    fun countingWater(on: Boolean) = copy(countWater = on).settled()

    private fun settled() = if (save in saveChoices) this else copy(save = Save.No)

    // Sums

    /** At 1×. */
    val totals: Nutrients get() = typedTotals ?: sum(items)
    val units: Double get() = FoodNumber.round(items.sumOf { it.units ?: 0.0 } * scale, 1)

    /** The drinks without alcohol, whether or not they're counted. */
    val drinkMl: Double get() = FoodNumber.round(items.sumOf { if (it.isFluid) it.ml ?: 0.0 else 0.0 } * scale, 0)
    val waterMl: Double get() = if (countWater) drinkMl else 0.0
    val foodItems: List<Item> get() = if (waterMl > 0) items.filterNot { it.isJustWater } else items

    /** Known only when everything's weight is. */
    private fun grams(items: List<Item>): Double? {
        val known = items.mapNotNull { it.grams }.filter { it > 0 }
        return if (items.isEmpty() || known.size < items.size) null else known.sum()
    }

    // What it says

    /** "~150 g · P 5 · C 48 · F 1.2 g", under an item. */
    fun meta(i: Item): String {
        fun f(v: Double?) = FoodNumber.text(FoodNumber.round((v ?: 0.0) * scale, 1))
        val fluid = if (i.isFluid) i.ml?.takeIf { it > 0 } else null
        val saysMl = Regex("""\bml\b""", RegexOption.IGNORE_CASE).containsMatchIn(i.portion)
        return listOfNotNull(
            i.portion.takeUnless { it.isEmpty() || (fluid != null && saysMl) },                 // a drink's ml shows once, below
            if (i.kcal > 0) "P ${f(i.nutrients.protein)} · C ${f(i.nutrients.carbs)} · F ${f(i.nutrients.fat)} g" else null,
            i.units?.takeIf { it > 0 }?.let { "🍺 ${f(it)} units (${FoodNumber.text(i.abv ?: 0.0)}%)" },
            fluid?.let { "💧 ${Units.whole(FoodNumber.round(it * scale, 0))} ml" },
        ).joinToString(" · ")
    }

    val count: String get() = if (foodItems.size == 1) "1 entry" else "${foodItems.size} entries"
    val range: String get() =
        "The probable range is ${Units.whole(FoodNumber.round(low * scale, 0))}–${Units.whole(FoodNumber.round(high * scale, 0))} kcal. " +
            "This is only an estimate, because restaurant portions and hidden oil are difficult to judge."

    val logLabel: String get() {
        val food = foodItems
        val water = Units.whole(waterMl)
        if (food.isEmpty()) return "Add $water ml water"
        val all = typedTotals ?: sum(food)
        return "Log${if (split && food.size > 1) " ${food.size} items" else ""} · ${Units.whole(FoodNumber.round((all.calories ?: 0.0) * scale, 0))} kcal" +
            if (waterMl > 0) " + $water ml water" else ""
    }

    /** The name on top names the one entry, or the saved meal. */
    val isNamed: Boolean get() = !split || save == Save.Meal

    /** The one entry has no name: everything else has one, or is given it. */
    val needsName: Boolean get() = !split && foodItems.isNotEmpty() && name.isBlank()

    val saveChoices: List<Save> get() =
        if (split) listOf(Save.No, Save.Meal) else listOfNotNull(Save.No, Save.GoTo, if (grams(foodItems) == null) null else Save.Food)

    val saveNote: String get() = when (save) {
        Save.GoTo -> "Goes in Go-Tos, with these figures. You do not need the AI for it again."
        Save.Food -> "Goes in My Foods, per 100 g. You can then log a different quantity of it."
        Save.Meal -> "Goes in Recipes, with the name above. One tap logs these items again."
        Save.No -> if (split || grams(foodItems) != null) "" else "My Foods needs a weight, but the AI did not give one for each item here."
    }

    // What's logged

    /** One entry for the whole meal or one for each item, at the portion chosen. None when it's only water, counted as water. */
    fun entries(date: String, meal: String): List<FoodLogBody> {
        val food = foodItems
        fun row(name: String, n: Nutrients, units: Double, grams: Double?): FoodLogBody {
            fun r(v: Double?, places: Int = 1) = v?.let { FoodNumber.round(it * scale, places) }
            val total = Nutrients(r(n.calories, 0), r(n.protein), r(n.carbs), r(n.fat), r(n.fibre), r(n.sugar), r(n.satFat), r(n.salt, 2), if (units > 0) r(units, 2) else null)
            return FoodLogBody.of(date, name, total, grams?.takeIf { it > 0 }?.let { r(it, 0) }, meal = meal, source = source).copy(imageUrl = imageUrl)
        }
        if (food.isEmpty()) return emptyList()
        if (split) return food.map { row(it.name.trim().ifEmpty { "Item" }, it.nutrients, it.units ?: 0.0, it.grams) }
        return listOf(row(name.trim(), typedTotals ?: sum(food), food.sumOf { it.units ?: 0.0 }, grams(food)))
    }

    companion object {
        val scales = listOf(0.5, 0.75, 1.0, 1.25, 1.5)

        fun of(e: MealEstimate, fromPhotos: Boolean, countWater: Boolean) = MealReview(
            name = e.name, aiName = e.name, countWater = countWater,
            items = e.items.mapIndexed { n, i ->
                Item(n, i.name, i.kind ?: "food", i.portion.orEmpty(), i.ml, i.abv, i.grams, i.alcoholUnits, Nutrients(
                    i.calories ?: 0.0, i.protein ?: 0.0, i.carbs ?: 0.0, i.fat ?: 0.0, i.fibre ?: 0.0, i.sugar, i.satFat, i.salt,
                ))
            },
            confidence = e.confidence ?: "medium", assumptions = e.assumptions.orEmpty(), low = e.caloriesLow ?: 0.0, high = e.caloriesHigh ?: 0.0,
            imageUrl = e.imageUrl, source = if (fromPhotos) "photo_ai" else "text_ai",
        )

        private fun sum(items: List<Item>): Nutrients {
            fun all(v: (Nutrients) -> Double?) = items.sumOf { v(it.nutrients) ?: 0.0 }
            fun known(v: (Nutrients) -> Double?) = if (items.any { v(it.nutrients) != null }) all(v) else null
            return Nutrients(all { it.calories }, all { it.protein }, all { it.carbs }, all { it.fat }, all { it.fibre }, known { it.sugar }, known { it.satFat }, known { it.salt })
        }

        /** What to say when there's no estimate. */
        fun why(error: AppError): String {
            val what = when {
                error !is AppError.Network -> error.message
                error.cause is java.net.SocketTimeoutException || error.cause is java.io.InterruptedIOException -> "The estimate took too long."
                else -> "An estimate needs a connection to your Headwind, and there is no connection now."
            }
            return "$what The app keeps your photos and note here, thus you can try again."
        }
    }
}

/**
 * The photos and the note for an estimate. They're kept on the phone until the meal is logged or they're cleared, so an estimate that failed (no
 * connection, no AI provider) can be tried again later, after the app has been closed too.
 */
class MealDraft(private val folder: File) {
    class Photo(val id: String, val jpeg: ByteArray)

    var photos by mutableStateOf(emptyList<Photo>())
        private set
    var note by mutableStateOf("")
        private set

    /** When what's here was last changed, if that was before the app was last opened. */
    var keptFrom by mutableStateOf<Instant?>(null)
        private set

    @Serializable private class Saved(val note: String, val photos: List<String>, val at: Long)
    private val file = File(folder, "draft.json")
    private fun photoFile(id: String) = File(folder, "$id.jpg")

    init {
        runCatching { Json.decodeFromString<Saved>(file.readText()) }.getOrNull()?.let { saved ->
            note = saved.note
            photos = saved.photos.mapNotNull { id -> runCatching { Photo(id, photoFile(id).readBytes()) }.getOrNull() }
            if (!isEmpty) keptFrom = Instant.ofEpochMilli(saved.at)
        }
    }

    val isEmpty: Boolean get() = photos.isEmpty() && note.isBlank()
    val room: Int get() = MAX_PHOTOS - photos.size

    fun add(jpeg: ByteArray) {
        if (room <= 0) return
        val photo = Photo(UUID.randomUUID().toString(), jpeg)
        photos = photos + photo
        save(photo)
    }

    fun remove(id: String) {
        photos = photos.filter { it.id != id }
        photoFile(id).delete()
        save()
    }

    fun write(text: String) {
        val cut = text.take(MAX_NOTE)
        if (cut == note) return
        note = cut
        save()
    }

    fun clear() {
        photos = emptyList()
        note = ""
        keptFrom = null
        folder.deleteRecursively()
    }

    /** A phone too full to keep it still has it for as long as the app is open. */
    private fun save(new: Photo? = null) {
        if (isEmpty) return clear()
        runCatching {
            folder.mkdirs()
            new?.let { photoFile(it.id).writeBytes(it.jpeg) }
            FoodDiary.write(file, Json.encodeToString(Saved(note, photos.map { it.id }, System.currentTimeMillis())))
        }
    }

    companion object {
        /** As the server's: food_vision.MAX_MEAL_PHOTOS, and what it reads of a note. */
        const val MAX_PHOTOS = 4
        const val MAX_NOTE = 600
    }
}
