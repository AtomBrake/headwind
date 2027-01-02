package io.github.atombrake.headwind.core

import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The same point on all the charts of an activity and on its map (api 42), as ChartPlaceTests of the iPhone app. */
class ChartPlaceTest {
    private fun decode(text: String): ActivityDetail = ApiClient.reply(text.encodeToByteArray(), 200, serializer<ActivityDetail>())

    @Test fun theNearestValue() {
        val values = listOf(0.0, 10.0, 20.0, 40.0)
        assertEquals(listOf(0, 0, 1, 2, 3, 3), listOf(-5.0, 5.0, 6.0, 20.0, 31.0, 90.0).map { ChartPlace.nearest(values, it) })
        assertNull(ChartPlace.nearest(emptyList(), 1.0))
    }

    @Test fun aPointIsTheSameMomentOnEachChartAndOnTheMap() {
        // Three readings at 50 m, while the athlete stood still: only the place tells them from each other
        val d = decode("""{"id": "a", "track": [[51.0, -3.0], [51.1, -3.0], [51.2, -3.0]], "track_i": [0, 20, 40], "series": {
            "elevation": [{"d": 0, "v": 5, "i": 0}, {"d": 50, "v": 6, "i": 10}, {"d": 50, "v": 7, "i": 20}, {"d": 50, "v": 8, "i": 30}, {"d": 90, "v": 9, "i": 40}],
            "heartrate": [{"d": 0, "v": 100, "i": 0}, {"d": 50, "v": 130, "i": 21}, {"d": 90, "v": 150, "i": 40}]}}""")
        val at = d.series!!.elevation!![2].place
        assertEquals(20.0, at, 0.0)
        assertEquals(130.0, ChartPlace.on(d.series.heartrate!!, at)!!.v, 0.0)
        assertEquals(listOf(51.1, -3.0), d.spot(at))
        assertTrue(ChartPlace.hasDistance(d.series.elevation))
    }

    @Test fun noPointPastTheEndsOrInAGap() {
        val points = ((0..50) + (150..200)).map { ActivityDetail.Point(it * 3.0, 1.0, it.toDouble()) }
        assertEquals(50.0, ChartPlace.on(points, 51.0)!!.place, 0.0)
        assertNull(ChartPlace.on(points, 100.0))
        assertNull(ChartPlace.on(points, 260.0))
        assertNull(ChartPlace.on(emptyList(), 1.0))
    }

    @Test fun anOlderServerHasTheDistanceAndNoPlaceOnTheMap() {
        val d = decode("""{"id": "a", "track": [[51.0, -3.0], [51.1, -3.0]], "series": {"elevation": [{"d": 0, "v": 5}, {"d": 50, "v": 6}]}}""")
        assertEquals(50.0, d.series!!.elevation!![1].place, 0.0)
        assertNull(d.spot(50.0))
        assertTrue(ChartPlace.hasDistance(d.series.elevation))
        assertFalse(ChartPlace.hasDistance(listOf(ActivityDetail.Point(0.0, 90.0, 0.0), ActivityDetail.Point(4.0, 95.0, 4.0))))
    }

    @Test fun whereEachWasInTheComparison() {
        val sam = Together.Person("sams", track = listOf(listOf(51.0, -3.0), listOf(51.1, -3.0)), trackS = listOf(600.0, 660.0))
        val t = Together(people = listOf(sam))
        assertEquals(listOf(51.1, -3.0), t.spot(sam, 640.0))
        assertEquals(listOf(51.0, -3.0), t.spot(sam, 545.0))
        assertNull(t.spot(sam, 500.0))                                      // more than a minute before the start
        assertNull(t.spot(Together.Person("none"), 600.0))
    }
}
