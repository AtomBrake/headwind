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
          "text": "Headwind asks because the recording leaves the ground. Nothing changes until you answer.",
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
                "The recording leaves the ground from 7.9 to 9.1 km (302 m too high at the maximum, compared with the recording near it). " +
                    "If you use the ground's heights only for that stretch, and keep all other recorded heights, the climb is approximately 608 m.",
                FindingWords.stretches(one, Units("metric")),
            )
            val named = FindingWords.stretches(one, Units("metric"), listOf(Finding.Place("7.9 to 9.2 km", 7900.0, 9150.0)))!!     // as its button says
            assertTrue(named, named.startsWith("The recording leaves the ground from 7.9 to 9.2 km (302 m too high"))
            val two = one.copy(stretches = listOf(Finding.Stretch(0.0, 400.0, -120.0), Finding.Stretch(7900.0, 9100.0, 301.5)))
            val words = FindingWords.stretches(two, Units("imperial"))!!
            assertTrue(words, words.startsWith("The recording leaves the ground from 0.0 to 0.2 mi (394 ft too low at the maximum, compared with the recording near it) and from 4.9 to 5.7 mi"))
            assertTrue(words.contains("If you use the ground's heights only for those stretches"))
            assertNull(FindingWords.stretches(Finding.Climb(null, 601.0, null, "recorded"), Units("metric")))
        } finally {
            Locale.setDefault(before)
        }
    }

    @Test fun theLiftsPlacesAndChanges() {
        val d = decode<ActivityDetail>("""{"id": "u", "findings": [{"kind": "uplift", "waiting": true, "title": "This looks like an uplift day",
            "answers": [{"id": "uplift", "label": "Count it as an uplift day", "input": {"type": "lifts", "options": [{"t0": 522, "t1": 980, "gain_m": 240.4, "ticked": true}]}}],
            "uplift": {"snow": false, "climbs": [{"t0": 522, "t1": 980, "gain_m": 240.4, "secs": 370, "vam": 2300, "why": "fast", "lift": true}]},
            "show": [{"label": "+8:42", "from_d": 941, "to_d": 1380, "line": [[51.1, -3.2], [51.2, -3.2]]}]}],
            "changes": [{"id": 4, "kind": "distance", "what": "Distance taken from the GPS", "figures": [{"column": "distance", "label": "Distance",
              "before": "43.9 km", "after": "34.2 km"}], "note": "Done automatically", "undone": false, "can_undo": true, "blocked_by": null}]}""")
        val f = d.findings!!.single()
        val lift = f.answers.single().input!!.options!!.single()
        assertEquals("+8:42 · 240 m up in 6:10", FindingWords.lift(lift, f.uplift!!.climbs.single(), Units("metric")))
        assertEquals("faster than a person rides", FindingWords.why(f.uplift.climbs.single().why, snow = false))
        assertEquals(941.0, f.show!!.single().fromD, 0.0)
        assertTrue(d.changes!!.single().canUndo && d.changes.single().figures.single().after == "34.2 km")
    }

    @Test fun theShadedPartOfAChart() {
        val points = (0..100).map { ActivityDetail.Point(it * 10.0, 1.0) }
        fun span(from: Double, to: Double) = ChartSpan.of(Finding.Place("", from, to), points)
        assertEquals(0.2f to 0.4f, span(200.0, 400.0))
        assertEquals(0f, span(0.0, 0.0)!!.first, 1e-6f)          // one reading: wide enough to see, and inside the chart
        assertEquals(1f, span(900.0, 2000.0)!!.second, 0f)
        assertNull(span(1200.0, 1300.0))
    }

    @Test fun theToCheckList() {
        val page = decode<ToCheckPage>("""{"total": 2, "offset": 0, "counts": [{"kind": "climb", "n": 2, "text": "2 activities"}],
            "items": [{"id": "s", "name": "Spiky", "sport": "Ride", "date": "2021-04-18T12:00:00", "distance_m": 30000,
              "findings": [{"kind": "climb", "title": "This climb looks wrong", "says": null}]}]}""")
        assertEquals("Spiky", page.items.single().activity.title)
        assertEquals(2, page.counts.single().n)
    }
}
