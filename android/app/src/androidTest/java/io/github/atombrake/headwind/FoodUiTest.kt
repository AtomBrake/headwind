package io.github.atombrake.headwind

import android.graphics.Bitmap
import android.graphics.Color
import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.semantics.SemanticsProperties
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertTextEquals
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.isDialog
import androidx.compose.ui.test.longClick
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.performTextReplacement
import androidx.compose.ui.test.performTouchInput
import androidx.test.platform.app.InstrumentationRegistry
import io.github.atombrake.headwind.core.Today
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonElement
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test
import java.io.ByteArrayOutputStream
import java.time.LocalDate
import kotlin.concurrent.thread

/** What the tests of the food diary share. They write to the diary, so they run only with hw_food, and each uses names of its own. */
abstract class FoodTestBase : LiveServerTest() {
    protected val diary get() = (compose.activity.application as HeadwindApplication).diary
    protected val run = "${System.currentTimeMillis() % 1_000_000}"

    @Before fun onTheDiaryOfTestData() {
        assumeTrue("Set hw_food=1 with a test server whose food diary this may write to", argument("hw_food") != null)
        tab("Today")
        waitForTag("add-food", 30)
        before = entries()
    }

    private var before = emptySet<Int>()

    /** Today and yesterday, where the tests write. */
    private fun entries(): Set<Int> = runBlocking {
        listOf(0L, 1L).flatMap { api.get<Today>("today", mapOf("date" to "${LocalDate.now().minusDays(it)}")).entries.orEmpty() }.map { it.id }.toSet()
    }

    /**
     * What the app has not sent goes before it closes, thus the next test starts with nothing that waits. The entries of the test go too: the
     * recent foods are the first 20 only, and those of many runs filled that list.
     */
    @After fun nothingStays() {
        if (argument("hw_food") == null) return
        compose.waitUntil(20_000) { diary.waitingCount == 0 }
        runBlocking { (entries() - before).forEach { api.delete<JsonElement>("/nutrition/api/log/$it") } }
    }

    protected fun tag(tag: String) = tapOn(waitForTag(tag))
    protected fun text(text: String) = tapOn(waitForText(text))
    protected fun write(tag: String, text: String) = waitForTag(tag).performTextReplacement(text)
    protected fun entry(part: String, also: String = "") = hasTestTag("diary-entry") and hasText(part, substring = true) and hasText(also, substring = true)
    protected fun hasEntry(part: String) = compose.onAllNodes(entry(part)).fetchSemanticsNodes().isNotEmpty()
    protected fun said(tag: String): String = waitForTag(tag).fetchSemanticsNode().let { node -> compose.runOnUiThread { node.config[SemanticsProperties.Text].joinToString(" ") { it.text } } }

    protected fun addByHand(name: String, kcal: String, from: String = "add-food") {
        tag(from)
        tag("add-food-manual")
        write("manual-name", name)
        write("manual-kcal", kcal)
        tag("save-food")
        waitFor(entry(name))
    }

    /** A row of the list on the add screen, which has only the rows that are on the screen: the test scrolls to it, once it is loaded. */
    protected fun row(what: SemanticsMatcher): SemanticsNodeInteraction {
        compose.waitUntil(20_000) { runCatching { compose.onNodeWithTag("add-food-list").performScrollToNode(what) }.isSuccess }
        return compose.onAllNodes(what).onFirst()
    }

    /** The button of the question, not the one in the list behind it. */
    protected fun confirmDelete() = compose.onAllNodes(hasText("Delete") and hasAnyAncestor(isDialog())).onFirst().performClick()

    /** Which list the add screen shows. */
    protected fun list(name: String) = tag("choice-$name")
}

/** The Android side of FoodLoggingUITests. */
class FoodLoggingTest : FoodTestBase() {
    @Test fun waterAndUndo() {
        val before = diary.shown?.waterMl ?: 0.0
        tag("water-250")
        compose.waitUntil(5000) { diary.shown?.waterMl == before + 250 }
        tag("water-undo")
        compose.waitUntil(5000) { diary.shown?.waterMl == before }
    }

    @Test fun aFoodTypedInThenChangedDeletedAndPutBack() {
        val name = "Flapjack $run"
        addByHand(name, "300", from = "add-to-snacks")
        tapOn(waitFor(entry(name)))
        write("serving-quantity", "2")
        tag("save-food")
        waitFor(entry(name, "600"))

        waitFor(entry(name)).performScrollTo().performTouchInput { longClick() }
        text("Delete")
        compose.waitUntil(5000) { !hasEntry(name) }
        compose.onNodeWithTag("undo-delete").performClick()
        waitFor(entry(name, "600"))
        // What was logged is now among the recent ones, and + logs it again
        compose.waitUntil(20_000) { diary.waitingCount == 0 }
        tag("add-to-snacks")
        waitForText("Recent Snacks")
        val many = diary.rows.size
        row(hasContentDescription("Add $name")).performClick()
        waitForTag("diary-day")
        assertEquals(many + 1, diary.rows.size)
    }

    @Test fun aDrinkCountsItsUnits() {
        tag("add-food")
        tag("add-food-drink")
        tapOn(waitFor(hasTestTag("drink-preset") and hasText("Pint of lager", substring = true)))
        assertEquals("2.6 units", said("drink-summary"))
        write("drink-count", "2")
        compose.waitUntil(5000) { said("drink-summary") == "5.1 units (2.6 each)" }
        tag("save-food")
        waitFor(entry("Pint of lager x2", "5.1 units"))
    }

    /** With a connection to Open Food Facts behind the server. */
    @Test fun aSearchAndABarcode() {
        assumeTrue("Set hw_food=online to use the food search", argument("hw_food") == "online")
        tag("add-to-lunch")
        waitForTag("search-foods").performTextInput("weetabix")
        compose.onNodeWithTag("search-foods").performSemantics(SemanticsActions.OnImeAction)
        waitForText("Results for “weetabix”", seconds = 30)
        tapOn(waitForTag("food-row"))
        write("serving-grams", "50")
        tag("save-food")
        waitFor(entry("eetabix", "50g"))

        tag("add-food")
        tag("add-food-scan")
        write("barcode-number", "5010029000023")
        waitForText("Look up").performClick()
        waitForTag("save-food", 30)
        tag("save-food")
        waitForTag("diary-day")

        tag("add-food")
        tag("add-food-scan")
        write("barcode-number", "0000000000017")
        waitForText("Look up").performClick()
        waitFor(hasTestTag("manual-name") and hasText("Barcode 0000000000017 (not found)"), 30)
        compose.onNodeWithTag("save-food").assertIsNotEnabled()
        back()
        back()
    }

    @Test fun anEntryMadeWithNoConnectionWaitsAndThenGoes() {
        val name = "Offline apple $run"
        // The server is on this phone's own address (adb reverse), which airplane mode doesn't cut: a relay in between goes down with it
        val relay = Relay(java.net.URI(pairing.server).port)
        compose.runOnUiThread { kotlinx.coroutines.runBlocking { session.pair(io.github.atombrake.headwind.core.PairLink.make(relay.address, pairing.token)) } }
        tab("Today")
        waitForTag("add-food", 30)
        try {
            relay.isUp = false
            airplane(true)
            addByHand(name, "52", from = "add-to-snacks")
            waitForTag("diary-notice", 40)
            waitFor(hasText("not sent yet", substring = true))
            waitFor(entry(name) and hasContentDescription("Not sent yet"))
        } finally {
            relay.isUp = true
            airplane(false)
        }
        compose.waitUntil(60_000) { diary.waitingCount == 0 }                                       // by itself, when the connection is back
        waitFor(entry(name))
        compose.waitUntil(10_000) { !has("diary-notice") }
        relay.close()
    }

    /** Passes connections on to [port], unless it is down: then it closes them at once. */
    private class Relay(private val port: Int) : java.io.Closeable {
        private val door = java.net.ServerSocket(0, 50, java.net.InetAddress.getByName("127.0.0.1"))
        private val open = java.util.concurrent.CopyOnWriteArrayList<java.net.Socket>()
        val address = "http://127.0.0.1:${door.localPort}"
        @Volatile var isUp = true
            set(value) { field = value; if (!value) open.forEach { it.close() }.also { open.clear() } }

        init {
            thread(isDaemon = true) {
                while (!door.isClosed) {
                    val caller = try { door.accept() } catch (_: java.io.IOException) { return@thread }
                    if (!isUp) { caller.close(); continue }
                    val server = java.net.Socket("127.0.0.1", port)
                    open += listOf(caller, server)
                    listOf(caller to server, server to caller).forEach { (from, to) ->
                        thread(isDaemon = true) { try { from.getInputStream().copyTo(to.getOutputStream()) } catch (_: java.io.IOException) {} finally { from.close(); to.close() } }
                    }
                }
            }
        }

        override fun close() { isUp = false; door.close() }
    }

    private fun airplane(on: Boolean) {
        InstrumentationRegistry.getInstrumentation().uiAutomation.executeShellCommand("cmd connectivity airplane-mode ${if (on) "enable" else "disable"}").close()
        Thread.sleep(2000)
    }

    private fun androidx.compose.ui.test.SemanticsNodeInteraction.performSemantics(
        action: androidx.compose.ui.semantics.SemanticsPropertyKey<androidx.compose.ui.semantics.AccessibilityAction<() -> Boolean>>,
    ) = compose.runOnUiThread { fetchSemanticsNode().config[action].action?.invoke() }
}

/** The Android side of FoodDiaryUITests. */
class FoodDiaryTest : FoodTestBase() {
    @Test fun anotherDayCopyYdAndSaveAsMeal() {
        val pie = "Pie $run"
        val meal = "Lunch $run"
        waitForTag("diary-day").assertTextEquals("Today")
        tag("previous-day")
        waitForText("Yesterday")
        compose.waitUntil(10_000) { !shows("Steps") }
        addByHand(pie, "321", from = "add-to-lunch")
        tag("diary-day")                                                                            // back to today, where it isn't
        waitForText("Today")
        compose.waitUntil(10_000) { diary.isToday && !hasEntry(pie) }

        tag("copy-yd")
        text("Copy Lunch")
        waitForText("Copy Lunch from Yesterday?")
        text("Copy")
        waitFor(entry(pie))
        tag("save-as-meal-lunch")
        write("meal-name", meal)
        waitForText("Save").performClick()                          // the keyboard belongs to the dialog, thus the page cannot hide it
        waitForText("Saved “$meal” in Recipes")

        tag("add-food")
        list("Recipes")
        row(hasContentDescription("Delete $meal")).performClick()
        waitForText("Delete “$meal”?")
        confirmDelete()
        compose.waitUntil(15_000) { !shows(meal) && !shows("Delete “$meal”?") }
        back()
    }

    @Test fun myFoodsAndAMealBuiltFromThem() {
        val granola = "Granola $run"
        val breakfast = "Breakfast $run"
        tag("add-food")
        list("MyFoods")
        tag("create-food")
        write("my-food-name", granola)
        write("my-food-kcal", "450")
        write("my-food-serving", "50")
        tag("save-my-food")
        row(hasText(granola))
        waitForText("50g · 225 kcal", part = true)

        list("Recipes")
        tag("create-meal")
        write("build-name", breakfast)
        tag("add-ingredient")
        waitForText("Add ingredient")
        assertFalse(has("add-food-drink") || has("add-food-photo"))
        list("MyFoods")
        row(hasText(granola)).performClick()
        write("serving-quantity", "2")
        tag("save-food")
        waitForTag("ingredient")
        assertEquals("450 kcal", said("build-total"))
        tag("save-meal")
        row(hasContentDescription("Delete $breakfast")).performClick()
        waitForText("Delete “$breakfast”?")
        confirmDelete()
        compose.waitUntil(15_000) { !shows(breakfast) }
        back()
    }

    @Test fun aFoodsOwnFigures() {
        val toast = "Beans on toast $run"
        tag("add-to-lunch")
        tag("add-food-manual")
        write("manual-name", toast)
        write("manual-kcal", "300")
        write("manual-grams", "200")
        tag("save-food")
        compose.waitUntil(20_000) { diary.waitingCount == 0 }
        tapOn(waitFor(entry(toast)))
        tag("edit-nutrition")
        write("nutrition-calories", "333")
        tag("save-food")                                                                            // saves the figures, and leaves the card open
        waitForText("✓ Saved to your database", seconds = 20)
        back()
        waitFor(entry(toast, "333"), 20)
    }
}

/** The Android side of MealPhotoUITests, with an AI behind the server that answers as the iPhone's test does (hw_meal=ai). The photo is drawn here:
 * the system's photo picker isn't part of the app. */
class MealPhotoTest : FoodTestBase() {
    @Before fun withAnAI() {
        assumeTrue("Set hw_meal=ai with a stand-in AI behind the server", argument("hw_meal") == "ai")
        compose.runOnUiThread { diary.mealDraft.clear() }
    }

    private fun photo(): ByteArray = ByteArrayOutputStream().also {
        Bitmap.createBitmap(300, 300, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.GREEN) }.compress(Bitmap.CompressFormat.JPEG, 80, it)
    }.toByteArray()

    private fun waitForLabel(text: String) = compose.waitUntil(10_000) { said("log-meal") == text }

    @Test fun aMealFromPhotosItemByItem() {
        tag("add-to-dinner")
        tag("add-food-photo")
        waitForText("What did you have?")
        compose.onNodeWithTag("estimate-meal").assertIsNotEnabled()
        compose.runOnUiThread { repeat(2) { diary.mealDraft.add(photo()) } }
        waitFor(hasContentDescription("Photo 2"))
        write("meal-note", "half the chips left")
        compose.onNodeWithTag("estimate-meal").assertIsEnabled().performClick()
        waitForText("Check the estimate", seconds = 40)
        waitForLabel("Log · 700 kcal + 480 ml water")

        val cake = "Fish cake $run"
        compose.onAllNodesWithTag("item-kcal").onFirst().performScrollTo().performTextReplacement("500")
        waitForLabel("Log · 745 kcal + 480 ml water")
        compose.onAllNodesWithTag("item-name").onFirst().performTextReplacement(cake)
        tapOn(waitFor(hasContentDescription("Remove Bitter")))
        tag("choice-each")
        waitForLabel("Log 2 items · 563 kcal + 480 ml water")
        tag("save-for-next-time")
        text("As a saved meal (these items)")
        write("meal-name", "Pub $run")
        compose.onNodeWithTag("log-meal").performClick()
        waitFor(entry("Orange juice", "AI estimate"))
        waitFor(entry(cake))
        assertTrue(diary.mealDraft.isEmpty)

        tag("add-to-snacks")
        list("Recipes")
        row(hasText("Pub $run"))
        back()
    }

    @Test fun aDescriptionAsOneEntry() {
        tag("add-to-lunch")
        tag("add-food-photo")
        write("meal-note", "a pint of squash and a flapjack")
        tag("estimate-meal")
        waitForText("Check the estimate", seconds = 40)
        back()                                                                                      // what was typed is still there
        waitFor(hasTestTag("meal-note") and hasText("a pint of squash and a flapjack"))
        tag("estimate-meal")
        waitForTag("log-meal", 40)
        tag("choice-1.5")
        waitForLabel("Log · 420 kcal + 852 ml water")
        tag("count-water")
        waitForLabel("Log · 420 kcal")
        tag("count-water")
        compose.onNodeWithTag("total-protein").performScrollTo().performTextReplacement("12")
        compose.onNodeWithTag("log-meal").performClick()
        waitFor(entry("Squash and flapjack", "P12g"))
    }
}
