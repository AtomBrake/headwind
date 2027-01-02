package io.github.atombrake.headwind.core

import io.github.atombrake.headwind.ui.PhotoPrep
import io.github.atombrake.headwind.ui.ZwiftWorldBox
import io.github.atombrake.headwind.ui.chartColours
import io.github.atombrake.headwind.ui.chartValue
import io.github.atombrake.headwind.ui.effortFigures
import io.github.atombrake.headwind.ui.gainedAndLost
import io.github.atombrake.headwind.ui.groupFigures
import io.github.atombrake.headwind.ui.segmentDetails
import io.github.atombrake.headwind.ui.segmentFigures
import io.github.atombrake.headwind.ui.segmentPeople
import io.github.atombrake.headwind.ui.stopPlace
import io.github.atombrake.headwind.ui.ticks
import io.github.atombrake.headwind.ui.timeTicks
import io.github.atombrake.headwind.ui.weightFigures
import io.github.atombrake.headwind.ui.weightRange
import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate
import java.time.ZoneId
import java.util.Locale

/** The words and the figures of the activity page, Today, Weight, Overview and the segment screen: the rules of the iPhone's screens. */
class ScreenRulesTest {
    private inline fun <reified T> decode(json: String): T = ApiClient.reply(json.encodeToByteArray(), 200, serializer<T>())
    private val uk = Locale.UK

    @Test fun onlyTheSportsOfTheseWeeksGetAColour() {
        val weeks = listOf(
            Overview.WeekAll("1–7 Dec", false, mapOf("ride" to Overview.GroupWeek(movingS = 3600.0))),
            Overview.WeekAll("8–14 Dec", true, mapOf("Yoga" to Overview.GroupWeek(movingS = 1800.0), "Kayak" to Overview.GroupWeek())),
        )
        assertEquals(mapOf("ride" to 0, "Yoga" to 1), chartColours(weeks, listOf("ride", "foot", "Kayak", "Yoga")))
    }

    @Test fun datesAreInWordsAndNeverMoveToADifferentDay() {
        val today = LocalDate.of(2026, 10, 20)
        assertEquals("Today", ActivityDates.dayTitle("2026-10-20", today, uk))
        assertEquals("Friday 16 October", ActivityDates.dayTitle("2026-10-16", today, uk))
        assertEquals("Mon 5 Oct", ActivityDates.weekday("2026-10-05", today, uk))
        assertEquals("Mon 6 Oct 2025", ActivityDates.weekday("2025-10-06", today, uk))
        assertTrue(ActivityDates.long("2026-10-20T18:30:00", uk).startsWith("Tuesday 20 October 2026 at 18:30"))
        assertEquals("", ActivityDates.long(null, uk))
        assertEquals("20 Oct 26", ActivityDates.short("2026-10-20", uk))                   // an effort's date has no time
    }

    @Test fun theTimeOfASyncIsInUtcAndShowsHere() {
        assertEquals("20 Oct 2026 at 09:00", ActivityDates.synced("2026-10-20 08:00:00", ZoneId.of("Europe/London"), uk))
        assertEquals("", ActivityDates.synced(null))
    }

    @Test fun aChangeInWeightHasItsSignAndNoneWhenItRoundsToNothing() {
        assertEquals("−1.4 lb", Units.weightChange(-1.4 / 2.20462, "stlb"))
        assertEquals("+0.3 kg", Units.weightChange(0.3, "kg"))
        assertEquals("0.0 kg", Units.weightChange(-0.04, "kg"))
        assertEquals("−0.1 kg", Units.weightChange(-0.0501, "kg"))
        assertEquals("84.5 kg", Units.weightAxis(84.5, "kg"))
        assertEquals("13st 3", Units.weightAxis(185.0, null))
        assertEquals("14st 0", Units.weightAxis(195.96, null))                             // not 13st 14
    }

    @Test fun ordinalsAndGaps() {
        assertEquals(listOf("1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "112th"), listOf(1, 2, 3, 4, 11, 12, 13, 21, 112).map(Units::ordinal))
        assertEquals("−1:10", Units.gap(-70.0))
        assertEquals("+0:45", Units.gap(45.0))
        assertEquals("±0:00", Units.gap(0.0))
    }

    @Test fun aGoalSaysWhatIsLeftOrHowManyInARow() {
        val today = decode<Today>("""{"date": "2026-10-20", "activity_goals": [
            {"id": 1, "title": "a", "status": "behind", "to_go_text": "12.4 mi", "days_left": 3},
            {"id": 2, "title": "b", "status": "behind", "to_go_text": "2 rides", "days_left": 1},
            {"id": 3, "title": "c", "status": "done", "streak": 2, "period": "week"}, {"id": 4, "title": "d", "status": "done", "streak": 0},
            {"id": 5, "title": "e", "status": "done", "streak": 0, "rolling": true},
            {"id": 6, "title": "f", "status": "behind", "to_go_text": "2 rides", "days_left": 1, "rolling": true}]}""")
        assertEquals(listOf("12.4 mi to go · 3 days left", "2 rides to go · last day", "Reached · 3 weeks in a row", "Reached", "Currently met", "2 rides to go"),
            today.activityGoals!!.map { it.caption })
    }

    @Test fun aChallengeSaysYourPlaceAndWhoLeads() {
        val c = decode<Today>("""{"date": "2026-10-20", "challenges": [
            {"id": 1, "name": "a", "place": 2, "of": 3, "text": "45.2 mi", "leader": "Sam", "leader_text": "60.1 mi", "leader_is_me": false},
            {"id": 2, "name": "b", "place": 1, "of": 1, "leader": "Me", "leader_is_me": true},
            {"id": 3, "name": "c", "invitation": true, "creator": "Sam", "leader": "Sam"}, {"id": 4, "name": "d"},
            {"id": 5, "name": "e", "place": 1, "of": 2, "text": "18 pts", "leader": null, "lead_line": "You are tied with Sam for first place · 18 pts"}]}""").challenges!!
        assertEquals(listOf("2nd of 3 · 45.2 mi", "1st", "Invitation from Sam", null, "1st of 2 · 18 pts"), c.map { it.standing })
        assertEquals(listOf("Sam leads · 60.1 mi", "You lead", null, null, "You are tied with Sam for first place · 18 pts"), c.map { it.leaderLine })
    }

    @Test fun theWeightFiguresHaveTheGoalAndTheDietOnlyWhenTheServerSendsThem() {
        val full = decode<WeightHistory>("""{"raw": [{"date": "2026-10-01", "kg": 81, "source": "garmin", "scale": true}],
            "trend": [{"date": "2026-10-01", "kg": 80}, {"date": "2026-10-20", "kg": 78}], "unit": "kg", "goal_weight_kg": 75, "dietStartDate": "2026-09-01",
            "summary": {"changeKg": -2, "periodDays": 20, "weeklyRateKg": -0.7, "changeSinceDietStartKg": -4, "dietWeeklyRateKg": -0.5}}""")
        assertEquals(listOf("78.0 kg", "−2.0 kg", "−0.7 kg", "3.0 kg", "−4.0 kg", "−0.5 kg"), weightFigures(full).map { it.value })
        assertEquals("Scale (Garmin)", full.raw[0].from)
        assertEquals("Reached", full.copy(goalWeightKg = 78.0).toGoal)
        val plain = decode<WeightHistory>("""{"trend": [{"date": "2026-10-20", "kg": 78}], "unit": "kg"}""")
        assertEquals(listOf("Trend", "This period", "A week"), weightFigures(plain).map { it.caption })
    }

    @Test fun aWeekWithoutChangeIsNotDrawnAsALargeOne() {
        val (lo, hi) = weightRange(decode("""{"trend": [{"date": "2026-10-20", "kg": 78.0}, {"date": "2026-10-21", "kg": 78.1}], "unit": "kg"}"""))
        assertEquals(2.0, hi - lo, 1e-9)
        assertTrue(lo < 78.0 && hi > 78.1)
    }

    @Test fun aGroupShowsTheFiguresThatItHas() {
        val units = Units("metric")
        val totals = Overview.GroupTotals(count = 1, distanceM = 10000.0, movingS = 3600.0, elevM = 100.0, calories = 500.0)
        val ride = groupFigures(Overview.SportGroup("ride", "Rides", "speed", true), totals, units)
        assertEquals(listOf("Distance", "Activity", "Time", "Avg speed", "Climbing", "Calories"), ride.map { it.caption })
        assertEquals("10.0 km/h", ride[3].value)
        assertEquals("10,000 m", groupFigures(Overview.SportGroup("swim", "Swims", "swim", true), totals, units)[0].value)
        assertEquals(listOf("Activity", "Time", "Calories"), groupFigures(Overview.SportGroup("Yoga", "Yoga", "time", false), totals, units).map { it.caption })
        assertEquals(1.0, chartValue(Overview.GroupWeek(distanceM = 10000.0, movingS = 3600.0), "ride", false, units), 0.0)
        assertEquals(10.0, chartValue(Overview.GroupWeek(distanceM = 10000.0, movingS = 3600.0), "ride", true, units), 0.0)
        assertEquals("November 2026", Overview.PeriodInfo("November 2026", "Month", "November 2026").caption)
    }

    private val segment = """{"id": 7, "name": "Hill", "sport": "ride", "rate": "speed", "distance_m": 800, "elev_gain_m": 40, "gradient_pct": 5, "difficulty": "Hard",
        "mine": true, "stats": {"total": 4, "avg_s": 120, "avg_speed_mps": 5}, "efforts": [
        {"id": 1, "activity_id": "a", "rider": "Sam", "own": false, "elapsed_s": 100, "pr": true, "date": "2026-10-01", "paused_s": 0},
        {"id": 2, "activity_id": "b", "rider": "Me", "own": true, "elapsed_s": 110, "pr": true, "date": "2026-10-02", "paused_s": 20, "avg_speed_mps": 7.2},
        {"id": 3, "activity_id": "c", "rider": "Me", "own": true, "elapsed_s": 130, "date": "2026-10-03", "paused_s": null},
        {"id": 4, "activity_id": "d", "rider": "Sam", "own": false, "elapsed_s": 140, "date": "2026-10-04"}]}"""

    @Test fun aSegmentHasTheFastestOfEachAthleteAndYourOwnEfforts() {
        val p = decode<SegmentPage>(segment)
        assertEquals(listOf(1, 2), p.leaderboard.map { it.id })
        assertEquals(listOf(2, 3), p.own.map { it.id })
        val figures = segmentFigures(p, Units("metric")).associate { it.caption to it.value }
        assertEquals("0.80 km", figures["Distance"])
        assertEquals("1:50", figures["Your PR"])
        assertEquals("25.9 km/h", figures["PR speed"])
        assertEquals("5.0%", figures["Avg gradient"])
        assertEquals("4", figures["Efforts"])
    }

    @Test fun pausedTimeShowsOnlyWhenThereWasAStopThatHeadwindKnows() {
        // 0 is no stop, null is not known, and a server before api 26 does not send it
        assertEquals(listOf(null, "0:20 paused", null, null), decode<SegmentPage>(segment).efforts.map { it.paused })
    }

    @Test fun whyASegmentHasNoEfforts() {
        fun why(more: String) = decode<SegmentPage>("""{"id": 1, "name": "Lane"$more}""").noEfforts
        assertEquals(SegmentPage.NoEfforts("A rule.", listOf("3 rides.", "1 swim."), 7, null),
            why(""", "no_efforts": {"rule": "A rule.", "reasons": ["3 rides.", "1 swim."], "reverse_id": 7, "on_web": null}"""))
        assertEquals(null, why(""", "no_efforts": null"""))
        assertEquals(null, why(""))                                     // a server before api 41
    }

    @Test fun theListOfSegmentsIsFoundAndSorted() {
        val list = decode<SegmentList>("""{"sport": "ride", "only": null, "sports": [{"key": "ride", "label": "Ride", "icon": "x", "count": 3}], "segments": [
        {"id": 3, "name": "Zig Hill", "distance_m": 900, "efforts": 0, "best_s": null, "pr_date": null, "fastest": [], "held_label": null, "private": true},
        {"id": 2, "name": "Alder Lane", "distance_m": 1200, "efforts": 1, "best_s": 90, "pr_date": "2026-10-02", "fastest": ["Sam", "Alex"], "held_label": "From Sam", "private": false},
        {"id": 1, "name": "beech hill", "distance_m": null, "efforts": 4, "best_s": 200, "pr_date": "2026-10-01", "fastest": ["Me"], "held_label": null, "private": false}]}""")
        fun ids(find: String, order: SegmentList.Order) = list.shown(find, order).map { it.id }
        assertEquals(listOf(3, 2, 1), ids("", SegmentList.Order.Newest))
        assertEquals(listOf(2, 1, 3), ids("", SegmentList.Order.Name))
        assertEquals(listOf(1, 2, 3), ids("", SegmentList.Order.Most))
        assertEquals(listOf(3, 2, 1), ids("", SegmentList.Order.Fewest))
        assertEquals(listOf(2, 3, 1), ids("", SegmentList.Order.Longest))
        assertEquals(listOf(3, 1), ids(" HILL ", SegmentList.Order.Newest))
        val lane = list.segments[1]
        assertEquals("1.20 km · 1 effort · PR ${ActivityDates.short("2026-10-02")}", segmentDetails(lane, "ride", Units("metric")))
        assertEquals("From Sam · Fastest: Sam, Alex", segmentPeople(lane))
        assertEquals("0.90 km · 0 efforts", segmentDetails(list.segments[0], "ride", Units("metric")))
        assertEquals(null, segmentPeople(list.segments[0]))
        assertTrue(decode<PingInfo>("""{"api": 43}""").hasSegmentList && !decode<PingInfo>("""{"api": 42}""").hasSegmentList)
    }

    @Test fun theNotesOfASegmentSayWhoseItIs() {
        fun notes(more: String) = decode<SegmentPage>("""{"id": 1, "name": "x", $more}""").notes
        assertEquals(emptyList<String>(), notes(""""mine": true"""))
        assertTrue(notes(""""mine": false, "held_label": "Segment of Sam"""").single().startsWith("Segment of Sam. You see it as they share it."))
        assertTrue(notes(""""mine": true, "held_label": "Yours", "friends": ["Sam", "Alex", "Jo"]""").single().contains("Sam, Alex and Jo send you this segment too"))
        assertEquals(2, notes(""""mine": true, "private": true, "races": ["Autumn"]""").size)
        assertTrue(notes(""""challenge_only": true, "races": ["Autumn"]""").single().startsWith("Here only for the race Autumn."))
    }

    /** As services/segment_compare.compare writes it. */
    private val compared = """{"segment": {"id": 1, "name": "The Hill", "rate": "speed", "distance_m": 400}, "line": null, "grid_m": [0, 100, 200, 300, 400],
        "ahead_s": [0, 5, null, -20, -15], "gained": null, "lost": {"from_m": 200, "to_m": 240, "secs": 30, "text": "30 s"}, "summary": "You finished 15 s behind Sam.", "notes": [],
        "efforts": [
          {"id": 5, "activity_id": "a", "label": "You", "own": true, "pr": true, "elapsed_s": 75, "stopped_s": 30, "without_stops_s": 45, "avg_speed_mps": 5, "avg_power_w": 210,
           "stops": [{"secs": 30, "from_s": 20, "at_m": 210, "point": [51.002, -1]}], "secs": [0, 10, 20, 60, 75], "hr": null},
          {"id": 6, "activity_id": "b", "label": "Sam", "own": false, "elapsed_s": 60, "stopped_s": 0, "without_stops_s": 60, "secs": [0, 15, null, 40, 60]}],
        "choices": [{"id": 6, "group": "PRs", "label": "PR of Sam"}]}"""

    @Test fun anEffortBesideAnother() {
        val p = decode<SegmentEffortPage>(compared)
        val units = Units("metric")
        assertEquals(listOf(0.0, 5.0, null, -20.0, -15.0), p.aheadS)
        assertEquals(listOf("You lost the most from 0.20 km to 0.24 km: 30 s."), gainedAndLost(p, units))
        val older = decode<SegmentEffortPage>(compared.replace(""", "text": "30 s"""", ""))
        assertEquals(listOf("You lost the most from 0.20 km to 0.24 km: 0:30."), gainedAndLost(older, units))
        assertEquals("At 0.21 km, after 0:20", stopPlace(p.efforts[0].stops.single(), units))
        val figures = effortFigures(p, units).toMap()
        assertEquals(listOf("1:15 PR", "1:00"), figures["Time"])
        assertEquals(listOf("0:30", "No stops"), figures["Stopped"])
        assertEquals(listOf("0:45", "1:00"), figures["Without the stops"])
        assertEquals(listOf("210 W", null), figures["Avg power"])
        assertTrue("Avg heart rate" !in figures)
        assertEquals(3, p.placeAt(260.0))
    }

    @Test fun whereTheOtherAthleteWasAtThatMoment() {
        val sam = decode<SegmentEffortPage>(compared).efforts[1]
        assertEquals(listOf(0, 1, 3, 4), listOf(0.0, 18.0, 45.0, 99.0).map(sam::placeAfter))
        assertNull(sam.placeAfter(30.0))                        // the part that Sam keeps private
    }

    @Test fun theEffortScreenNeedsANewerServer() {
        assertTrue(decode<PingInfo>("""{"api": 40}""").hasEffortScreen && !decode<PingInfo>("""{"api": 39}""").hasEffortScreen)
    }

    @Test fun theSegmentScreenAndTheSameRouteNeedANewerServer() {
        assertTrue(decode<PingInfo>("""{"api": 6}""").hasSegmentScreen && !decode<PingInfo>("""{"api": 5}""").hasSegmentScreen)
        assertTrue(!decode<PingInfo>("""{"api": 9, "features_off": ["segments"]}""").hasSegmentScreen)
        assertTrue(decode<PingInfo>("""{"api": 8}""").hasSameRoute && !decode<PingInfo>("""{"api": 7}""").hasSameRoute)
        assertNull(decode<SameRouteReply>("""{"matched": null}""").matched)
    }

    @Test fun axesHaveRoundNumbers() {
        assertEquals(listOf(0.0, 5.0, 10.0, 15.0, 20.0), ticks(0.0, 21.0, 4))
        assertEquals(listOf(80.0, 80.5, 81.0, 81.5, 82.0), ticks(79.9, 82.1, 5))
        assertEquals(listOf(60.0, 90.0, 120.0), timeTicks(55.0, 130.0, 4))
        assertEquals(listOf(5.0), ticks(5.0, 5.0))
    }

    @Test fun aPhotoKeepsItsPlaceOnlyWholeAndItsTime() {
        val all = mapOf("GPSLatitude" to "51/1,0/1,0/1", "GPSLatitudeRef" to "N", "GPSLongitude" to "2/1,0/1,0/1", "GPSLongitudeRef" to "W",
            "DateTimeOriginal" to "2026:10:20 18:30:00", "OffsetTimeOriginal" to "+01:00", "Model" to "Phone", "Artist" to "Me")
        assertEquals(all - "Model" - "Artist", PhotoPrep.kept(all::get))
        assertEquals(setOf("DateTimeOriginal", "OffsetTimeOriginal"), PhotoPrep.kept((all - "GPSLongitudeRef")::get).keys)
        assertTrue(PhotoPrep.kept(mapOf("OffsetTimeOriginal" to "+01:00", "Model" to "Phone")::get).isEmpty())
    }

    @Test fun aZwiftWorldOpensAtTheTrackAndStaysInTheWorld() {
        val box = ZwiftWorldBox.of(listOf(listOf(-11.74, 166.87), listOf(-11.62, 167.03)))!!
        val track = io.github.atombrake.headwind.ui.Mercator.line(listOf(listOf(-11.65, 166.93), listOf(-11.64, 166.94)))
        val view = box.view(track, 1000f, 600f, 50f, 1f, null)
        track.map(view::screen).forEach { assertTrue(it.x in 49f..951f && it.y in 49f..551f) }
        val far = box.view(track, 1000f, 600f, 50f, 0.01f, null)                            // no smaller than all the world
        assertTrue(far.scale * box.width <= 1000.5 && far.scale * box.height <= 600.5 && far.scale * box.width > 400)
        assertEquals(box.ne.x, box.view(track, 1000f, 600f, 50f, 1f, io.github.atombrake.headwind.ui.Mercator(200.0, 0.0)).x, 0.0)
        assertNull(ZwiftWorldBox.of(emptyList()))
    }
}
