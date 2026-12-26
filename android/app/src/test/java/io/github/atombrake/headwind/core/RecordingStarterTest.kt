package io.github.atombrake.headwind.core

import io.github.atombrake.headwind.core.RecordingStarter.Outcome
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.util.UUID

/** The same cases as ios/HeadwindTests/RecordingStarterTests.swift. */
class RecordingStarterTest {
    @get:Rule val folder = TemporaryFolder()
    private val journal by lazy { RideJournal(folder.root.resolve("journal.jsonl")) }

    private inner class Parts(paired: Boolean = true, location: Boolean = true) {
        val session = Session(MemoryPairingStore(if (paired) Pairing("http://localhost:9", "hw_TestOnlyNotARealToken0123456789abcdefghij") else null), null)
        val recorder = RideRecorder(journal, RecordChoices(MemoryPrefs()), CoroutineScope(Dispatchers.Unconfined))
        val rides = RideStore(folder.root.resolve("rides"), session)
        var uploads = 0
        var links = 0
        val starter = RecordingStarter(recorder, rides, session, { location }, { uploads++ }, { links++ })
    }

    @Test fun itStartsTheChosenSport() {
        val p = Parts()
        assertEquals(Outcome.Started, p.starter.start(Sport.Yoga))
        assertTrue(p.recorder.isRecording && p.recorder.sport == Sport.Yoga)
        assertEquals("a timed session has no position to share", 0, p.links)
        p.recorder.discard()
        assertEquals(Outcome.Started, p.starter.start(Sport.Run))
        assertEquals(1, p.links)
    }

    @Test fun theRecordingKnowsItsPlannedWorkout() {
        val p = Parts()
        val starter = RecordingStarter(p.recorder, p.rides, p.session, workoutFor = { if (it == Sport.Yoga) 7 else null })
        assertEquals(Outcome.Started, starter.start(Sport.Yoga))
        journal.note(START + 120_000, 120.0)
        assertEquals(7, journal.load()!!.summary.workoutId)
        p.recorder.discard()
        starter.start(Sport.Strength)
        journal.note(START + 120_000, 120.0)
        assertNull(journal.load()!!.summary.workoutId)
    }

    @Test fun aRecordingUnderWayGoesOn() {
        val p = Parts()
        p.starter.start(Sport.Strength)
        val id = p.recorder.recordingId
        assertEquals(Outcome.AlreadyRecording, p.starter.start(Sport.Yoga))
        p.recorder.pause()
        assertEquals(Outcome.AlreadyRecording, p.starter.start(Sport.Strength))
        assertEquals(RideRecorder.State.Paused, p.recorder.state)
        assertEquals(id to Sport.Strength, p.recorder.recordingId to p.recorder.sport)
        assertTrue(p.rides.rides.isEmpty())
    }

    @Test fun oneThatWasCutOffIsSavedFirst() {
        val old = UUID.randomUUID()
        journal.begin(START, Sport.Hiit, null, null, old)
        journal.note(START + 600_000, 600.0)
        val p = Parts()
        assertEquals(Outcome.Started, p.starter.start(Sport.Yoga))
        assertEquals(listOf(old) to 1, p.rides.rides.map { it.id } to p.uploads)
        assertNotEquals(old, p.recorder.recordingId)
    }

    @Test fun withoutAPairingOrForASwimNothingStarts() {
        val unpaired = Parts(paired = false)
        assertEquals(Outcome.NotPaired, unpaired.starter.start(Sport.Yoga))
        assertNull("nothing is left to say after it is paired", unpaired.starter.problem)
        val p = Parts()
        assertEquals(Outcome.Failed, p.starter.start(Sport.PoolSwim))
        assertNotNull(p.starter.problem)
        p.starter.start(Sport.Yoga)
        assertNull(p.starter.problem)
    }

    @Test fun withoutTheLocationTheRecordScreenAsks() {
        val p = Parts(location = false)
        assertEquals(Outcome.NeedsLocation, p.starter.start(Sport.Hike))
        assertFalse(p.recorder.isRecording)
        assertEquals(Sport.Hike, p.recorder.sport)
        assertEquals(Outcome.Started, p.starter.start(Sport.Yoga))
    }
}
