package io.github.atombrake.headwind

import android.graphics.Bitmap
import android.graphics.Color
import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.assertIsEnabled
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.hasAnyAncestor
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onAllNodesWithContentDescription
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performTouchInput
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToIndex
import androidx.compose.ui.test.performTextClearance
import androidx.compose.ui.test.performTextInput
import androidx.compose.ui.test.swipe
import androidx.test.platform.app.InstrumentationRegistry
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.ActivityPage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.ByteArrayOutputStream

/** The page of an activity. Each test puts back what it changed on the server. */
class ActivityPageTest : LiveServerTest() {
    private fun detail(id: String) = runBlocking { api.get<ActivityDetail>("activities/$id") }
    private fun until(what: String, seconds: Int = 15, test: () -> Boolean) = compose.waitUntil(what, seconds * 1000L) { test() }

    /** hw_segments: an outdoor ride with segments. */
    @Test fun theMapAndTheFiguresShowAndASegmentOpensItsScreen() {
        val id = activityFrom("hw_segments")
        open(id)
        waitForTag("activity-map").performScrollTo().assertIsDisplayed()
        compose.onNodeWithTag("stat-Distance").performScrollTo().assertIsDisplayed()
        compose.onAllNodesWithTag("segment-row").onFirst().performScrollTo().performClick()
        waitForTag("segment-screen")
        waitForTag("stat-Your PR")
        waitForTag("effort-row").performScrollTo().performClick()                   // the effort, on top of the segment
        waitForTag("effort-screen")
        compose.onAllNodesWithTag("effort-chart").onFirst().performScrollTo().assertIsDisplayed()
        compose.onAllNodesWithTag("effort-activity").onFirst().performScrollTo().performClick()
        waitForTag("activity-page")
        back()
        waitForTag("effort-screen")
        back()
        waitForTag("segment-screen")
        back()
        waitForTag("activity-page")
        compose.onAllNodesWithTag("segment-row").onFirst().assertExists()
        back()
        waitForTag("activities")
    }

    /** hw_segments: a ride with a minimum of two charts. */
    @Test fun aPointShowsOnAllCharts() {
        open(activityFrom("hw_segments"))
        waitForTag("activity-chart").performScrollTo()
        val charts = compose.onAllNodesWithTag("activity-chart").fetchSemanticsNodes().size
        assertTrue("The activity needs a minimum of two charts", charts > 1)
        compose.onAllNodesWithTag("activity-chart").onFirst().performTouchInput { swipe(centerLeft, center, 300) }
        compose.waitForIdle()
        fun readings(text: String) = compose.onAllNodes(hasText(text, substring = true) and hasAnyAncestor(hasTestTag("chart-reading"))).fetchSemanticsNodes().size
        val shown = readings("at ")
        assertTrue("The point is not on two charts", shown > 1)
        assertEquals("A chart does not show the point", charts, shown + readings("–"))          // –: no reading there
    }

    @Test fun commuteGoesToTheServer() {
        val id = activityFrom("hw_segments")
        assumeTrue("The test needs one that is not a commute", detail(id).commute != true)
        open(id)
        val switch = waitForTag("commute")
        switch.performScrollTo().assertIsOff().performClick()
        try {
            switch.assertIsOn()
            until("the server has the commute") { detail(id).commute == true }
        } finally {
            runBlocking { api.post<JsonElement>("activities/$id/commute", buildJsonObject { put("commute", false) }) }
        }
    }

    /** hw_photos: your own activity, to which the test adds two photos and deletes them again. */
    @Test fun aPhotoGetsACaptionMovesAndIsDeleted() {
        val id = activityFrom("hw_photos")
        val before = detail(id).photos.orEmpty().map { it.id }
        runBlocking { listOf(Color.RED, Color.BLUE).forEach { api.upload<JsonElement>("activities/$id/photos", picture(it), "photo.jpg") } }
        val added = detail(id).photos.orEmpty().map { it.id } - before.toSet()
        try {
            assertEquals(2, added.size)
            open(id)
            val captions = compose.onAllNodesWithText("Caption")
            waitForText("Caption")
            captions.onLast().performScrollTo().performClick()
            compose.onAllNodesWithTag("caption-field").onLast().apply { performTextClearance(); performTextInput("From the test") }
            compose.onAllNodesWithText("Save").onLast().performClick()
            until("the caption is saved") { detail(id).photos?.last()?.caption == "From the test" }
            waitForText("From the test")

            compose.onAllNodesWithContentDescription("Move photo up").onLast().performScrollTo().performClick()
            until("the photo moved") { detail(id).photos?.map { it.id }?.let { it[it.lastIndex - 1] == added[1] } == true }

            repeat(2) { n ->
                until("the page is not busy") { !shows("Saving…") }
                compose.onAllNodesWithContentDescription("Delete photo").onLast().performScrollTo().performClick()
                waitForText("Delete photo?")
                compose.onAllNodesWithText("Delete").onLast().performClick()
                until("the photo is deleted") { detail(id).photos.orEmpty().size == before.size + 1 - n }
            }
            assertEquals(before, detail(id).photos.orEmpty().map { it.id })
        } finally {
            val left = detail(id).photos.orEmpty().map { it.id } - before.toSet()
            runBlocking { left.forEach { api.delete<JsonElement>("activities/$id/photos/$it") } }
        }
    }

    /** hw_photos: a video as the picker gives it goes up in the background, made smaller, and plays. The system's picker isn't part of the app. */
    @Test fun aVideoGoesUpAndPlays() {
        val id = activityFrom("hw_photos")
        fun all() = runBlocking { api.get<ActivityDetail>("activities/$id", mapOf("videos" to "1")) }.photos.orEmpty()       // without it, no videos
        val before = all().map { it.id }
        fun added() = all().filter { it.isVideo && it.id !in before }
        open(id)
        try {
            val phone = InstrumentationRegistry.getInstrumentation()
            val videos = (phone.targetContext.applicationContext as HeadwindApplication).videos
            runBlocking(Dispatchers.Main) {
                videos.add("activities/$id") { file -> phone.context.assets.open("hevc-4k.mov").use { from -> file.outputStream().use { from.copyTo(it) } } }
            }
            waitForTag("waiting-video").performScrollTo().assertIsDisplayed()
            until("the video is on the server", 90) { added().size == 1 }
            until("the page has it") { compose.onAllNodesWithTag("waiting-video").fetchSemanticsNodes().isEmpty() }
            compose.onAllNodesWithContentDescription("Play video").onLast().performScrollTo().performClick()
            waitForTag("video-player")
            waitForText("Pause")
        } finally {
            runBlocking { added().forEach { api.delete<JsonElement>("activities/$id/photos/${it.id}") } }
        }
    }

    /** hw_photos: a photo without a place goes where the test taps the map, and off it again. */
    @Test fun aPhotoIsPlacedOnTheMapAndRemovedFromIt() {
        val id = activityFrom("hw_photos")
        val before = detail(id).photos.orEmpty().map { it.id }
        runBlocking { api.upload<JsonElement>("activities/$id/photos", picture(Color.GREEN), "photo.jpg") }
        fun added() = detail(id).photos.orEmpty().last()
        try {
            assertEquals(null, added().lat)
            open(id)
            waitForTag("photo-tile")
            compose.onAllNodesWithTag("photo-tile").onLast().performScrollTo().performClick()
            waitForText("Place on the map").performClick()
            waitForTag("place-photo")
            compose.onNodeWithTag("save-place").assertIsNotEnabled()
            compose.onNodeWithTag("place-map").performTouchInput { down(center); up() }
            until("the place is selected") { runCatching { compose.onNodeWithTag("save-place").assertIsEnabled() }.isSuccess }
            compose.onNodeWithTag("save-place").performClick()
            until("the server has the place") { added().lat != null }
            val track = detail(id).track.orEmpty()
            assertTrue("the place is on the map that the track fills", added().lat!! in track.minOf { it[0] }..track.maxOf { it[0] })

            until("the page is not busy") { !shows("Saving…") }
            compose.onAllNodesWithTag("photo-tile").onLast().performScrollTo().performClick()
            waitForText("Move on the map").performClick()
            waitForTag("remove-place").performClick()
            until("the server has no place") { added().lat == null }
        } finally {
            val left = detail(id).photos.orEmpty().map { it.id } - before.toSet()
            runBlocking { left.forEach { api.delete<JsonElement>("activities/$id/photos/$it") } }
        }
    }

    private fun picture(colour: Int): ByteArray {
        val bitmap = Bitmap.createBitmap(400, 300, Bitmap.Config.ARGB_8888).apply { eraseColor(colour) }
        return ByteArrayOutputStream().also { bitmap.compress(Bitmap.CompressFormat.JPEG, 90, it) }.toByteArray()
    }

    /** hw_zwift: a ride in a Zwift world. */
    @Test fun aVirtualRideIsOnItsWorldAndHasNoCompass() {
        open(activityFrom("hw_zwift"))
        waitForTag("zwift-map").performScrollTo().assertIsDisplayed()
        assertTrue(!has("activity-map"))
        waitForText("Power · W").performScrollTo()
    }

    /** hw_together: an activity done with a friend. */
    @Test fun compareShowsTheTwoSideBySide() {
        open(activityFrom("hw_together"))
        waitForTag("with-compare").performScrollTo().performClick()
        waitForText("Side by side", seconds = 30)
        compose.onNodeWithTag("together-map").performScrollTo()
        compose.onAllNodesWithTag("together-chart").onFirst().performScrollTo().performTouchInput { swipe(centerLeft, center, 300) }
        assertEquals("A chart does not show the moment", compose.onAllNodesWithTag("together-chart").fetchSemanticsNodes().size,
            compose.onAllNodes(hasText("at ", substring = true) and hasTestTag("chart-moment")).fetchSemanticsNodes().size)
        back()
        waitForTag("activity-page")
    }

    /** hw_same_route: one of a number of times on the same route. */
    @Test fun theSameRouteListsTheOtherTimes() {
        open(activityFrom("hw_same_route"))
        waitForTag("same-route", seconds = 30).performScrollTo()
        compose.onNodeWithTag("same-route-times").performScrollTo().performClick()
        waitForTag("same-route-row").performScrollTo().performClick()
        waitForTag("activity-page")
        back()
        waitForTag("same-route", seconds = 30)
    }

    @Test fun backFindsTheListAtTheSameRow() {
        val page = runBlocking { api.get<ActivityPage>("activities", mapOf("offset" to "0", "limit" to "30")) }
        assumeTrue("The test needs a long list", page.total > 40)
        tab("Activities")
        val list = waitForTag("activities")
        until("the first page is there") { has("activity-row") }
        list.performScrollToIndex(25)
        until("the next page is there") { runCatching { list.performScrollToIndex(33) }.isSuccess }
        val row = compose.onAllNodesWithTag("activity-row").onFirst()
        val shown = row.fetchSemanticsNode().config[androidx.compose.ui.semantics.SemanticsProperties.Text].first().text
        val top = row.fetchSemanticsNode().boundsInRoot.top
        compose.onAllNodesWithTag("activity-row").onLast().performClick()
        waitForTag("activity-page")
        back()
        waitForTag("activities")
        val after = compose.onAllNodesWithTag("activity-row").onFirst().fetchSemanticsNode()
        assertEquals(shown, after.config[androidx.compose.ui.semantics.SemanticsProperties.Text].first().text)
        assertEquals(top, after.boundsInRoot.top, 2f)
    }
}
