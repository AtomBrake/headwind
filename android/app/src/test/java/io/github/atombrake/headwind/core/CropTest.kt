package io.github.atombrake.headwind.core

import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** Where an activity is cut (CropEnds, for GET /api/v1/activities/<id>/crop): the same cases as CropTests.swift in the iPhone app. */
class CropTest {
    private inline fun <reified T> decode(json: String): T = ApiClient.reply(json.toByteArray(), 200, serializer<T>())

    /** Out along a road for 100 s and back on it, a point each 10 s, at 10 m/s, started at 23:59:00. */
    private fun ends(): CropEnds {
        val t = (0..20).map { it * 10 }
        val ll = t.map { if (it <= 100) it * 10 else (200 - it) * 10 }.joinToString(",") { "[${51 + it / 111_195.0}, -1.0]" }
        return CropEnds(decode("""{"t": $t, "ll": [$ll], "d": ${t.map { it * 10 }}, "v": null, "hr": null,
            "first": 0, "last": 200, "start": 0, "end": 200, "min_s": 10, "clock_s": 86340}"""))
    }

    @Test fun theEndsStayInsideAndApart() {
        var e = ends()
        assertFalse(e.cutsSomething)
        assertEquals(0.0, e.moved(CropEnd.Start, -5.0).start, 0.0)
        e = e.moved(CropEnd.End, 150.4)
        assertEquals(150.0, e.end, 0.0)
        assertTrue(e.cutsSomething)
        e = e.moved(CropEnd.Start, 199.0)
        assertEquals(140.0, e.start, 0.0)
        assertEquals(150.0, e.moved(CropEnd.End, 0.0).end, 0.0)
        assertEquals(200.0, e.moved(CropEnd.End, 900.0).end, 0.0)
    }

    @Test fun itSaysWhatIsCutAndKept() {
        var e = ends()
        val metres = { m: Double -> "${m.toInt()} m" }
        assertEquals("Nothing to cut off yet: 2000 m in 3:20.", e.summary(metres))
        e = e.moved(CropEnd.Start, 65.0)
        assertEquals("Cuts off the first 1:05. Keeps 1350 m in 2:15.", e.summary(metres))
        e = e.moved(CropEnd.End, 180.0)
        assertEquals("Cuts off the first 1:05 and the last 0:20. Keeps 1150 m in 1:55.", e.summary(metres))
        assertEquals("23:59:00", e.clock(0.0))
        assertEquals("00:00:05", e.clock(65.0))
    }

    @Test fun theLineIsCutBetweenThePoints() {
        val line = ends().line(5.0, 25.0)
        assertEquals(4, line.size)
        assertEquals(50.0, (line[0][0] - 51) * 111_195, 0.1)
        assertEquals(250.0, (line[3][0] - 51) * 111_195, 0.1)
        assertTrue(ends().line(10.0, 10.0).isEmpty())
    }

    @Test fun aDragOnTheMapStaysOnItsOwnPassOfTheRoad() {
        val e = ends()
        val lat = 51 + 300 / 111_195.0                      // passed at 30 s and at 170 s
        assertEquals(30.0, e.secondNear(CropEnd.Start, lat, -1.0001, 20.0)!!, 0.0)
        assertEquals(170.0, e.secondNear(CropEnd.End, lat, -1.0001, 20.0)!!, 0.0)
        assertEquals(30.0, e.moved(CropEnd.End, 40.0).secondNear(CropEnd.End, lat, -1.0001, 20.0)!!, 0.0)
    }

    @Test fun withoutATrackThereIsNoMap() {
        val e = CropEnds(decode("""{"t": [0, 60, 120], "ll": null, "d": null, "v": null, "hr": [100, null, 120],
            "first": 0, "last": 120, "start": 0, "end": 120, "min_s": 10, "clock_s": 0}"""))
        assertNull(e.place(0.0))
        assertNull(e.secondNear(CropEnd.Start, 0.0, 0.0, 9.0))
        assertEquals("Nothing to cut off yet: 2:00.", e.summary { "$it" })
    }

    @Test fun theAnalysisButtonNeedsApi25TheCoachAndAProvider() {
        assertTrue(PingInfo(api = 25, ai = true).canWriteAnalysis)
        assertFalse(PingInfo(api = 24, ai = true).canWriteAnalysis)
        assertFalse(PingInfo(api = 25, ai = false).canWriteAnalysis)
        assertFalse(PingInfo(api = 25, ai = true, featuresOff = listOf("coach")).canWriteAnalysis)
    }
}
