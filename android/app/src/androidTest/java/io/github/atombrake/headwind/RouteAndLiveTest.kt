package io.github.atombrake.headwind

import android.accessibilityservice.AccessibilityService
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import io.github.atombrake.headwind.core.ContactList
import io.github.atombrake.headwind.core.FollowRoute
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.route
import io.github.atombrake.headwind.core.routes
import io.github.atombrake.headwind.ui.StartRecordingActivity
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonElement
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import kotlin.math.cos
import kotlin.math.hypot

/** Follow a route, the live link, contacts, and a start from outside the app: RouteFollowUITests and the parts of the others that Android has. */
class RouteAndLiveTest : RecordTestBase() {
    @After fun asItWas() {
        if (argument("hw_record") == null) return
        instrumentation.runOnMainSync {
            app.routes.choose(null)
            app.live.problem = null
            app.live.setDefault(false)
        }
        runBlocking { api.get<ContactList>("contacts").contacts.filter { it.email == MAIL }.forEach { api.delete<JsonElement>("contacts/${it.id}") } }
    }

    /** Along the line, a fix each [metres]. */
    private fun ride(route: FollowRoute, from: Double, to: Double, metres: Double = 12.0) {
        var at = from
        while (at < to) {
            val i = route.line.indexOfFirst { it[2] >= at }.coerceAtLeast(1)
            val (a, b) = route.line[i - 1] to route.line[i]
            val part = if (b[2] > a[2]) (at - a[2]) / (b[2] - a[2]) else 0.0
            fix(a[0] + (b[0] - a[0]) * part, a[1] + (b[1] - a[1]) * part)
            at += metres
        }
    }

    @Test fun aRideFollowsARouteAndLeavesIt() {
        val (first, whole) = runBlocking { api.routes(Sport.Ride).firstOrNull()?.let { it to api.route(it.id, Sport.Ride) } } ?: return assumeTrue("no routes", false)
        waitForTag("route-picker").performScrollTo().performClick()
        waitForTag("route-search").performTextInput(first.name)
        waitForTag("route-${first.id}").performClick()
        waitForTag("route-clear")
        assertEquals(first.id, app.routes.chosen?.id)

        ride(whole, 0.0, 20.0)
        waitForTag("start-ride").performScrollTo().performClick()
        waitForTag("route-progress")
        ride(whole, 20.0, 90.0)
        waitForText("To go")
        val done = app.guide.progress!!.done!!
        assertTrue("$done m", done in 40.0..110.0)
        assertFalse(has("route-off"))
        // Away from it at a right angle, 12 m each second: the recorder leaves out a jump
        val (a, b) = whole.line.first { it[2] >= 90.0 }.let { b -> whole.line[whole.line.indexOf(b) - 1] to b }
        val (north, east) = b[0] - a[0] to (b[1] - a[1]) * cos(Math.toRadians(a[0]))
        val step = 12 / 111_195.0 / hypot(north, east)
        repeat(20) { fix(b[0] - east * step * it, b[1] + north * step * it / cos(Math.toRadians(a[0]))) }
        waitForTag("route-off")
        waitForTag("finish-ride").performScrollTo().performClick()
        waitForTag("discard-ride").performClick()
        waitForText("Follow a route")
        assertNull("the next ride does not start off the route", app.routes.chosen)
    }

    @Test fun shareLiveLocationGivesALinkOrSaysWhyNot() {
        if (session.movedServer != null) waitForText("Not now").performClick()      // the server has an outside address, and the test uses another
        waitForTag("share-live").performScrollTo().assertIsOff().performClick()
        waitForTag("share-live").assertIsOn()
        move(1)
        waitForTag("start-ride").performScrollTo().performClick()
        compose.waitUntil(15_000) { app.live.problem != null || app.live.current != null }
        assertEquals(RideRecorder.State.Recording, app.recorder.state)
        if (app.live.problem != null) {                                 // a server with no outside address
            waitForText("The recording continues without the link.", part = true)
            compose.onNodeWithText("OK").performClick()
            waitForTag("share-live").assertIsOff()
            return
        }
        assertTrue(app.live.isSharing(app.recorder.recordingId))
        // The app opens the share sheet of Android at its next frame, and frames come only while the test waits for the page
        runCatching { compose.waitForIdle() }
        Thread.sleep(3000)
        assertTrue("the share sheet", instrumentation.uiAutomation.rootInActiveWindow?.packageName != context.packageName)
        instrumentation.uiAutomation.performGlobalAction(AccessibilityService.GLOBAL_ACTION_BACK)
        compose.waitUntil(15_000) { runCatching { has("live-link") }.getOrDefault(false) }
        waitForTag("stop-sharing").performScrollTo().performClick()
        compose.waitUntil(15_000) { app.live.current == null }
        waitForTag("share-live").assertIsOff()
    }

    @Test fun aContactIsAddedChangedAndRemoved() {
        tab("Settings")
        waitForTag("settings-live-contacts").performScrollTo().performClick()
        waitForTag("contact-add").performScrollTo().performClick()
        waitForTag("contact-name").performTextInput("Test contact")
        waitForTag("contact-email").performTextInput(MAIL)
        waitForTag("contact-save").performClick()
        waitForText("Test contact")
        val c = runBlocking { api.get<ContactList>("contacts") }.contacts.single { it.email == MAIL }
        assertTrue(c.liveLinks)
        waitForTag("contact-${c.id}").performScrollTo().assertIsOn().performClick()
        waitForTag("contact-safety-${c.id}").performScrollTo().performClick()
        fun there() = runBlocking { api.get<ContactList>("contacts") }.contacts.firstOrNull { it.id == c.id }
        compose.waitUntil(10_000) { there()?.let { !it.liveLinks && it.safetyAlerts != c.safetyAlerts } == true }
        waitForTag("contact-remove-${c.id}").performScrollTo().performClick()
        waitForTag("contact-remove-yes").performClick()
        compose.waitUntil(10_000) { !shows("Test contact") && there() == null }
        back()
        waitForTag("settings-share-live").performScrollTo().assertIsOff().performClick()
        compose.waitUntil(5000) { app.live.byDefault && app.live.wanted }
    }

    /** The app goes to the back for a moment, when no page is there to look at. */
    private fun startOutside(sport: Sport?) {
        context.startActivity(StartRecordingActivity.intent(context, sport))
        compose.waitUntil(15_000) { runCatching { app.recorder.isRecording && has("ride-elapsed") }.getOrDefault(false) }
    }

    @Test fun aShortcutStartsItsSportAndNeverChangesOneThatRuns() {
        tab("Settings")
        startOutside(Sport.Yoga)
        assertEquals(Sport.Yoga, app.recorder.sport)
        val id = app.recorder.recordingId
        tab("Activities")
        startOutside(Sport.Run)
        waitFor(hasText("Yoga"))
        assertEquals(id to Sport.Yoga, app.recorder.recordingId to app.recorder.sport)
        compose.onNodeWithTag("finish-ride").performClick()
        waitForTag("discard-ride").performClick()
        waitForTag("start-ride")
        startOutside(null)                                              // the tile: the last sport
        assertEquals(Sport.Yoga, app.recorder.sport)
    }

    private companion object {
        const val MAIL = "headwind-ui-test@example.com"
    }
}
