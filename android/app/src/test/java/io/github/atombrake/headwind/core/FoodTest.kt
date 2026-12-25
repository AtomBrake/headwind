package io.github.atombrake.headwind.core

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalTime

/** The cases of FoodTests and FoodCardTests in FoodTests.swift: the amounts that the card works out are those of the Nutrition page (nutrition.js). */
class FoodTest {
    private fun food(json: String): Food = FoodDiary.decode(json.encodeToByteArray())
    private val weetabix = """{"barcode": "5010029000023", "brand": "Weetabix", "name": "Original", "kcal_per_100g": 362, "protein_per_100g": 12, "carbs_per_100g": "69", "fat_per_100g": 2, "fibre_per_100g": 10, "sat_fat_per_100g": 0.6, "salt_per_100g": 0.28, "sugars_per_100g": 4.2, "serving_g": 37.5, "image_url": "https://images.openfoodfacts.org/x.jpg", "nutri_score_grade": "a", "nutri_score_label": "Excellent", "verified": false, "tags": [{"color": "fibre", "label": "High Fibre"}]}"""
    private val beer = """{"name": "Guinness", "barcode": "5000213000000", "kcal_per_100g": 35, "serving_g": 440, "alcoholic": true, "abv": null, "abv_guess": 4.2}"""
    private val day = "2026-12-24"

    @Test fun aProductHasItsFiguresPer100g() {
        val f = food(weetabix)
        assertEquals(Food.Basis.Per100g, f.basis)
        assertEquals(listOf("Original", "Weetabix", 37.5), listOf(f.name, f.brand, f.servingG))
        assertEquals("text, as Open Food Facts sometimes has it", 69.0, f.nutrients.carbs!!, 0.0)
        assertTrue(f.nutrients.sugar == 4.2 && f.nutrients.satFat == 0.6 && f.imageUrl != null && f.tags.first().label == "High Fibre")
        assertEquals("38g · 136 kcal", f.meta)
        val total = Serving.of(f).copy(grams = 50.0, quantity = 2.0).total
        assertTrue(total.nutrients.calories == 362.0 && total.grams == 100.0)
    }

    @Test fun aProductWithNoServingStartsAt100g() =
        assertEquals(370.0, Serving.of(food("""{"name": "Oats", "kcal_per_100g": 370, "serving_g": null}""")).total.nutrients.calories!!, 0.0)

    @Test fun aRecentFoodOfTwoServingsIsLoggedAsItWas() {
        // The diary keeps totals: 2 × 50 g came to 200 kcal
        val f = food("""{"foodName": "Toast", "calories": 200, "protein": 8, "servingG": 100, "quantity": 2, "mealType": "breakfast"}""")
        assertTrue(f.basis == Food.Basis.Serving && f.servingG == 50.0 && f.nutrients.calories == 100.0)
        val total = Serving.quick(f).total
        assertTrue(total.nutrients.calories == 200.0 && total.grams == 100.0)
        assertEquals("100g · 200 kcal", f.meta)
    }

    @Test fun anEntrySavedUnchangedStaysTheSame() = listOf(0.5, 1.0, 2.0, 3.0).forEach { quantity ->
        val e = FoodEntry(1, "Rice", calories = 277.0, protein = 6.1, servingG = 205.5, quantity = quantity, mealType = "dinner")
        val body = FoodLogBody.of(Serving.of(Food.of(e)), day, "dinner", "manual")
        assertEquals(277.0, body.calories!!, 1e-9)
        assertEquals(6.1, body.protein!!, 1e-9)
        assertEquals(205.5, body.servingG!!, 1e-9)
        assertEquals(quantity, body.quantity, 0.0)
    }

    @Test fun theFirstWeightOfAnEntryWithoutOneScalesNothing() {
        var s = Serving.of(Food.of(FoodEntry(1, "Pie", calories = 400.0)))
        assertTrue(s.needsBase && s.total.grams == null && s.total.nutrients.calories == 400.0)
        s = s.copy(grams = 250.0)
        assertTrue(s.total.nutrients.calories == 400.0 && s.total.grams == 250.0)
        s = s.copy(baseGrams = 250.0, grams = 125.0)
        assertTrue(!s.needsBase && s.total.nutrients.calories == 200.0)
    }

    @Test fun aDrinksUnitsComeFromItsStrength() {
        val f = food(beer)
        assertTrue(f.isDrink && f.startingABV == 4.2)
        assertEquals("440 ml at 4.2%", 1.85, Serving.of(f).total.nutrients.alcoholUnits!!, 0.0)
        assertNull(Serving.of(f).copy(abv = null).total.nutrients.alcoholUnits)
        // + logs no units from a strength nobody has checked
        val quick = FoodLogBody.of(Serving.quick(f), day, "dinner", "barcode")
        assertTrue(quick.alcoholUnits == null && quick.abv == null)
        assertEquals(4.5, Food.of(FoodEntry(1, "Pint", calories = 220.0, alcoholUnits = 2.56, servingG = 568.0)).startingABV!!, 0.0)
        assertEquals(2.5, Serving.of(Food.of(FoodEntry(1, "Pint", calories = 220.0, alcoholUnits = 2.5))).total.nutrients.alcoholUnits!!, 0.0)
    }

    @Test fun theBodyIsWhatTheServerReads() {
        val body = FoodLogBody.of(Serving.of(food(weetabix)), day, "breakfast", "barcode")
        val json = FoodDiary.json.encodeToJsonElement(FoodLogBody.serializer(), body) as JsonObject
        assertEquals("37.5", json["serving_g"]!!.jsonPrimitive.content)
        assertEquals("breakfast", json["meal_type"]!!.jsonPrimitive.content)
        assertEquals("a", json["nutri_score_grade"]!!.jsonPrimitive.content)
        assertEquals("1.0", json["quantity"]!!.jsonPrimitive.content)
        assertTrue("sat_fat" in json && "alcohol_units" !in json && "id" !in json && "client_id" !in json)
    }

    @Test fun theLineUnderAnEntry() {
        val e = FoodEntry(1, "Beer", calories = 300.0, protein = 7.0, carbs = 40.0, fat = 0.0, alcoholUnits = 2.25, servingG = 60.0, quantity = 2.0, source = "photo_ai")
        assertEquals("60g · ×2 · P7g · C40g · 2.2 units · ≈ AI estimate", e.meta)
    }

    @Test fun numbersWithAPointOrAComma() {
        assertTrue(FoodNumber.parse("37,5") == 37.5 && FoodNumber.parse(" 40 ") == 40.0)
        listOf("", "-3", "nan", "1e9", "100001", ".", "1f", "0x10").forEach { assertNull(it, FoodNumber.parse(it)) }
        assertEquals(listOf("0", "100", "0.5", "2.28"), listOf(FoodNumber.text(0.0), FoodNumber.text(100.0), FoodNumber.text(0.5), FoodNumber.text(2.275, 2)))
    }

    @Test fun theMealByTheTimeOfDay() = assertEquals(
        listOf("breakfast", "breakfast", "lunch", "lunch", "snacks", "snacks", "dinner", "dinner", "snacks"),
        listOf(0, 9, 10, 13, 14, 16, 17, 20, 21).map { MealGuess.key(LocalTime.of(it, 0)) },
    )

    @Test fun whatEachServerCanDo() {
        assertTrue(PingInfo(api = 19).canLogFood && PingInfo(api = 20, featuresOff = listOf("gear")).canLogFood)
        assertFalse(PingInfo(api = 18).canLogFood || PingInfo().canLogFood || PingInfo(api = 19, featuresOff = listOf("nutrition")).canLogFood)
        assertTrue(PingInfo(api = 24).hasWholeDiary)
        assertFalse(PingInfo(api = 23).hasWholeDiary || PingInfo(api = 24, featuresOff = listOf("nutrition")).hasWholeDiary)
    }

    @Test fun aBarcodeIsOnlyLettersAndDigits() = assertEquals("5010029000023", barcodeDigits(" 5010-0290/00023 "))

    @Test fun correctedFiguresAreSavedPer100g() {
        val s = Serving.of(food(weetabix)).copy(quantity = 2.0)                             // 2 × 37.5 g
        val typed = Nutrients(270.0, 9.0, 51.0, 1.5, 7.5, 3.2, null, 0.21)
        assertEquals(
            FoodCorrection("Original", "Weetabix", "5010029000023", 360.0, 12.0, 68.0, 2.0, 10.0, null, 0.28, 37.5, "https://images.openfoodfacts.org/x.jpg"),
            s.correction(typed),
        )
        val after = s.corrected(typed)
        assertTrue(after.total.nutrients.calories == 270.0 && after.total.grams == 75.0 && after.food.nutrients.sugar == 4.3)
    }

    @Test fun correctingAnEntryKeepsWhatWasTyped() {
        val s = Serving.of(Food.of(FoodEntry(1, "Rice", calories = 277.0, protein = 6.0, servingG = 200.0, quantity = 2.0))).copy(grams = 150.0)
            .corrected(Nutrients(calories = 390.0, protein = 8.0))                          // each, now 300 g in all
        assertTrue(s.total.nutrients.calories == 390.0 && s.total.nutrients.protein == 8.0 && s.total.grams == 300.0 && s.food.servingG == 150.0)
        assertNull(Serving.of(Food.of(FoodEntry(1, "Pie", calories = 400.0))).correction(Nutrients(calories = 500.0)))
    }

    @Test fun aDrinksPresetFillsItInAndLogsItsUnits() {
        var d = DrinkEntry()
        assertTrue(!d.canLog && d.summary == null && d.body(day, "dinner") == null)
        d = d.pick(Today.Drink("Medium wine (175 ml)", 175.0, 13.0))
        assertEquals(listOf("Medium wine", 126.0, "2.3 units"), listOf(d.name, d.kcal, d.summary))
        d = d.copy(count = 2.0)
        assertEquals("4.6 units (2.3 each)", d.summary)
        val b = d.body("2026-12-23", "dinner")!!
        assertTrue(b.toString(), b.name == "Medium wine x2" && b.calories == 252.0 && b.servingG == 350.0 && b.quantity == 1.0 && b.alcoholUnits == 4.55 && b.source == "drink")
        assertTrue(b.date == "2026-12-23" && b.protein == 0.0 && b.fat == 0.0 && b.carbs == null)
        d = d.copy(kcal = null)                                                             // an emptied box: from the alcohol, for them all
        assertEquals(251.0, d.body(day, "dinner")!!.calories!!, 0.0)
        assertEquals("Drink", d.copy(name = " ", count = 1.0).body(day, "dinner")!!.name)
    }

    @Test fun thePhotoSearchStartsOnTheBrandAndTheName() {
        fun terms(name: String, brand: String) = photoTerms(food("""{"name": "$name", "brand": "$brand", "kcal_per_100g": 1}"""))
        assertEquals("Heinz Baked Beans", terms("Baked Beans (no sugar) 4 x 415g", "Heinz"))
        assertEquals("Heinz Beans", terms("Heinz Beans 415 g", "Heinz"))
        assertEquals("Milk", terms("Milk 2L", ""))
    }

    @Test fun daysAreNamedAsOnTheWeb() {
        assertEquals(listOf("2026-03-28", "2026-10-26", "2026-12-31"), listOf(DiaryDay.move("2026-03-29", -1), DiaryDay.move("2026-10-25", 1), DiaryDay.move("2027-01-01", -1)))
        assertEquals(listOf("Today", "Yesterday", "22 Dec"), listOf(day, "2026-12-23", "2026-12-22").map { DiaryDay.label(it, day) })
    }

    @Test fun aFoodOfYourOwnKnowsItsRow() {
        assertEquals(12, food("""{"id": 12, "name": "Flapjack", "kcal_per_100g": 450}""").id)
        val sent = FoodDiary.json.encodeToString(MyFood("Flapjack", kcal = 450.0))
        assertEquals("left out, so the server keeps the rest", """{"name":"Flapjack","kcal_per_100g":450.0}""", sent)
    }

    @Test fun theIPhonesTodayHasItsFoods() {
        val today: Today = FoodDiary.decode(javaClass.getResource("/today.json")!!.readBytes())
        assertNotNull(today.entries)
        assertTrue(today.recent.orEmpty().all { it.name.isNotEmpty() })
    }
}
