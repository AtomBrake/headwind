package io.github.atombrake.headwind

import android.Manifest
import android.app.NotificationManager
import android.location.Location
import android.location.LocationManager
import android.os.Build
import android.os.ParcelFileDescriptor
import android.os.SystemClock
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.lifecycle.Lifecycle
import androidx.test.platform.app.InstrumentationRegistry
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.SavedRide
import io.github.atombrake.headwind.core.Sport
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonElement
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Test

/** The Android side of RecordRideUITests, with positions from the test in place of the GPS. It makes activities on the server, and deletes them. */
class RecordTest : LiveServerTest() {
    private val app get() = compose.activity.application as HeadwindApplication
    private val instrumentation = InstrumentationRegistry.getInstrumentation()
    private val context = instrumentation.targetContext
    private val gps = context.getSystemService(LocationManager::class.java)
    private val made = mutableListOf<String>()
    private var step = 0

    private fun shell(command: String): String =
        ParcelFileDescriptor.AutoCloseInputStream(instrumentation.uiAutomation.executeShellCommand(command)).use { it.readBytes().decodeToString() }

    @Before fun aGpsOfItsOwn() {
        assumeTrue("Set hw_record=1 with a test server that may get recordings", argument("hw_record") != null)
        instrumentation.uiAutomation.grantRuntimePermission(context.packageName, Manifest.permission.ACCESS_FINE_LOCATION)
        if (Build.VERSION.SDK_INT >= 33) instrumentation.uiAutomation.grantRuntimePermission(context.packageName, Manifest.permission.POST_NOTIFICATIONS)
        shell("appops set ${context.packageName} android:mock_location allow")
        gps.addTestProvider(LocationManager.GPS_PROVIDER, false, true, false, false, true, true, true, 1, 1)
        gps.setTestProviderEnabled(LocationManager.GPS_PROVIDER, true)
        tab("Record")
        waitForTag("record-page")
    }

    @After fun nothingStays() {
        if (argument("hw_record") == null) return
        compose.runOnUiThread { app.recorder.discard(); app.recorder.choose(Sport.Ride) }
        runCatching { gps.removeTestProvider(LocationManager.GPS_PROVIDER) }
        runBlocking { made.forEach { api.delete<JsonElement>("activities/$it") } }
        compose.runOnUiThread { app.rides.rides.forEach(app.rides::delete) }
    }

    /** North at 5 m/s, a fix each second. */
    private fun move(seconds: Int) = repeat(seconds) {
        gps.setTestProviderLocation(LocationManager.GPS_PROVIDER, Location(LocationManager.GPS_PROVIDER).apply {
            latitude = 51.5 + step++ * 5 / 111_195.0
            longitude = -0.1
            altitude = 30.0
            accuracy = 4f
            speed = 5f
            time = System.currentTimeMillis()
            elapsedRealtimeNanos = SystemClock.elapsedRealtimeNanos()
        })
        Thread.sleep(1000)
    }

    /** "Ride | 0.1 km · 18.0 km/h | Pause", or null without one. */
    private fun notification(): String? = context.getSystemService(NotificationManager::class.java).activeNotifications.firstOrNull()?.notification?.let { n ->
        listOf(n.extras.getCharSequence("android.title"), n.extras.getCharSequence("android.text"), n.actions?.joinToString { it.title }).joinToString(" | ")
    }

    private fun uploaded(): SavedRide {
        compose.waitUntil(30_000) { app.rides.rides.firstOrNull()?.status == SavedRide.Status.Uploaded }
        return app.rides.rides.first().also { made += it.serverId!! }
    }

    private fun pick(sport: Sport) {
        waitForTag("sport-picker").performClick()
        waitFor(hasText(Sport.Treadmill.title))                         // only in the menu
        val named = compose.onAllNodes(hasText(sport.title))
        named[named.fetchSemanticsNodes().lastIndex].performClick()
        compose.waitUntil(5000) { app.recorder.sport == sport }
    }

    @Test fun aRideWithAPauseAndAnotherAppInFront() {
        pick(Sport.Ride)
        move(2)
        waitForText("GPS ready")
        compose.onNodeWithTag("start-ride").performClick()
        waitForTag("ride-elapsed")
        move(4)
        assertTrue("${notification()}", notification().orEmpty().let { it.startsWith("Ride | ") && it.endsWith("Pause") })
        val before = app.recorder.fixes
        assertTrue("$before fixes", before >= 3)
        compose.activityRule.scenario.moveToState(Lifecycle.State.CREATED)
        move(4)
        assertTrue("fixes come with another app in front", app.recorder.fixes >= before + 3)
        compose.activityRule.scenario.moveToState(Lifecycle.State.RESUMED)
        waitForTag("pause-ride").performClick()
        waitForTag("resume-ride")
        compose.waitUntil(5000) { notification()?.contains("Paused at") == true }
        val paused = app.recorder.fixes
        move(2)
        assertEquals(paused, app.recorder.fixes)
        compose.activityRule.scenario.recreate()                        // the phone is turned
        waitForTag("resume-ride").performClick()
        move(3)
        compose.onNodeWithTag("finish-ride").performClick()
        waitForText("Finish this ride?")
        waitForTag("save-ride").performClick()
        waitForTag("ride-saved")
        val ride = uploaded()
        waitForText("Uploaded to Headwind")
        compose.onNodeWithText("Done").performClick()
        compose.waitUntil(5000) { notification() == null }
        val there = runBlocking { api.get<ActivityDetail>("activities/${ride.serverId}") }
        assertEquals(ride.name to "Ride", there.name to there.sport)

        compose.onNodeWithTag("recordings").performClick()
        waitForText(ride.name)
        waitForTag("menu-${ride.id}").performClick()
        waitForText("Share GPX")
        waitForText("Delete").performClick()
        waitForText("The activity stays on the server.")
        compose.onNodeWithText("Delete").performClick()
        waitForText("No recordings yet")
        back()
        waitForTag("start-ride")
    }

    @Test fun aTimedSessionHasNoMapAndNeedsAMinute() {
        pick(Sport.Yoga)
        waitForText("Time only, no GPS")
        assertFalse(has("record-map"))
        compose.onNodeWithTag("start-ride").performClick()
        waitForTag("ride-elapsed")
        compose.waitUntil(5000) { notification()?.startsWith("Yoga | ") == true }
        compose.onNodeWithTag("finish-ride").performClick()
        waitForTag("save-ride").performClick()
        waitForText("too short to save", part = true)
        compose.onNodeWithText("OK").performClick()
        assertEquals(RideRecorder.State.Recording, app.recorder.state)
        compose.onNodeWithTag("finish-ride").performClick()
        waitForTag("discard-ride").performClick()
        waitForTag("start-ride")
        assertTrue(app.rides.rides.isEmpty())
    }

    @Test fun unpairedDuringAWalkFinishStaysThere() {
        pick(Sport.Walk)
        compose.onNodeWithTag("start-ride").performClick()
        waitForTag("ride-elapsed")
        move(4)
        compose.runOnUiThread { session.unpair() }
        waitForText("Not paired with a server", part = true)
        compose.onNodeWithTag("finish-ride").performClick()
        waitForTag("save-ride").performClick()
        compose.waitUntil(5000) { app.rides.rides.size == 1 }
        val walk = app.rides.rides.single()
        assertEquals(SavedRide.Status.Pending, walk.status)
        assertNotNull("it waits for the server that it was made under", walk.server)
        compose.runOnUiThread { runBlocking { session.pair(pairing) } }
        uploaded()
    }
}
