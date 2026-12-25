package io.github.atombrake.headwind.core

import io.github.atombrake.headwind.core.MealReview.Figure
import io.github.atombrake.headwind.core.MealReview.Save
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.double
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.time.Instant
import java.time.ZoneOffset

/** What POST /nutrition/api/estimate-meal answers for a pub dinner. The figures expected of it are the web page's own, as in the iPhone's MealEstimateTests. */
private const val PUB = """
{"name": "Pub dinner", "confidence": "low", "assumptions": "A large plate.", "calories_low": 800, "calories_high": 1200, "image_url": "local:a.jpg",
 "totals": {"calories": 700, "drink_ml": 480}, "items": [
  {"name": "Fish", "kind": "food", "portion": "~150 g", "calories": 455, "protein": 22.5, "carbs": 31.3, "fat": 25.1, "fibre": 1.7, "sugar": 0.8,
   "sat_fat": null, "salt": 1.25, "ml": null, "abv": null, "grams": 150, "alcohol_units": null},
  {"name": "Bitter", "kind": "alcohol", "portion": "568 ml", "calories": 182, "protein": 1.7, "carbs": 13.1, "fat": 0, "fibre": 0, "sugar": null,
   "sat_fat": null, "salt": null, "ml": 568, "abv": 4.2, "grams": 568, "alcohol_units": 2.39},
  {"name": "Tap water", "kind": "water", "portion": "330 ml", "calories": 0, "protein": 0, "carbs": 0, "fat": 0, "fibre": 0, "sugar": null,
   "sat_fat": null, "salt": null, "ml": 330, "abv": null, "grams": 330, "alcohol_units": null},
  {"name": "Orange juice", "kind": "drink", "portion": "a small glass", "calories": 63, "protein": 1.1, "carbs": 14.6, "fat": 0.2, "fibre": 0.3,
   "sugar": 12.4, "sat_fat": null, "salt": 0.02, "ml": 150, "abv": null, "grams": 150, "alcohol_units": null}]}
"""

private fun review(json: String = PUB, fromPhotos: Boolean = true, countWater: Boolean = true) =
    MealReview.of(FoodDiary.decode(json.encodeToByteArray()), fromPhotos, countWater)

class MealReviewTest {
    private fun MealReview.first() = entries("", "").first()

    @Test fun oneEntryAsTheWebLogsIt() {
        val r = review()
        assertEquals("Log · 700 kcal + 480 ml water", r.logLabel)
        assertTrue(r.range, r.range.startsWith("The probable range is 800–1,200 kcal"))
        assertEquals(listOf("~150 g · P 22.5 · C 31.3 · F 25.1 g", "568 ml · P 1.7 · C 13.1 · F 0 g · 🍺 2.4 units (4.2%)", "💧 330 ml",
            "a small glass · P 1.1 · C 14.6 · F 0.2 g · 💧 150 ml"), r.items.map(r::meta))
        val e = r.entries("2026-12-24", "dinner").single()
        assertEquals(listOf("Pub dinner", "photo_ai", "dinner", "local:a.jpg"), listOf(e.name, e.source, e.mealType, e.imageUrl))
        // The counted tap water isn't in the weight
        assertEquals(listOf(700.0, 25.3, 59.0, 25.3, 2.0, 13.2, null, 1.27, 2.39, 868.0),
            listOf(e.calories, e.protein, e.carbs, e.fat, e.fibre, e.sugar, e.satFat, e.salt, e.alcoholUnits, e.servingG))
    }

    @Test fun aPortionScalesEverything() {
        val r = review().copy(scale = 0.75)
        assertEquals(listOf("Log · 525 kcal + 360 ml water", 1.8, "💧 248 ml"), listOf(r.logLabel, r.units, r.meta(r.items[2])))
        val e = r.first()
        assertEquals(listOf(525.0, 19.0, 44.3, 0.95, 1.79, 651.0), listOf(e.calories, e.protein, e.carbs, e.salt, e.alcoholUnits, e.servingG))
    }

    @Test fun aNewKcalTakesItsMacrosAlongButNotItsVolumeOrUnits() {
        var r = review().copy(scale = 0.75)
        for (typed in listOf(3.0, 30.0, 0.0, 300.0)) r = r.withKcal(typed, 0)                    // as the keys are pressed, a 0 among them
        r = r.withKcal(null, 0)                                                                  // an emptied box changes nothing yet
        assertEquals("~150 g · P 14.8 · C 20.6 · F 16.5 g", r.meta(r.items[0]))
        r = r.withKcal(300.0, 1)
        assertTrue(r.units == 1.8 && r.items[1].ml == 568.0)
    }

    @Test fun aTotalTypedOverIsLoggedAndScaled() {
        var r = review().copy(scale = 0.75).withTotal(Figure.Protein, 30.0)
        assertEquals(30.0, r.first().protein!!, 0.0)
        r = r.copy(scale = 1.5)
        assertEquals(60.0, r.first().protein!!, 0.0)
        assertEquals(40.0, r.totals.protein!!, 0.0001)
        r = r.withTotal(Figure.Sugar, null).withTotal(Figure.Fat, null)
        assertTrue(r.totals.sugar == null && r.totals.fat == 0.0)                               // unknown, and none
        assertNull(r.withKcal(100.0, 0).typedTotals)
    }

    @Test fun eachItemOnItsOwn() {
        val r = review().copy(scale = 1.5).splitUp(true).renamed(1, "  ")
        val e = r.entries("", "")
        assertTrue(r.logLabel, r.logLabel.startsWith("Log 3 items · ") && r.count == "3 entries" && !r.isNamed)
        assertEquals(listOf("Fish", "Item", "Orange juice"), e.map { it.name })
        assertEquals(listOf(683.0, 273.0, 95.0), e.map { it.calories })
        assertEquals(listOf(225.0, 852.0, 225.0), e.map { it.servingG })
        assertEquals(listOf(null, 3.59, null), e.map { it.alcoholUnits })
        assertEquals(listOf(1.2, null, 18.6), e.map { it.sugar })
        assertNull(r.withTotal(Figure.Protein, 99.0).typedTotals)
    }

    @Test fun waterNotCountedIsAnEntryLikeTheRest() {
        val r = review().countingWater(false)
        assertTrue(r.logLabel == "Log · 700 kcal" && r.waterMl == 0.0 && r.drinkMl == 480.0 && r.first().servingG == 1198.0)
        assertEquals(4, r.splitUp(true).entries("", "").size)
    }

    @Test fun onlyWaterIsNoEntryAtAll() {
        val r = review("""{"name": "Water", "items": [{"name": "Water", "kind": "water", "portion": "500 ml", "calories": 0, "ml": 500, "grams": 500}]}""", fromPhotos = false)
        assertTrue(r.logLabel == "Add 500 ml water" && r.entries("", "").isEmpty() && r.waterMl == 500.0 && !r.needsName && r.source == "text_ai")
    }

    @Test fun removingItemsEndsWithOneEntry() {
        var r = review().splitUp(true)
        repeat(5) { r = r.without(r.items[0].id) }
        assertTrue(r.items.map { it.name } == listOf("Orange juice") && !r.split && r.logLabel == "Log · 63 kcal + 150 ml water")
    }

    @Test fun whatCanBeSavedIsWhatIsLogged() {
        var r = review()
        assertEquals(listOf(Save.No, Save.GoTo, Save.Food), r.saveChoices)
        r = r.copy(save = Save.Food).splitUp(true)
        assertTrue(r.saveChoices == listOf(Save.No, Save.Meal) && r.save == Save.No)
        r = r.splitUp(false).let { it.copy(items = it.items.map { i -> if (i.id == 0) i.copy(grams = null) else i }) }
        assertTrue(r.saveChoices == listOf(Save.No, Save.GoTo) && r.saveNote.startsWith("My Foods needs a weight"))
    }

    @Test fun aSingleEntryNeedsAName() {
        val r = review().copy(name = " ")
        assertTrue(r.needsName && !r.splitUp(true).needsName)
    }

    @Test fun onlyAServerThatCanLogItOnceOffersIt() {
        assertTrue(PingInfo(api = 22).canEstimateMeal)
        assertFalse(PingInfo(api = 19).canEstimateMeal || PingInfo(api = 22, featuresOff = listOf("nutrition")).canEstimateMeal)
    }

    @Test fun whyThereIsNoEstimate() {
        assertEquals("An estimate needs a connection to your Headwind, and there is no connection now. The app keeps your photos and note here, thus you can try again.",
            MealReview.why(FakeServer.offline))
        assertTrue(MealReview.why(FakeServer.timeout).startsWith("The estimate took too long."))
        assertTrue(MealReview.why(AppError.Server(502, "AI request failed: no credit")).contains("AI request failed: no credit"))
    }
}

class MealLoggingTest {
    @get:Rule val temp = TemporaryFolder()
    private val server = FakeServer()
    private val folder by lazy { File(temp.root, "meal") }

    private suspend fun TestScope.opened(reply: (FoodCall) -> String? = { null }) =
        FoodDiary(folder, this, { Instant.parse("2026-12-24T12:00:00Z") }, { ZoneOffset.UTC }) { call -> reply(call)?.encodeToByteArray() ?: server.answer(call) }
            .also { it.use("https://bike.example.com"); it.refresh() }

    private val FoodDiary.names get() = rows.map { it.entry.foodName }

    @Test fun aMealWhoseReplyWasLostIsLoggedOnceWaterAndAll() = runTest {
        val d = opened()
        server.after += FakeServer.timeout
        d.log(review().splitUp(true), "lunch", d.day)
        assertTrue(d.names == listOf("Fish", "Bitter", "Orange juice") && d.today?.waterMl == 480.0 && d.today?.eaten?.calories == 700.0)
        assertTrue(d.lastWater == null && d.rows.all { it.waiting && it.ref == null })
        d.refresh()
        d.refresh()
        assertTrue(server.names == listOf("Fish", "Bitter", "Orange juice") && server.water.map { it.ml } == listOf(480.0) && d.ops.isEmpty() && d.rows.size == 3)
        assertTrue(d.today?.waterMl == 480.0 && d.lastWater?.ml == 480.0)
    }

    @Test fun loggedOfflineItWaitsThroughARestart() = runTest {
        val d = opened()
        server.down = true
        d.log(review(), "lunch", d.day)
        d.refresh()
        val later = opened()
        assertTrue(later.names == listOf("Pub dinner") && later.waitingCount == 1)
        server.down = false
        later.refresh()
        assertTrue(server.names == listOf("Pub dinner") && server.water.size == 1 && later.waitingCount == 0)
    }

    @Test fun oneEntryCanBeChangedWhileItWaits() = runTest {
        val d = opened()
        server.after += FakeServer.timeout
        d.log(review(countWater = false), "lunch", d.day)
        d.refresh()
        d.change(d.rows.first().ref!!, FoodLogBody.of(d.day, "Pub lunch", Nutrients(calories = 600.0), null, meal = "lunch", source = "manual"))
        d.refresh()
        assertTrue(server.names == listOf("Pub lunch") && d.names == listOf("Pub lunch"))
    }

    @Test fun notSavedForNextTimeIsSaid() = runTest {
        val d = opened { if (it.path.endsWith("/favourites")) throw AppError.Server(500, null) else null }
        d.log(review().copy(save = Save.GoTo), "lunch", d.day)
        d.refresh()
        advanceUntilIdle()
        assertEquals("Headwind logged it, but could not save it for the next time.", d.problem)
        assertEquals(listOf("Pub dinner"), server.names)
    }

    @Test fun savedAsTheWebSavesIt() = runTest {
        val d = opened()
        fun call(r: MealReview) = d.saveCall(r, r.entries("", ""))
        fun JsonObject.number(key: String) = getValue(key).jsonPrimitive.double
        fun JsonObject.words(key: String) = getValue(key).jsonPrimitive.contentOrNull

        var r = review().copy(scale = 0.75).withKcal(300.0, 0).copy(scale = 1.5, name = "Dinner out").splitUp(true).copy(save = Save.Meal)
        var sent = call(r)!!
        val items = (sent.body!!.getValue("items") as JsonArray).jsonArray.map { it.jsonObject }
        assertTrue(sent.path == "/nutrition/api/saved-meals" && sent.body!!.words("name") == "Dinner out")
        assertEquals(listOf("Fish", "Bitter", "Orange juice"), items.map { it.words("foodName") })
        assertEquals(1.65, items[0].number("salt"), 0.0)

        r = r.without(1).splitUp(false).copy(save = Save.Food)
        sent = call(r)!!
        assertEquals("/nutrition/api/my-foods", sent.path)
        assertEquals(listOf(154.4, 7.0, 0.37, 450.0), listOf("kcal_per_100g", "protein_per_100g", "salt_per_100g", "serving_g").map { sent.body!!.number(it) })
        assertFalse("sat_fat_per_100g" in sent.body!!)

        sent = call(r.copy(save = Save.GoTo))!!
        assertEquals("/nutrition/api/favourites", sent.path)
        assertEquals(listOf(695.0, 450.0), listOf("calories", "servingG").map { sent.body!!.number(it) })
        assertEquals(listOf("Dinner out", "local:a.jpg"), listOf("foodName", "imageUrl").map { sent.body!!.words(it) })
        assertNull(call(r.copy(save = Save.No)))
    }

    @Test fun thePhotosAndTheNoteGoTogether() = runTest {
        var asked: FoodCall? = null
        val d = opened { if (it.path.endsWith("/estimate-meal")) { asked = it; PUB } else null }
        val e = d.estimate(listOf("one".encodeToByteArray(), "two".encodeToByteArray()), "half left\nno “sauce”")
        assertTrue(e.items.size == 4 && e.imageUrl == "local:a.jpg" && asked!!.timeoutS == 300L && asked!!.method == "POST")
        assertEquals(listOf("one", "two"), asked!!.photos!!.map { it.decodeToString() })
        assertEquals("half left\nno “sauce”", asked!!.body!!.getValue("hint").jsonPrimitive.content)
    }

    @Test fun theDraftIsKeptUntilItsCleared() {
        val draft = MealDraft(folder)
        assertTrue(draft.isEmpty && draft.keptFrom == null && !folder.exists())
        for (n in 1..5) draft.add("$n".encodeToByteArray())
        draft.write("x".repeat(700))
        assertTrue(draft.photos.size == 4 && draft.note.length == 600 && draft.room == 0)
        draft.remove(draft.photos[1].id)

        val again = MealDraft(folder)
        assertEquals(listOf("1", "3", "4"), again.photos.map { it.jpeg.decodeToString() })
        assertTrue(again.note == draft.note && again.keptFrom != null)
        again.clear()
        assertTrue(MealDraft(folder).isEmpty && !folder.exists())
    }

    @Test fun unpairingForgetsTheDraftAndOpeningTheAppDoesNot() = runTest {
        opened().mealDraft.write("a pint of squash")
        val d = opened()
        assertEquals("a pint of squash", d.mealDraft.note)
        d.use(null)
        assertTrue(d.mealDraft.isEmpty)
    }
}
