package io.github.atombrake.headwind.core

import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.descriptors.SerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonDecoder
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import java.math.BigDecimal
import java.math.RoundingMode
import java.time.LocalDate
import java.time.LocalTime
import java.time.format.DateTimeFormatter
import java.util.Locale
import kotlin.math.floor

/** The figures of an amount of food, as the server names them (alcohol in UK units). null is unknown, not none. */
@Serializable
data class Nutrients(
    val calories: Double? = null, val protein: Double? = null, val carbs: Double? = null, val fat: Double? = null, val fibre: Double? = null,
    val sugar: Double? = null, val satFat: Double? = null, val salt: Double? = null, val alcoholUnits: Double? = null,
) {
    fun scaled(f: Double) = Nutrients(
        calories?.times(f), protein?.times(f), carbs?.times(f), fat?.times(f), fibre?.times(f), sugar?.times(f), satFat?.times(f), salt?.times(f),
        alcoholUnits?.times(f),
    )
}

/** One row of the food diary (FoodLog, as /today sends it). Its figures and weight are the whole entry's, quantity included. */
@Serializable
data class FoodEntry(
    val id: Int, val foodName: String, val brand: String? = null,
    val calories: Double? = null, val protein: Double? = null, val carbs: Double? = null, val fat: Double? = null, val fibre: Double? = null,
    val sugar: Double? = null, val satFat: Double? = null, val salt: Double? = null, val alcoholUnits: Double? = null,
    val servingG: Double? = null, val quantity: Double? = null, val barcode: String? = null, val mealType: String? = null, val source: String? = null,
    val imageUrl: String? = null, val nutriScoreGrade: String? = null, val nutriScoreLabel: String? = null, val verified: Boolean? = null,
    val tags: List<Food.Tag>? = null,
) {
    val nutrients get() = Nutrients(calories, protein, carbs, fat, fibre, sugar, satFat, salt, alcoholUnits)

    /** The line under its name, as the Nutrition page has it: "60g · ×2 · P7g · C40g · F4g". */
    val meta: String get() {
        fun g(letter: String, v: Double?) = v?.takeIf { it > 0 }?.let { "$letter${FoodNumber.whole(it)}g" }
        val many = quantity?.takeIf { it != 1.0 && it > 0 }?.let { "×${FoodNumber.text(it)}" }
        val units = alcoholUnits?.takeIf { it > 0 }?.let { "${FoodNumber.text(it)} units" }
        val guess = if (source == "photo_ai" || source == "text_ai") "≈ AI estimate" else null
        return listOfNotNull(g("", servingG), many, g("P", protein), g("C", carbs), g("F", fat), g("S", sugar), units, guess).joinToString(" · ")
    }
}

/**
 * A food to log, whichever list it came from. A product (a search, a barcode, My Foods) has its figures per 100 g; one logged before, a Go-To or a
 * diary entry has them per serving.
 */
@Serializable(with = FoodSerializer::class)
data class Food(
    /** Its row among the Go-Tos or My Foods, for changing or deleting it there. */
    val id: Int? = null,
    val name: String,
    val brand: String? = null,
    val barcode: String? = null,
    val basis: Basis,
    /** Per 100 g, or for one serving. */
    val nutrients: Nutrients,
    /** The weight of one serving, if it's known. */
    val servingG: Double? = null,
    val quantity: Double = 1.0,
    val mealType: String? = null,
    val imageUrl: String? = null,
    val nutriScoreGrade: String? = null,
    val nutriScoreLabel: String? = null,
    val verified: Boolean = false,
    val tags: List<Tag> = emptyList(),
    /** The friend whose Headwind it came from. */
    val sharedFrom: String? = null,
    /** A drink's strength, or a typical one to check when only its name says it's a drink. */
    val abv: Double? = null,
    val abvGuess: Double? = null,
    val alcoholic: Boolean = false,
) {
    enum class Basis { Per100g, Serving }

    @Serializable data class Tag(val label: String, val color: String? = null)

    /** Whether the card asks for a strength. */
    val isDrink get() = alcoholic || abv != null || (nutrients.alcoholUnits ?: 0.0) > 0

    /** What the strength field starts on: the known strength, the one the logged units imply, else the typical one. */
    val startingABV: Double? get() {
        abv?.let { return it }
        val units = nutrients.alcoholUnits
        if (basis == Basis.Serving && units != null && servingG != null) return FoodNumber.round(units * 1000 / servingG, 1)
        return abvGuess
    }

    /** The line in the add lists, for what + logs: "40g · 147 kcal". A product with no serving is taken as 100 g. */
    val meta: String get() {
        val total = Serving.of(this).total
        return listOfNotNull(total.grams?.let { "${FoodNumber.whole(it)}g" }, total.nutrients.calories?.let { "${FoodNumber.whole(it)} kcal" }).joinToString(" · ")
    }

    companion object {
        /** A diary entry holds totals, so its figures are divided by its quantity here: opened and saved again unchanged, it stays the same. */
        fun of(e: FoodEntry): Food {
            val quantity = e.quantity?.takeIf { it > 0 } ?: 1.0
            return Food(
                name = e.foodName, brand = e.brand, barcode = e.barcode, basis = Basis.Serving, nutrients = e.nutrients.scaled(1 / quantity),
                servingG = e.servingG?.takeIf { it > 0 }?.div(quantity), quantity = quantity, mealType = e.mealType, imageUrl = e.imageUrl,
                nutriScoreGrade = e.nutriScoreGrade, nutriScoreLabel = e.nutriScoreLabel, verified = e.verified ?: false, tags = e.tags.orEmpty(),
                alcoholic = (e.alcoholUnits ?: 0.0) > 0,
            )
        }

        /** Open Food Facts' figures pass through the server as they are, and a few are text. */
        internal fun of(json: JsonObject): Food {
            fun primitive(key: String) = json[key] as? JsonPrimitive
            fun number(key: String) = primitive(key)?.contentOrNull?.toDoubleOrNull()?.takeIf { it.isFinite() && it >= 0 }
            fun text(key: String) = primitive(key)?.takeIf { it.isString }?.contentOrNull?.ifEmpty { null }
            fun yes(key: String) = primitive(key)?.booleanOrNull ?: false

            val per100 = "kcalPer100g" in json
            val grams = number("servingG")?.takeIf { it > 0 }
            val count = if (per100) 1.0 else number("quantity")?.takeIf { it > 0 } ?: 1.0
            return Food(
                id = primitive("id")?.contentOrNull?.toIntOrNull(),
                name = text("name") ?: text("foodName") ?: throw SerializationException("a food with no name"),
                brand = text("brand"), barcode = text("barcode"),
                basis = if (per100) Basis.Per100g else Basis.Serving,
                nutrients = if (per100) Nutrients(
                    number("kcalPer100g"), number("proteinPer100g"), number("carbsPer100g"), number("fatPer100g"), number("fibrePer100g"),
                    number("sugarsPer100g"), number("satFatPer100g"), number("saltPer100g"),
                ) else Nutrients(
                    number("calories"), number("protein"), number("carbs"), number("fat"), number("fibre"), number("sugar"), number("satFat"),
                    number("salt"), number("alcoholUnits"),
                ).scaled(1 / count),
                servingG = grams?.div(count), quantity = count,
                mealType = text("mealType"), imageUrl = text("imageUrl"), nutriScoreGrade = text("nutriScoreGrade"),
                nutriScoreLabel = text("nutriScoreLabel"), verified = yes("verified"),
                tags = (json["tags"] as? JsonArray).orEmpty().mapNotNull { runCatching { ApiClient.json.decodeFromJsonElement(Tag.serializer(), it) }.getOrNull() },
                sharedFrom = text("sharedFrom"), abv = number("abv"), abvGuess = number("abvGuess"), alcoholic = yes("alcoholic"),
            )
        }
    }
}

internal object FoodSerializer : KSerializer<Food> {
    override val descriptor: SerialDescriptor = JsonElement.serializer().descriptor
    override fun deserialize(decoder: Decoder): Food =
        Food.of((decoder as JsonDecoder).decodeJsonElement() as? JsonObject ?: throw SerializationException("not a food"))
    override fun serialize(encoder: Encoder, value: Food) = throw SerializationException("The app sends a food as a FoodLogBody")
}

/** An amount of food: its figures, and its weight when that's known. */
data class Amount(val nutrients: Nutrients, val grams: Double?)

/** How much of a food: what the card's boxes hold, and the figures they come to (nutrition.js, fdComputeTotals). */
data class Serving(
    val food: Food,
    val grams: Double?,
    val quantity: Double,
    /** The strength shown for a drink; units are worked out from it. */
    val abv: Double?,
    /** The weight the food's figures describe, for one that had none: the first weight given to it. After that a new weight scales them. */
    val baseGrams: Double? = null,
) {
    /** No weight on record, so typing one says what this portion weighed rather than changing it. */
    val needsBase get() = food.basis == Food.Basis.Serving && food.servingG == null && baseGrams == null

    /** The whole amount. */
    val total: Amount get() {
        val given = grams?.takeIf { it > 0 }
        var out = Nutrients()
        var weight: Double? = null
        when (food.basis) {
            Food.Basis.Per100g -> if (given != null) {
                out = food.nutrients.scaled(given / 100 * quantity)
                weight = given * quantity
            }
            Food.Basis.Serving -> {
                val base = food.servingG ?: baseGrams
                val ratio = if (given != null && base != null) given / base else 1.0
                out = food.nutrients.scaled(ratio * quantity)
                weight = (given ?: food.servingG)?.times(quantity)
            }
        }
        if (food.isDrink && weight != null) {                   // grams of a drink are near enough ml; a UK unit is 10 ml of alcohol
            out = out.copy(alcoholUnits = abv?.takeIf { it > 0 }?.let { FoodNumber.round(weight * it / 1000, 2) })
        }
        return Amount(out, weight)
    }

    /** null without a weight, which per 100 g needs. The figures typed are for the whole amount on the card (nutrition.js, fdSaveNutrition). */
    fun correction(typed: Nutrients): FoodCorrection? {
        val weight = total.grams?.takeIf { it > 0 } ?: return null
        val p = per100(typed, weight)
        return FoodCorrection(food.name, food.brand, food.barcode, p.calories, p.protein, p.carbs, p.fat, p.fibre, p.satFat, p.salt, grams, food.imageUrl)
    }

    /** The card with those figures. */
    fun corrected(typed: Nutrients): Serving {
        val was = total
        val weight = was.grams?.takeIf { it > 0 } ?: return this
        return when (food.basis) {
            Food.Basis.Per100g -> copy(food = food.copy(nutrients = per100(typed, weight)))
            Food.Basis.Serving -> copy(
                food = food.copy(nutrients = typed.scaled(1 / quantity).copy(alcoholUnits = was.nutrients.alcoholUnits?.div(quantity)), servingG = weight / quantity),
                baseGrams = null,
            )
        }
    }

    companion object {
        fun of(food: Food) = Serving(
            food, food.servingG ?: if (food.basis == Food.Basis.Per100g) 100.0 else null, food.quantity, if (food.isDrink) food.startingABV else null,
        )

        /** What + logs, with no card to check: a strength that's only a guess is left out, and the server fills in what it knows of the drink. */
        fun quick(food: Food) = of(food).copy(abv = food.abv)

        /** Per 100 g to a decimal place, or two for salt, a few grams at most. */
        private fun per100(t: Nutrients, grams: Double): Nutrients {
            fun r(v: Double?, places: Int = 1) = v?.let { FoodNumber.round(it / grams * 100, places) }
            return Nutrients(r(t.calories), r(t.protein), r(t.carbs), r(t.fat), r(t.fibre), r(t.sugar), r(t.satFat), r(t.salt, 2))
        }
    }
}

/** POST /nutrition/api/log's body: a new entry with a client_id, or with an id the entry it replaces, every field of it. */
@Serializable
data class FoodLogBody(
    val id: Int? = null,
    @SerialName("client_id") val clientId: String? = null,
    val date: String,
    val name: String,
    val barcode: String? = null,
    val calories: Double? = null,
    val protein: Double? = null,
    val carbs: Double? = null,
    val fat: Double? = null,
    val fibre: Double? = null,
    val sugar: Double? = null,
    @SerialName("sat_fat") val satFat: Double? = null,
    val salt: Double? = null,
    @SerialName("alcohol_units") val alcoholUnits: Double? = null,
    val abv: Double? = null,
    @SerialName("serving_g") val servingG: Double? = null,
    val quantity: Double = 1.0,
    @SerialName("meal_type") val mealType: String,
    val source: String,
    val brand: String? = null,
    @SerialName("image_url") val imageUrl: String? = null,
    @SerialName("nutri_score_grade") val nutriScoreGrade: String? = null,
) {
    /** How the diary shows it until the server has it. */
    val entry get() = FoodEntry(
        id ?: 0, name, brand, calories, protein, carbs, fat, fibre, sugar, satFat, salt, alcoholUnits, servingG, quantity, barcode, mealType, source, imageUrl,
        nutriScoreGrade,
    )

    companion object {
        fun of(date: String, name: String, n: Nutrients, grams: Double?, quantity: Double = 1.0, meal: String, source: String) = FoodLogBody(
            date = date, name = name, calories = n.calories, protein = n.protein, carbs = n.carbs, fat = n.fat, fibre = n.fibre, sugar = n.sugar,
            satFat = n.satFat, salt = n.salt, alcoholUnits = n.alcoholUnits, servingG = grams, quantity = quantity, mealType = meal, source = source,
        )

        /** [serving] of its food for a meal. */
        fun of(serving: Serving, date: String, meal: String, source: String): FoodLogBody {
            val total = serving.total
            val food = serving.food
            return of(date, food.name, total.nutrients, total.grams, serving.quantity, meal, source).copy(
                barcode = food.barcode, brand = food.brand, imageUrl = food.imageUrl, nutriScoreGrade = food.nutriScoreGrade,
                abv = if (food.isDrink) serving.abv?.takeIf { it > 0 } else null,
            )
        }

        /** An entry just as it was, to put a deleted one back. */
        fun again(e: FoodEntry, date: String) =
            of(date, e.foodName, e.nutrients, e.servingG, e.quantity ?: 1.0, e.mealType ?: UNCATEGORISED, e.source ?: "manual")
                .copy(barcode = e.barcode, brand = e.brand, imageUrl = e.imageUrl, nutriScoreGrade = e.nutriScoreGrade)

        const val UNCATEGORISED = "uncategorised"
    }
}

/** GET /nutrition/api/saved-meals: foods logged together, under one name. */
@Serializable
data class SavedMeal(val id: Int, val name: String, val totalCal: Double? = null, val items: List<FoodEntry> = emptyList()) {
    companion object {
        val scales = listOf(0.5, 1.0, 1.5, 2.0)
    }
}

/** GET /nutrition/api/recent: a page of what's been logged for a meal, or with [fallback] of everything, nothing being logged for it yet. */
@Serializable
data class RecentFoods(val items: List<Food>, val hasMore: Boolean? = null, val fallback: Boolean? = null)

/** A photo to choose for a food (GET /nutrition/api/image-search). */
@Serializable
data class FoodPhoto(val url: String, val title: String? = null, val source: String? = null)

/** Create food and Edit food's fields, per 100 g. The form has no boxes for the fibre, saturated fat and salt: left out, the server keeps them. */
@Serializable
data class MyFood(
    val name: String, val brand: String? = null,
    @SerialName("kcal_per_100g") val kcal: Double,
    @SerialName("protein_per_100g") val protein: Double? = null,
    @SerialName("carbs_per_100g") val carbs: Double? = null,
    @SerialName("fat_per_100g") val fat: Double? = null,
    @SerialName("serving_g") val servingG: Double? = null,
    @SerialName("image_url") val imageUrl: String? = null,
)

/** POST /nutrition/api/food-nutrition's body: a food's figures put right, per 100 g. */
@Serializable
data class FoodCorrection(
    val name: String, val brand: String? = null, val barcode: String? = null,
    @SerialName("kcal_per_100g") val kcal: Double? = null,
    @SerialName("protein_per_100g") val protein: Double? = null,
    @SerialName("carbs_per_100g") val carbs: Double? = null,
    @SerialName("fat_per_100g") val fat: Double? = null,
    @SerialName("fibre_per_100g") val fibre: Double? = null,
    @SerialName("sat_fat_per_100g") val satFat: Double? = null,
    @SerialName("salt_per_100g") val salt: Double? = null,
    @SerialName("serving_g") val servingG: Double? = null,
    @SerialName("image_url") val imageUrl: String? = null,
)

/** Drink: what its boxes hold, and what's logged (nutrition.js, drRecalc and drLog). */
data class DrinkEntry(
    val name: String = "",
    val count: Double? = 1.0,
    /** Of each. */
    val ml: Double? = null,
    val abv: Double? = null,
    val kcal: Double? = null,
    /** The server's figure for the alcohol alone. */
    val kcalPerUnit: Double = 55.2,
) {
    private val many get() = maxOf(1.0, count ?: 1.0)
    val unitsEach get() = (ml ?: 0.0) * (abv ?: 0.0) / 1000

    /** The calories box, filled in again whenever the count, the size or the strength changes. */
    val kcalFromAlcohol: Double? get() = FoodNumber.round(unitsEach * kcalPerUnit, 0).takeIf { it > 0 }

    fun pick(preset: Today.Drink) =
        copy(name = preset.name.replace(Regex(""" \(.*\)"""), ""), ml = preset.ml, abv = preset.abv, count = 1.0).let { it.copy(kcal = it.kcalFromAlcohol) }

    /** "5.1 units (2.6 each)" */
    val summary: String? get() {
        val total = unitsEach * many
        if (total <= 0) return null
        return "${FoodNumber.text(FoodNumber.round(total, 1))} units" + if (many > 1) " (${FoodNumber.text(FoodNumber.round(unitsEach, 1))} each)" else ""
    }

    val canLog get() = (ml ?: 0.0) > 0 && (abv ?: 0.0) > 0

    fun body(date: String, meal: String): FoodLogBody? {
        if (!canLog || ml == null) return null
        val called = name.trim().ifEmpty { "Drink" }
        val n = Nutrients(calories = kcal?.times(many) ?: FoodNumber.round(unitsEach * kcalPerUnit * many, 0), protein = 0.0, fat = 0.0,
            alcoholUnits = FoodNumber.round(unitsEach * many, 2))
        return FoodLogBody.of(date, if (many > 1) "$called x${FoodNumber.text(many)}" else called, n, ml * many, meal = meal, source = "drink")
    }
}

/** The meal to start on by the time of day, as the Nutrition page guesses it (nutrition.js, guessMealType). */
object MealGuess {
    fun key(at: LocalTime = LocalTime.now()): String = when (at.hour) {
        in 0..9 -> "breakfast"
        in 10..13 -> "lunch"
        in 14..16 -> "snacks"
        in 17..20 -> "dinner"
        else -> "snacks"
    }
}

/** Numbers in the food boxes, typed with a point or a comma whatever the phone's region. */
object FoodNumber {
    fun parse(text: String): Double? {
        val t = text.trim().replace(',', '.')
        if (!Regex("""\d*\.?\d*""").matches(t)) return null
        return t.toDoubleOrNull()?.takeIf { it <= 100_000 }                     // the most the server takes
    }

    /** "2.2" for 2.25, as the iPhone and the web write it: an exact half goes to the even digit. */
    fun text(v: Double, places: Int = 1): String =
        BigDecimal.valueOf(v).setScale(places, RoundingMode.HALF_EVEN).stripTrailingZeros().let { if (it.signum() == 0) "0" else it.toPlainString() }

    fun whole(v: Double): String = Units.whole(v)

    /** As JavaScript's Math.round does at that many places. */
    fun round(v: Double, places: Int): Double {
        var p = 1.0
        repeat(places) { p *= 10 }
        return floor(v * p + 0.5) / p
    }
}

/** What a person types into a barcode box, with only its letters and digits. */
fun barcodeDigits(text: String): String = text.filter { it in '0'..'9' || it in 'a'..'z' || it in 'A'..'Z' }

/** The diary's days, as the server writes them ("2026-12-24"): calendar days with no time zone. */
object DiaryDay {
    fun move(day: String, by: Long): String = runCatching { LocalDate.parse(day).plusDays(by).toString() }.getOrDefault(day)

    /** "Today", "Yesterday" or "22 Dec", as the Nutrition page names a day (nutrition.js, fmtDateLabel). */
    fun label(day: String, today: String): String = when (day) {
        today -> "Today"
        move(today, -1) -> "Yesterday"
        else -> runCatching { LocalDate.parse(day).format(DateTimeFormatter.ofPattern("d MMM", Locale.UK)) }.getOrDefault(day)
    }
}

/** What the photo search starts on: the brand and the name, with no size or note in brackets (FoodPhotoSheet.terms). */
fun photoTerms(food: Food): String {
    val name = food.name.replace(Regex("""\(.*?\)"""), "")
        .replace(Regex("""\b\d+(\.\d+)?\s*(x\s*\d+\s*)?(kg|g|ml|l)\b""", RegexOption.IGNORE_CASE), "")
        .split(Regex("""\s+""")).filter { it.isNotEmpty() }.joinToString(" ")
    val brand = food.brand
    return if (brand.isNullOrEmpty() || name.contains(brand, ignoreCase = true)) name else "$brand $name"
}
