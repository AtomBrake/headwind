package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.IOException
import java.lang.reflect.Proxy
import java.util.UUID

/** Preferences that are only a map. */
internal class MemoryPrefs(private val kept: MutableMap<String, Any?> = mutableMapOf()) : SharedPreferences by unused() {
    override fun contains(key: String) = key in kept
    override fun getString(key: String, other: String?) = kept[key] as String? ?: other
    override fun getInt(key: String, other: Int) = kept[key] as Int? ?: other
    override fun getBoolean(key: String, other: Boolean) = kept[key] as Boolean? ?: other
    override fun edit(): SharedPreferences.Editor = object : SharedPreferences.Editor by unused() {
        override fun putString(key: String, value: String?) = apply { kept[key] = value }
        override fun putInt(key: String, value: Int) = apply { kept[key] = value }
        override fun putBoolean(key: String, value: Boolean) = apply { kept[key] = value }
        override fun remove(key: String) = apply { kept -= key }
        override fun apply() = Unit
    }

    companion object {
        inline fun <reified T> unused(): T =
            Proxy.newProxyInstance(T::class.java.classLoader, arrayOf(T::class.java)) { _, method, _ -> error("${method.name} isn't in this test") } as T
    }
}

/** The cases of PhoneRideRecorderTests, TimedSessionTests and SportStorageTests of the iPhone that are about the phone's recorder. */
class RideRecorderTest {
    @get:Rule val folder = TemporaryFolder()
    private val file by lazy { folder.root.resolve("in progress.jsonl") }
    private val journal by lazy { RideJournal(file) }
    private var now = START
    private val sent = mutableListOf<LiveUpdate>()
    private val gps = object : LocationFeed {
        var on = false
        override fun start(background: Boolean) { on = true }
        override fun stop() { on = false }
    }

    private fun recorder(prefs: SharedPreferences = MemoryPrefs(), scope: CoroutineScope = CoroutineScope(Dispatchers.Unconfined)) =
        RideRecorder(journal, RecordChoices(prefs), scope, gps, { now }, { 80 }, { sent += it })

    private fun RideRecorder.ride(points: List<RidePoint>) = points.forEach { now = it.time; received(it) }
    private fun crashed(sport: Sport = Sport.Ride) = track(10).also { journal.begin(START, sport, null, null, UUID.randomUUID()); it.forEach(journal::append) }
    private val keep = { gpx: ByteArray?, summary: RideSummary, id: UUID -> Triple(gpx, summary, id) }
    private val full = { _: ByteArray?, _: RideSummary, _: UUID -> throw AppError.Storage(IOException("disk full")) }

    @Test fun aRideFromStartToFinish() {
        val r = recorder()
        r.warmUp()
        assertTrue(gps.on && !r.gpsReady)
        r.received(track(1)[0])
        assertTrue(r.gpsReady && r.fixes == 0)
        now += 10_000
        assertFalse(r.gpsReady)                                      // that one is old now
        now = START
        r.start(bike = 3, kit = 4)
        val id = r.recordingId
        r.ride(track(61))
        assertEquals(60.0, r.elapsedS, 0.0)
        assertEquals(61, r.fixes)
        val (gpx, summary, kept) = r.finish(keep)
        assertEquals(id, kept)
        assertEquals(3 to null, summary.bikeId to summary.kitId)
        assertEquals(300.0, summary.distance, 1.0)
        assertTrue("<type>cycling</type>" in gpx!!.decodeToString())
        assertFalse(r.isRecording || journal.exists)
        assertTrue("the map still shows the position", gps.on)
        r.coolDown()
        assertFalse(gps.on)
    }

    @Test fun aPauseKeepsTheTimeAndTheTrackOut() {
        val r = recorder()
        r.start()
        r.ride(track(11))
        r.pause()
        now += 600_000
        assertEquals(10.0, r.elapsedS, 0.0)
        r.received(track(1, now)[0])
        assertEquals(11, r.fixes)
        r.resume()
        r.ride(track(11, now, lat = 51.52))
        assertEquals(20.0, r.elapsedS, 0.0)
        assertEquals(listOf(11, 11), r.tracker.segments.map { it.size })
        assertEquals(listOf(11, 11), journal.load()!!.segments.map { it.size })
        assertEquals(100.0, r.tracker.distance, 1.0)
    }

    @Test fun withoutATrackItGoesOnRecording() {
        val r = recorder()
        r.start()
        assertThrows(AppError.Validation::class.java) { r.finish(keep) }
        assertTrue(r.isRecording && journal.exists)
        r.ride(track(5))
        assertThrows(AppError.Storage::class.java) { r.finish(full) }
        assertTrue(r.isRecording && journal.load()!!.segments[0].size == 5)
        r.discard()
        assertFalse(r.isRecording || journal.exists)
    }

    @Test fun aTimedSessionNeedsAMinute() {
        val r = recorder()
        r.choose(Sport.Strength)
        r.start(bike = 2)
        assertFalse(gps.on)
        now += 59_000
        assertThrows(AppError.Validation::class.java) { r.finish(keep) }
        assertTrue(r.isRecording)
        now += 1000
        val (gpx, summary) = r.finish(keep)
        assertNull(gpx)
        assertEquals(Triple(60.0, Sport.Strength, null), Triple(summary.movingS, summary.sport, summary.bikeId))
    }

    @Test fun aTimedSessionNotesItsTimeInTheJournal() = runTest {
        val r = recorder(scope = TestScope(testScheduler))
        r.choose(Sport.Yoga)
        r.start()
        now += 90_000
        testScheduler.advanceTimeBy(RideRecorder.NOTE_MS + 1)
        assertEquals(90.0, journal.load()!!.activeS!!, 0.0)
        r.discard()
    }

    @Test fun oneThatWasCutOffStaysUntilItIsSaved() {
        crashed(Sport.Hike)
        val r = recorder()
        assertNotNull(r.recovered)
        r.start()                                                    // the new journal would replace it
        assertFalse(r.isRecording)
        assertThrows(AppError.Storage::class.java) { r.saveRecovered(full) }
        assertNotNull(r.recovered)
        assertEquals(10, journal.load()!!.segments[0].size)
        val id = r.recovered!!.id
        val (gpx, summary, kept) = r.saveRecovered(keep)
        assertEquals(id to Sport.Hike, kept to summary.sport)
        assertTrue("<type>hiking</type>" in gpx!!.decodeToString() && "Hike</name>" in gpx.decodeToString())
        assertTrue(r.recovered == null && !journal.exists)
        assertEquals("the server hears that it ended", id to false, sent.last().recording to sent.last().riding)
    }

    @Test fun startSavesOneThatWasCutOffFirst() {
        crashed()
        val saved = mutableListOf<UUID>()
        val r = recorder()
        val old = r.recovered!!.id
        assertThrows(AppError.Storage::class.java) { r.startAfterSaving(emptyList(), emptyList(), keep = full) }
        assertFalse(r.isRecording)
        r.startAfterSaving(listOf(Bike(7, "Roadie", isDefault = true)), emptyList()) { _, s, id -> saved += id; SavedRide(id, s) }
        assertEquals(listOf(old), saved)
        assertTrue(r.isRecording && r.recovered == null && r.recordingId != old)
        r.ride(track(3))
        assertEquals(7, journal.load()!!.bikeId)
    }

    @Test fun onlyAnUnfinishedOneIsOffered() {
        val first = recorder()
        first.choose(Sport.Yoga)
        first.start()
        journal.note(now, 600.0)
        assertEquals(first.recordingId, recorder().recovered?.id)       // as if the app had stopped there
        first.discard()
        assertNull(recorder().recovered)
    }

    @Test fun eachSportRemembersItsBikeAndKit() {
        val prefs = MemoryPrefs()
        val r = recorder(prefs)
        assertEquals(Sport.Ride, r.sport)
        r.choose(Sport.EBike)
        r.chooseBike(4)
        r.choose(Sport.Walk)
        r.chooseKit(6)
        assertEquals(null to 6, r.chosenBike to r.chosenKit)
        val next = recorder(prefs)
        assertEquals(Sport.Walk to 6, next.sport to next.chosenKit)
        next.choose(Sport.EBike)
        assertEquals(4 to null, next.chosenBike to next.chosenKit)
        next.choose(Sport.PoolSwim)                                  // the phone doesn't record it
        assertEquals(Sport.EBike, next.sport)
    }

    @Test fun duringARecordingTheSportStays() {
        val r = recorder()
        r.start()
        r.choose(Sport.Run)
        r.chooseBike(9)
        assertEquals(Sport.Ride to null, r.sport to r.chosenBike)
    }

    @Test fun theServerHearsWhereItIsEach15Seconds() {
        val r = recorder()
        r.start()
        r.ride(track(31))
        assertEquals("start, 15 s and 30 s", 3, sent.size)
        val json = sent.last().json
        assertEquals("riding", json.string("state"))
        assertEquals("Ride", json.string("sport"))
        assertEquals("30", json.string("elapsed_s"))
        assertEquals("80", json.string("battery_pct"))
        assertEquals("${r.recordingId}", json.string("recording"))
        assertTrue("lat" in json && "lng" in json && "speed_mps" in json && "accuracy_m" in json)
        val id = r.recordingId
        r.discard()
        assertEquals("idle", sent.last().json.string("state"))
        assertEquals(id, sent.last().recording)
        assertFalse("lat" in sent.last().json)
    }

    private fun kotlinx.serialization.json.JsonObject.string(key: String) = (get(key) as kotlinx.serialization.json.JsonPrimitive).content
}
