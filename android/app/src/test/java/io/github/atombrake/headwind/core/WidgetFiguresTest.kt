package io.github.atombrake.headwind.core

import kotlinx.coroutines.test.runTest
import mockwebserver3.Dispatcher
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import mockwebserver3.RecordedRequest
import org.junit.After
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.time.Instant
import java.time.ZoneOffset
import java.time.ZonedDateTime
import java.util.Locale

private const val TODAY = """{"date":"2026-12-24","eaten":{"calories":1380},"goals":{"cal":2200,"water":2000},"remaining":{"calories":820},"water_ml":1250,"water_goal_ml":2000,"entries":[]}"""
private const val OVERVIEW = """
{"groups":[{"key":"ride","label":"Cycling","style":"speed","has_distance":true,"totals":{"week":{"count":2,"distance_m":80000,"moving_s":10800,"elev_m":1,"calories":1}}},
{"key":"swim","label":"Swimming","has_distance":true,"totals":{"week":{"count":1,"distance_m":1500,"moving_s":1800,"elev_m":0,"calories":1}}},
{"key":"Yoga","label":"Yoga","has_distance":false,"totals":{"week":{"count":0,"distance_m":0,"moving_s":0,"elev_m":0,"calories":0}}}],
"weekly_all":[],"periods":{"week":{"label":"Past 7 days","short":"7 days","dates":"18–24 Dec","from":"x","to":"y"}}}
"""

/** The cases of WidgetTests.swift. */
class WidgetFiguresTest {
    @get:Rule val temp = TemporaryFolder()
    private val server = MockWebServer()
    private val token = "hw_TestOnlyNotARealToken0123456789abcdefghij"
    private var now = Instant.parse("2026-12-24T12:00:00Z")
    private val food = FoodFigures(1380.0, 2200.0, 820.0, 1250.0, 2000.0)

    /** What the server says of itself, and the status of everything when it isn't well. */
    private var ping = """{"api": 24, "units": "metric", "features_off": []}"""
    private var status = 200
    private lateinit var session: Session
    private lateinit var widgets: WidgetFigures

    @Before fun start() {
        server.dispatcher = object : Dispatcher() {
            override fun dispatch(request: RecordedRequest): MockResponse = MockResponse.Builder().code(status).body(when {
                status != 200 -> "<html>not Headwind</html>"
                request.url.encodedPath.endsWith("ping") -> ping
                request.url.encodedPath.endsWith("today") -> TODAY
                else -> OVERVIEW
            }).build()
        }
        server.start()
        session = Session(MemoryPairingStore(Pairing(server.url("/").toString().trimEnd('/'), token)), null)
        widgets = WidgetFigures(temp.root.resolve("widgets"), session, { now }, { ZoneOffset.UTC })
    }

    @After fun stop() = server.close()

    private suspend fun ask() = widgets.refresh(listOf(WidgetFigures.food, WidgetFigures.week))
    private fun message(message: WidgetMessage) = WidgetContent.Message(message)
    private fun shown() = widgets.content(WidgetFigures.food)

    @Test fun showsTodaysFigures() = runTest {
        assertTrue(ask())
        assertEquals(WidgetContent.Figures(food, now, old = false), shown())
        assertEquals("${Units.whole(1250.0)} / ${Units.whole(2000.0)} ml", food.waterLine)
        assertEquals("820 kcal left", food.caloriesLine)
        assertEquals("120 kcal over", FoodFigures(2320.0, 2200.0, -120.0).caloriesLine)
    }

    @Test fun withNoAnswerTheLastFiguresStayWithTheirTime() = runTest {
        val then = now
        ask()
        now = now.plusSeconds(7200)
        status = 502
        assertFalse(ask())
        assertEquals(WidgetContent.Figures(food, then, old = true), shown())
        status = 200
        assertTrue(ask())
        assertEquals(WidgetContent.Figures(food, now, old = false), shown())
    }

    @Test fun yesterdaysFiguresSaySo() = runTest {
        ask()
        now = now.plusSeconds(13 * 3600)
        assertTrue((shown() as WidgetContent.Figures).old)
    }

    @Test fun withNoAnswerAndNothingKeptItSaysSo() = runTest {
        status = 502
        ask()
        assertEquals(message(WidgetMessage.Unreachable), shown())
    }

    @Test fun anotherServersFiguresAreNotShown() = runTest {
        ask()
        val other = Session(MemoryPairingStore(Pairing("https://other.example.com", token)), null)
        assertEquals(message(WidgetMessage.Unreachable), WidgetFigures(temp.root.resolve("widgets"), other, { now }).content(WidgetFigures.food))
    }

    @Test fun unpairedAndRevoked() = runTest {
        ask()
        now = now.plusSeconds(7200)
        status = 401
        ask()
        assertEquals(message(WidgetMessage.Revoked), shown())
        session.wasRevoked = false
        assertEquals(message(WidgetMessage.NotPaired), shown())
    }

    @Test fun nutritionSwitchedOffHidesTheFoodAndNotTheWeek() = runTest {
        ping = """{"api": 24, "units": "metric", "features_off": ["nutrition"]}"""
        ask()
        assertEquals(message(WidgetMessage.NutritionOff), shown())
        assertTrue(widgets.content(WidgetFigures.week) is WidgetContent.Figures)
    }

    @Test fun anOldServerSaysSo() = runTest {
        ping = """{"api": 2}"""
        ask()
        assertEquals(message(WidgetMessage.ServerTooOld), widgets.content(WidgetFigures.week))
    }

    @Test fun theWeekHasEachSportsTotals() = runTest {
        ask()
        val week = (widgets.content(WidgetFigures.week) as WidgetContent.Figures).figures
        assertEquals("Past 7 days", week.title)
        assertEquals(listOf("ride", "swim"), week.groups.map { it.key })                            // nothing done, no row
        assertTrue(week.movingS == 12600.0 && week.countLine == "3 activities")
        assertEquals(listOf("49.7 mi", Units("imperial").distance(1500.0, Sport.PoolSwim)), week.groups.map { it.amount(Units("imperial")) })
        assertEquals("80.0 km", week.groups[0].amount(Units("metric")))
    }

    @Test fun figuresTheAppHasJustLoadedAreUsedAsTheyAre() = runTest {
        ask()
        now = now.plusSeconds(30)
        val asked = server.requestCount
        ask()
        assertEquals(asked, server.requestCount)
    }

    @Test fun theLatestFoodStaysUnlessTheWidgetsIsNewer() {
        val at = now
        fun diary(water: Int) = FoodDiary.decode<Today>(TODAY.replace(""""water_ml":1250""", """"water_ml":$water""").encodeToByteArray())
        fun water() = (shown() as WidgetContent.Figures).figures.waterMl
        assertTrue(widgets.fromDiary(diary(500), at, waiting = false) && water() == 500.0)
        assertFalse(widgets.fromDiary(diary(500), at, waiting = false))
        assertFalse(widgets.fromDiary(diary(250), at.minusSeconds(60), waiting = false))            // the widget has asked since
        assertEquals(500.0, water(), 0.0)
        assertTrue(widgets.fromDiary(diary(750), at.minusSeconds(60), waiting = true))               // logged with no connection
        assertEquals(750.0, water(), 0.0)
        widgets.clear()
        assertEquals(message(WidgetMessage.Unreachable), shown())
    }

    @Test fun theTimeHasItsDayOnceItIsNotToday() {
        val noon = ZonedDateTime.parse("2026-12-24T12:00:00Z")
        fun time(hours: Long) = WidgetFigures.time(noon, noon.plusHours(hours), Locale.UK)
        assertEquals(listOf("12:00", "Thu 12:00", "24 Dec"), listOf(time(2), time(13), time(24 * 8)))
        assertEquals(12 * 3600L + 60, WidgetFigures.untilTomorrow(noon))
    }
}
