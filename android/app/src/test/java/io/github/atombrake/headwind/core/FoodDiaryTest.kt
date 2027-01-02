package io.github.atombrake.headwind.core

import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runTest
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.File
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.time.Instant
import java.time.ZoneOffset
import java.time.temporal.ChronoUnit

/** A Headwind small enough to read: it keeps the diary, and the client ids it has seen as routes/nutrition.py does. */
internal class FakeServer {
    class Row(val id: Int, var body: JsonObject) {
        fun text(key: String) = (body[key] as? JsonPrimitive)?.contentOrNull
        val calories get() = body["calories"]?.jsonPrimitive?.doubleOrNull
    }
    class Water(val id: Int, val ml: Double, val date: String?)

    val rows = mutableListOf<Row>()
    val water = mutableListOf<Water>()
    val seen = mutableMapOf<String, Int>()
    var date = "2026-12-24"
    val calls = mutableListOf<String>()

    /** What happens to the next calls: a failure before the server has it, or after (its reply lost). */
    var before = mutableListOf<AppError?>()
    var after = mutableListOf<AppError?>()
    var down = false

    /** From before api 24: ?date= is ignored. */
    var old = false
    private var next = 1

    fun answer(call: FoodCall): ByteArray {
        calls += "${call.method} ${call.path}" + (call.query["date"]?.let { "?date=$it" } ?: "")
        if (down) throw offline
        if (call.path != "today") before.removeFirstOrNull()?.let { throw it }
        val reply = handle(call)
        if (call.path != "today") after.removeFirstOrNull()?.let { throw it }
        return reply.encodeToByteArray()
    }

    private fun handle(call: FoodCall): String {
        val body = call.body ?: JsonObject(emptyMap())
        fun text(key: String) = (body[key] as? JsonPrimitive)?.contentOrNull
        val tail = call.path.substringAfterLast('/').toIntOrNull()
        if (call.path == "today") return today(if (old) null else call.query["date"])
        if (call.method == "DELETE") {
            rows.removeAll { "/log/" in call.path && it.id == tail }
            water.removeAll { "/water/" in call.path && it.id == tail }
            return """{"ok": true}"""
        }
        body["id"]?.jsonPrimitive?.intOrNull?.let { id ->
            rows.firstOrNull { it.id == id }?.body = body
            return """{"ok": true, "id": $id}"""
        }
        val cid = text("client_id").orEmpty()
        seen[cid]?.let { return """{"ok": true, "id": $it, "duplicate": true}""" }
        val id = next
        text("from_date")?.let { from ->                                                                  // copy-day
            val found = rows.filter { it.text("date") == from && (text("meal_type") == null || it.text("meal_type") == text("meal_type")) }
            if (found.isEmpty()) return """{"ok": true, "count": 0}"""
            seen[cid] = id
            found.forEach { rows += Row(next++, JsonObject(it.body + ("date" to body.getValue("to_date")))) }
            return """{"ok": true, "id": $id, "count": ${found.size}}"""
        }
        (body["items"] as? JsonArray)?.takeIf { call.path.endsWith("log-batch") }?.let { items ->         // entries and water together
            seen[cid] = if (items.isEmpty()) 0 else id
            items.forEach { rows += Row(next++, JsonObject(it.jsonObject + ("date" to body.getValue("date")))) }
            body["water_ml"]?.jsonPrimitive?.doubleOrNull?.let { water += Water(next++, it, text("date")) }
            return """{"ok": true, "id": ${if (items.isEmpty()) "null" else "$id"}}"""
        }
        next++
        seen[cid] = id
        if (call.path.endsWith("/water")) water += Water(id, body.getValue("ml").jsonPrimitive.doubleOrNull ?: 0.0, text("date"))
        else rows += Row(id, body)
        return """{"ok": true, "id": $id}"""
    }

    private fun today(day: String?): String {
        val date = day ?: date
        val water = water.filter { it.date == date }
        val entries = rows.filter { it.text("date") == date }
        return buildJsonObject {
            put("date", date)
            put("entries", JsonArray(entries.map { r -> buildJsonObject {
                put("id", r.id); put("foodName", r.text("name") ?: "meal"); put("calories", r.calories ?: 0.0); put("mealType", r.text("meal_type") ?: ""); put("quantity", 1)
            } }))
            put("water_ml", water.sumOf { it.ml })
            put("eaten", buildJsonObject { put("calories", entries.sumOf { it.calories ?: 0.0 }) })
            put("goals", buildJsonObject { put("cal", 2000); put("protein", 100) })
            put("meals", JsonArray(listOf(buildJsonObject { put("key", "lunch"); put("label", "Lunch") })))
            put("last_water", water.lastOrNull()?.let { w -> buildJsonObject { put("id", w.id); put("ml", w.ml) } } ?: JsonNull)
        }.toString()
    }

    val names get() = rows.mapNotNull { it.text("name") }
    fun names(on: String) = rows.filter { it.text("date") == on }.mapNotNull { it.text("name") }

    companion object {
        val offline get() = AppError.Network(UnknownHostException("test"))
        val timeout get() = AppError.Network(SocketTimeoutException("test"))
    }
}

/** The cases of FoodDiaryTests in FoodTests.swift. */
class FoodDiaryTest {
    @get:Rule val temp = TemporaryFolder()
    private val server = FakeServer()
    private lateinit var folder: File
    private val home = "https://bike.example.com"
    private val yesterday = "2026-12-23"
    private val christmasEve = "2026-12-24"

    @Before fun makeFolder() { folder = File(temp.root, "food diary") }

    /** 24 December 2026 at noon, and [days] later. */
    private fun noon(days: Long = 0): Instant = Instant.parse("2026-12-24T12:00:00Z").plus(days, ChronoUnit.DAYS)

    private fun TestScope.diary(at: () -> Instant = { noon() }, canSend: Boolean = true, canPickDay: Boolean = true, transport: suspend (FoodCall) -> ByteArray = { server.answer(it) }) =
        FoodDiary(folder, this, at, { ZoneOffset.UTC }, { canSend }, { canPickDay }, transport)

    /** Paired and loaded. */
    private suspend fun TestScope.opened(days: Long = 0, canSend: Boolean = true, canPickDay: Boolean = true) =
        diary({ noon(days) }, canSend, canPickDay).also { it.use(home); it.refresh() }

    private fun body(name: String, kcal: Double = 100.0, on: String = christmasEve) = FoodLogBody.of(on, name, Nutrients(calories = kcal), null, meal = "lunch", source = "manual")
    private val FoodDiary.names get() = rows.map { it.entry.foodName }
    private val FoodDiary.calories get() = rows.map { it.entry.calories }
    private val lunch = Today.Meal("lunch", "Lunch")

    @Test fun whatIsLoggedShowsAtOnceAndReachesTheServer() = runTest {
        val d = opened()
        d.log(body("Soup", 250.0))
        assertTrue(d.names == listOf("Soup") && d.rows[0].waiting)
        assertTrue(d.today?.eaten?.calories == 250.0 && d.today?.remaining?.calories == 1750.0)
        d.refresh()
        assertTrue(server.names == listOf("Soup") && d.ops.isEmpty() && d.rows.size == 1 && !d.rows[0].waiting)
    }

    @Test fun anEntryWhoseReplyWasLostIsLoggedOnce() = runTest {
        val d = opened()
        server.after += FakeServer.timeout
        d.log(body("Soup"))
        d.refresh()
        assertEquals(listOf("Soup"), server.names)
        d.refresh()
        assertTrue(server.names == listOf("Soup") && d.ops.isEmpty() && d.rows.size == 1)
    }

    @Test fun offlineEntriesWaitThroughARestartAndGoOnce() = runTest {
        val d = opened()
        server.down = true
        d.log(body("Soup"))
        d.addWater(250.0)
        d.refresh()
        assertTrue(d.offline && d.waitingCount == 2 && d.today?.waterMl == 250.0)

        val later = opened()                                                  // the app was closed and opened again, still offline
        assertTrue(later.names == listOf("Soup") && later.today?.waterMl == 250.0)
        server.down = false
        later.refresh()
        later.refresh()
        assertTrue(server.names == listOf("Soup") && server.water.size == 1 && later.waitingCount == 0 && !later.offline)
    }

    @Test fun killedAfterSendingItIsStillLoggedOnce() = runTest {
        val d = opened()
        server.after += FakeServer.timeout
        d.log(body("Soup"))
        d.refresh()
        val again = opened()                                                  // the queue on the phone still has it
        assertTrue(server.names == listOf("Soup") && again.ops.isEmpty() && again.rows.size == 1)
    }

    @Test fun changingAnEntryNotYetSentChangesTheOneThatArrives() = runTest {
        val d = opened()
        server.after += FakeServer.timeout                                    // the server has it, the phone doesn't know
        d.log(body("Soup", 250.0))
        d.refresh()
        d.change(d.rows.first().ref!!, body("Soup", 125.0))
        assertEquals(listOf(125.0), d.calories)
        d.refresh()
        assertTrue(server.rows.map { it.calories } == listOf(125.0) && d.calories == listOf(125.0))
    }

    @Test fun deletingAnEntryNeverSentSendsNothing() = runTest {
        val d = opened()
        server.down = true
        d.log(body("Soup"))
        d.refresh()
        d.delete(d.rows.first().ref!!, "Soup", d.day)
        assertTrue(d.ops.isEmpty() && d.rows.isEmpty())
        server.down = false
        d.refresh()
        assertTrue(server.names.isEmpty() && server.seen.isEmpty())
    }

    @Test fun deletingAnEntryTheServerMayHaveDeletesItThere() = runTest {
        val d = opened()
        server.after += FakeServer.timeout
        d.log(body("Soup"))
        d.refresh()
        d.delete(d.rows.first().ref!!, "Soup", d.day)
        assertTrue(d.rows.isEmpty())
        d.refresh()
        assertTrue(server.rows.isEmpty() && d.ops.isEmpty())
    }

    @Test fun aCardOpenedBeforeItWasSentStillFindsItsEntry() = runTest {
        val d = opened()
        d.log(body("Soup", 250.0))
        val ref = d.rows.first().ref!!
        d.refresh()
        d.change(ref, body("Soup", 125.0))
        d.refresh()
        assertEquals(listOf(125.0), server.rows.map { it.calories })
    }

    @Test fun deletingAndUndoing() = runTest {
        val d = opened()
        d.log(body("Soup"))
        d.refresh()
        val row = d.rows.first()
        d.delete(row.ref!!, "Soup", d.day)
        d.log(FoodLogBody.again(row.entry, d.day))
        d.refresh()
        assertTrue(server.names == listOf("Soup") && d.rows.size == 1)
    }

    @Test fun aRefusedEntryIsSaidAndDoesNotHoldUpTheRest() = runTest {
        val d = opened()
        server.before += AppError.Server(400, "calories must be a number between 0 and 100000")
        d.log(body("Bad"))
        d.log(body("Good"))
        d.refresh()
        assertTrue(server.names == listOf("Good") && d.ops.isEmpty())
        assertEquals("Headwind could not log Bad: calories must be a number between 0 and 100000", d.problem)
    }

    @Test fun oneTheServerFailsOverWaitsAndTheRestGo() = runTest {
        val d = opened()
        server.before += AppError.Server(500, null)
        d.log(body("Unlucky"))
        d.log(body("Good"))
        d.refresh()
        assertTrue("Good" in server.names)
        d.refresh()
        assertTrue(server.names.sorted() == listOf("Good", "Unlucky") && d.ops.isEmpty() && d.problem == null)
    }

    @Test fun onlyHeadwindsOwnWordDropsAnEntry() {
        assertEquals(FoodDiary.Outcome.Refused, FoodDiary.outcome(AppError.Server(404, "Meal not found or empty")))
        assertEquals("a proxy, with Headwind down behind it", FoodDiary.Outcome.Later, FoodDiary.outcome(AppError.Server(404, null)))
        assertEquals(FoodDiary.Outcome.Stop, FoodDiary.outcome(AppError.Server(403, "Nutrition is off in Settings.")))
        listOf(AppError.Server(502, null), AppError.UnexpectedResponse, AppError.Unauthorised).forEach { assertEquals(FoodDiary.Outcome.Unreachable, FoodDiary.outcome(it)) }
    }

    @Test fun aLoginPageDoesNotCountAsLogged() = runTest {
        val d = diary { "<html>Welcome to Hotel Wi-Fi</html>".encodeToByteArray() }
        d.use(home)
        d.log(body("Soup"))
        d.refresh()
        assertEquals(1, d.waitingCount)
    }

    @Test fun withNutritionOffEntriesWait() = runTest {
        val d = opened(canSend = false)
        d.log(body("Soup"))
        d.refresh()
        assertTrue(server.names.isEmpty() && d.waitingCount == 1 && !d.offline)
    }

    @Test fun waterUndoTakesAwayTheLast() = runTest {
        val d = opened()
        d.addWater(250.0)
        d.addWater(500.0)
        d.refresh()
        assertTrue(d.today?.waterMl == 750.0 && d.lastWater?.ml == 500.0)
        d.undoWater()
        assertEquals(250.0, d.today?.waterMl)
        assertNull("which came before isn't known until the next load", d.lastWater)
        d.refresh()
        assertTrue(server.water.map { it.ml } == listOf(250.0) && d.today?.waterMl == 250.0 && d.lastWater?.ml == 250.0)
    }

    @Test fun anotherServersEntriesWaitForIt() = runTest {
        val d = opened()
        server.down = true
        d.log(body("Soup"))
        d.refresh()
        server.down = false
        d.use("https://other.example.com")
        d.refresh()
        assertTrue(server.names.isEmpty() && d.rows.isEmpty() && d.waitingCount == 0 && d.waitingCount(home) == 1)
        d.use(home)
        d.refresh()
        assertEquals(listOf("Soup"), server.names)
    }

    /** The pairing changes first, and the diary hears of it after: what it sends meanwhile names its own server, and waits. */
    @Test fun anEntryNamesItsServerAndWaitsWhenThePhoneHasLeftIt() = runTest {
        var paired = home
        val asked = mutableSetOf<String?>()
        val d = diary { call ->
            asked += call.server
            if (!isSameServer(call.server, paired)) throw AppError.NotPaired
            server.answer(call)
        }
        d.use("https://Bike.example.com")
        d.refresh()
        paired = "https://other.example.com"
        d.log(body("Soup"))
        d.refresh()
        assertTrue(server.names.isEmpty() && d.waitingCount(home) == 1)
        assertEquals(setOf<String?>("https://Bike.example.com"), asked)
        paired = home
        d.refresh()
        assertEquals(listOf("Soup"), server.names)
    }

    @Test fun aServersNewAddressTakesItsEntriesAlong() = runTest {
        val d = opened()
        server.down = true
        d.log(body("Soup"))
        d.refresh()
        d.serverMoved(home, "https://new.example.com")
        d.use("https://new.example.com")
        server.down = false
        d.refresh()
        assertEquals(listOf("Soup"), server.names)
    }

    @Test fun offlineTheNextDayTheDiaryStartsEmptyAndEntriesGoOnThatDay() = runTest {
        val d = opened()
        d.log(body("Soup"))
        d.refresh()
        server.down = true
        val next = opened(1)
        assertTrue(next.day == "2026-12-25" && next.rows.isEmpty() && next.today?.date == "2026-12-25")
        assertTrue(next.today?.eaten?.calories == 0.0 && next.today?.remaining?.calories == 2000.0 && next.today?.meals?.size == 1)
        next.log(body("Toast", on = next.day))
        assertEquals(listOf("Toast"), next.names)
    }

    @Test fun anEntryLeftOvernightGoesOnTheDayItWasEaten() = runTest {
        val d = opened()
        server.down = true
        d.log(body("Soup"))
        d.refresh()
        server.down = false
        server.date = "2026-12-25"
        val next = opened(1)
        assertTrue(server.names(christmasEve) == listOf("Soup") && next.rows.isEmpty())
    }

    @Test fun aSavedMealShowsItsFoodsScaled() = runTest {
        val d = opened()
        val meal: SavedMeal = FoodDiary.decode("""{"id": 7, "name": "Big day out", "totalCal": 717, "items": [{"id": 4, "foodName": "Chilli", "calories": 440, "servingG": 383}, {"id": 5, "foodName": "Rice", "calories": 277}]}""".encodeToByteArray())
        d.log(meal, 0.5, "dinner", d.day)
        assertEquals(listOf(220.0, 138.5), d.calories)
        assertTrue(d.rows.all { it.ref == null && it.entry.mealType == "dinner" } && d.rows.map { it.id }.toSet().size == 2)
        d.refresh()
        assertTrue("POST /nutrition/api/saved-meals/7/log" in server.calls)
    }

    @Test fun unpairingForgetsTheDiaryButNotWhatIsWaiting() = runTest {
        val d = opened()
        server.down = true
        d.log(body("Soup"))
        d.refresh()
        d.use(null)
        assertTrue(d.today == null && d.waitingCount(home) == 1)
        assertEquals(listOf("queue.json"), folder.list()!!.toList())
    }

    // Other days, and Copy yd

    /** On the day before, loaded. */
    private suspend fun lookBack(d: FoodDiary) {
        d.go(yesterday)
        d.refresh(today = false)
    }

    @Test fun anotherDayHasItsOwnFoodAndTodayKeepsIts() = runTest {
        val d = opened()
        d.log(body("Soup"))
        d.refresh()
        lookBack(d)
        assertTrue(!d.isToday && d.isLoaded && d.rows.isEmpty() && d.shown?.date == yesterday && d.label(d.day) == "Yesterday")
        d.log(body("Toast", 80.0, d.day))
        d.addWater(250.0)
        assertTrue(d.names == listOf("Toast") && d.shown?.waterMl == 250.0 && d.shown?.eaten?.calories == 80.0 && d.today?.eaten?.calories == 100.0)
        d.refresh()
        assertTrue(server.names(yesterday) == listOf("Toast") && server.names(christmasEve) == listOf("Soup") && server.water.map { it.date } == listOf(yesterday))
        assertTrue(d.ops.isEmpty() && d.rows.size == 1 && d.lastWater?.ml == 250.0)
        d.undoWater()
        d.refresh()
        assertTrue(server.water.isEmpty() && d.shown?.waterMl == 0.0)
        d.go(null)
        assertTrue(d.isToday && d.names == listOf("Soup"))
    }

    @Test fun whatIsLoggedOfflineForAnotherDayLandsThereOnce() = runTest {
        val d = opened()
        lookBack(d)
        server.down = true
        d.log(body("Toast", on = d.day))
        d.addWater(500.0)
        d.refresh()
        assertTrue(d.offline && d.rows.map { it.waiting } == listOf(true))

        val next = opened(1)                                                  // closed, and opened the next day, still with no connection
        assertTrue(next.isToday && next.rows.isEmpty() && next.waitingCount == 2)
        lookBack(next)
        assertTrue(next.isLoaded && next.names == listOf("Toast") && next.shown?.waterMl == 500.0)
        server.down = false
        server.date = "2026-12-25"
        server.after += FakeServer.timeout                                    // and the first reply is lost
        repeat(3) { next.refresh() }
        assertTrue(server.names(yesterday) == listOf("Toast") && server.rows.size == 1 && server.water.map { it.date } == listOf(yesterday) && next.ops.isEmpty())
        assertTrue(next.rows.size == 1 && next.shown?.waterMl == 500.0)
    }

    @Test fun anEntryChangedAndDeletedOnAnotherDayStaysOnIt() = runTest {
        val d = opened()
        lookBack(d)
        d.log(body("Toast", 80.0, d.day))
        d.refresh()
        val ref = d.rows.first().ref!!
        d.go(null)                                                            // the card is still open on it
        d.change(ref, body("Toast", 160.0, yesterday))
        d.refresh()
        assertTrue(server.rows.map { it.calories } == listOf(160.0) && server.names(yesterday) == listOf("Toast") && d.rows.isEmpty())
        lookBack(d)
        assertEquals(listOf(160.0), d.calories)
        d.delete(ref, "Toast", yesterday)
        assertTrue(d.rows.isEmpty())
        d.refresh()
        assertTrue(server.rows.isEmpty() && d.rows.isEmpty() && d.ops.isEmpty())
    }

    @Test fun aDayLeftAndLookedAtOfflineHasWhatWasSentForIt() = runTest {
        val d = opened()
        lookBack(d)
        d.log(body("Toast", on = d.day))
        d.go(null)
        d.refresh()
        server.down = true
        lookBack(d)
        assertTrue(d.names == listOf("Toast") && d.isLoaded)
    }

    @Test fun aDayNeverLoadedSaysSoAndStillTakesFood() = runTest {
        val d = opened()
        server.down = true
        d.go("2026-12-10")
        d.refresh(today = false)
        assertTrue(!d.isLoaded && d.offline && d.shown?.meals?.size == 1 && d.shown?.goals?.cal == 2000.0 && d.rows.isEmpty())
        d.log(body("Pie", on = d.day))
        assertEquals(1, d.rows.size)
        server.down = false
        d.refresh()
        assertTrue(d.isLoaded && server.names("2026-12-10") == listOf("Pie") && d.rows.size == 1)
    }

    @Test fun theNextDayTheAppIsBackOnToday() = runTest {
        var now = noon()
        val d = diary({ now })
        d.use(home)
        d.refresh()
        lookBack(d)
        assertTrue(d.day == yesterday && d.todayAt == noon())
        now = noon(1)
        assertTrue(d.isToday && d.day == "2026-12-25")
        assertNull("not loaded yet", d.todayAt)
    }

    @Test fun onlyTheLastFourteenDaysAreKeptOnThePhone() = runTest {
        val d = opened()
        repeat(17) {
            d.step(-1)
            d.refresh(today = false)
        }
        assertEquals("2026-12-07", d.day)
        val kept = File(folder, "saved").list()!!.filter { it.startsWith("day-") }.sorted()
        assertTrue(kept.size == 14 && kept.last() == "day-2026-12-23.json")
    }

    @Test fun theDaysGoAsFarAsTomorrow() = runTest {
        val d = opened()
        assertTrue(d.hasNextDay)
        d.step(1)
        assertTrue(d.day == "2026-12-25" && !d.hasNextDay)
        d.step(-1)
        assertTrue(d.isToday)
        d.step(-1)
        d.step(-1)
        assertTrue(d.day == "2026-12-22" && d.hasNextDay)
        d.refresh()
    }

    @Test fun anOlderServerHasOnlyToday() = runTest {
        val d = opened(canPickDay = false)
        d.go(yesterday)
        assertTrue(d.isToday)
        server.old = true
        val mistaken = opened()                                               // its version isn't known yet: today's reply isn't taken for another day's
        lookBack(mistaken)
        assertTrue(!mistaken.isLoaded && mistaken.rows.isEmpty())
    }

    @Test fun yesterdaysDiaryIsKeptWhenANewDayLoads() = runTest {
        val d = opened()
        d.log(body("Soup"))
        d.refresh()
        server.date = "2026-12-25"
        val next = opened(1)
        assertTrue(next.rows.isEmpty())
        server.down = true
        next.go(christmasEve)
        assertTrue(next.isLoaded && next.names == listOf("Soup"))
        next.refresh()
    }

    @Test fun copyingAMealShowsItAtOnceAndCopiesItOnce() = runTest {
        val d = opened()
        lookBack(d)
        d.log(body("Soup", 250.0, d.day))
        d.refresh()
        d.go(null)
        d.refresh()
        server.after += FakeServer.timeout
        d.copyDayBefore(lunch, d.day)
        assertTrue(d.names == listOf("Soup") && d.rows[0].waiting && d.rows[0].ref == null && d.today?.eaten?.calories == 250.0)
        d.refresh()
        d.refresh()
        assertTrue(server.names(christmasEve) == listOf("Soup") && server.names(yesterday) == listOf("Soup"))
        assertTrue(d.ops.isEmpty() && d.rows.size == 1 && d.rows[0].ref != null && d.problem == null)
    }

    @Test fun aCopyMadeOfflineGoesOnTheDayItWasMadeFor() = runTest {
        val d = opened()
        lookBack(d)
        server.down = true
        d.log(body("Soup", on = d.day))
        d.go(null)
        d.copyDayBefore(null, d.day)                                          // of an entry that hasn't been sent either
        assertEquals(listOf("Soup"), d.names)
        d.refresh()
        server.down = false
        server.date = "2026-12-25"
        val next = opened(1)
        assertTrue(server.names(yesterday) == listOf("Soup") && server.names(christmasEve) == listOf("Soup") && server.rows.size == 2)
        assertTrue(next.isToday && next.rows.isEmpty() && next.ops.isEmpty())
    }

    @Test fun copyingFromAnEmptyDaySaysSo() = runTest {
        val d = opened()
        d.copyDayBefore(lunch, d.day)
        d.refresh()
        assertEquals("Nothing logged for Lunch on Yesterday.", d.problem)
        assertTrue(d.rows.isEmpty() && d.ops.isEmpty())
    }

    /** Every kind of change, as it's written on the phone and read again. */
    @Test fun theQueueIsReadBackAsItWas() = runTest {
        server.down = true
        val d = opened()
        d.log(body("Soup"))
        d.log(SavedMeal(7, "Lunch", items = listOf(FoodEntry(1, "Pie"))), 2.0, "lunch", d.day)
        d.log(MealReview.of(MealEstimate("Plate", listOf(
            MealEstimate.Item("Egg", calories = 80.0), MealEstimate.Item("Water", kind = "water", ml = 250.0),
        )), fromPhotos = true, countWater = true), "lunch", d.day)
        d.copyDayBefore(null, d.day)
        d.change(EntryRef.Server(4), body("Rice"))
        d.delete(EntryRef.Server(5), "Tea", d.day)
        d.addWater(500.0)
        d.refresh()
        assertEquals(7, d.ops.size)
        assertEquals(d.ops, diary().ops)
    }

    // Saved meals and My Foods

    @Test fun somethingMadeIsAskedForAgainWithTheSameId() = runTest {
        val sent = mutableListOf<JsonObject>()
        var fail = true
        val d = diary { call ->
            if (call.path == "today") throw FakeServer.offline
            sent += call.body!!
            if (fail) throw FakeServer.timeout
            """{"id": 3, "name": "Lunch"}""".encodeToByteArray()
        }
        assertTrue(runCatching { d.saveMeal("Lunch", listOf(body("Soup"))) }.exceptionOrNull() is AppError)
        fail = false
        d.saveMeal("Lunch", listOf(body("Soup")))
        d.saveMeal("Lunch", listOf(body("Soup")))                             // asked for on purpose, it's another
        val ids = sent.map { it.getValue("client_id").jsonPrimitive.content }
        assertTrue(ids.size == 3 && ids[0] == ids[1] && ids[1] != ids[2])
        assertEquals("Soup", sent[0].getValue("items").jsonArray[0].jsonObject.getValue("foodName").jsonPrimitive.content)
    }

    @Test fun aSavedMealWaitingToBeLoggedIsNotDeleted() = runTest {
        val d = opened()
        val meal = SavedMeal(7, "Big day out", items = listOf(FoodEntry(4, "Chilli", calories = 440.0)))
        server.down = true
        d.log(meal, 1.0, "dinner", d.day)
        d.refresh()
        assertTrue(runCatching { d.deleteSavedMeal(meal) }.exceptionOrNull() is AppError.Validation)
        assertFalse("DELETE /nutrition/api/saved-meals/7" in server.calls)
        server.down = false
        d.deleteSavedMeal(meal)                                               // sent first, then deleted
        assertTrue(server.calls.lastIndexOf("POST /nutrition/api/saved-meals/7/log") in 0 until server.calls.lastIndexOf("DELETE /nutrition/api/saved-meals/7"))
    }
}
