package io.github.atombrake.headwind.core

import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.util.Locale

/** GET /api/v1/activities/<id>'s findings (api 9), as routes/api_v1._findings and services/elevation.finding write them; as FindingTests on iOS. */
class FindingTest {
    private inline fun <reified T> decode(json: String): T = ApiClient.reply(json.encodeToByteArray(), 200, serializer<T>())

    private val waiting = """
        {"id": "s", "own": true, "findings": [{"kind": "climb", "waiting": true, "can_revert": false, "title": "This climb looks wrong",
          "text": "Flagged because the recording leaves the ground. Nothing changes until you choose.",
          "answers": [{"id": "stretches", "label": "Fix that stretch", "confirm": "Use the ground's heights where the recording left it?"},
                      {"id": "ground", "label": "Use the ground's heights", "confirm": "Use the ground's heights for this activity?"},
                      {"id": "keep", "label": "Keep what was recorded", "confirm": null}],
          "climb": {"recorded_m": 912.4, "map_m": 601.0, "patched_m": 608.3, "source": "recorded",
                    "stretches": [{"start_m": 7900.0, "end_m": 9100.0, "peak_m": 301.5, "extra_m": 600.2}]}}]}
    """

    @Test fun aWaitingClimbDecodesWithItsAnswers() {
        val f = decode<ActivityDetail>(waiting).findings!!.single()
        assertTrue(f.kind == "climb" && f.waiting && f.canRevert == false)
        assertEquals(listOf("stretches", "ground", "keep"), f.answers.map { it.id })
        assertNull(f.answers[2].confirm)
        val climb = f.climb!!
        assertEquals(912.4, climb.recordedM!!, 0.0)
        assertEquals(608.3, climb.patchedM!!, 0.0)
        assertEquals(7900.0, climb.stretches.single().startM, 0.0)
    }

    @Test fun anOlderServerOrAFriendsActivity() {
        assertNull(decode<ActivityDetail>("""{"id": "a"}""").findings)
        assertTrue(decode<ActivityDetail>("""{"id": "a", "own": false, "findings": []}""").findings!!.isEmpty())
    }

    @Test fun aKindThisAppDoesntKnowStillDecodes() {
        val f = decode<ActivityDetail>("""{"id": "a", "findings": [{"kind": "sport", "waiting": true, "title": "A run?",
            "answers": [{"id": "run", "label": "It was a run"}]}]}""").findings!!.single()
        assertTrue(f.climb == null && f.text == null && f.answers.single().label == "It was a run")
    }

    @Test fun theReplyToAnAnswer() {
        val reply = decode<FindingReply>("""{"id": "s", "elev_m": 608, "findings": [{"kind": "climb", "waiting": false, "can_revert": true,
            "title": "Heights partly from the map", "answers": [{"id": "revert", "label": "Use the recorded heights", "confirm": null}],
            "climb": {"recorded_m": 900, "map_m": 601.0, "source": "patched", "stretches": []}}]}""")
        assertEquals(608.0, reply.elevM!!, 0.0)
        assertEquals(listOf("revert"), reply.findings.single().answers.map { it.id })
    }

    @Test fun theStretchesInWordsAsTheWebSaysThem() {
        val before = Locale.getDefault()
        Locale.setDefault(Locale.UK)
        try {
            val one = Finding.Climb(912.0, 601.0, 608.0, "recorded", listOf(Finding.Stretch(7900.0, 9100.0, 301.5, 600.0)))
            assertEquals(
                "The recording leaves the ground from 7.9 to 9.1 km (up to 302 m above it). Replacing only that stretch with the ground's " +
                    "heights, and keeping the rest as recorded, makes the climb about 608 m.",
                FindingWords.stretches(one, Units("metric")),
            )
            val two = one.copy(stretches = listOf(Finding.Stretch(0.0, 400.0, -120.0), Finding.Stretch(7900.0, 9100.0, 301.5)))
            val words = FindingWords.stretches(two, Units("imperial"))!!
            assertTrue(words, words.startsWith("The recording leaves the ground from 0.0 to 0.2 mi (up to 394 ft below it) and from 4.9 to 5.7 mi"))
            assertTrue(words.contains("Replacing only those stretches"))
            assertNull(FindingWords.stretches(Finding.Climb(null, 601.0, null, "recorded"), Units("metric")))
        } finally {
            Locale.setDefault(before)
        }
    }
}
