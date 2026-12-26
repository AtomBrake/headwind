package io.github.atombrake.headwind.core

import io.github.atombrake.headwind.ui.readinessWords
import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

class DecodingTest {
    private fun fixture(name: String): ByteArray =
        requireNotNull(javaClass.classLoader!!.getResourceAsStream("$name.json")) { "no fixture $name" }.readBytes()

    private inline fun <reified T> decode(json: String): T = ApiClient.reply(json.encodeToByteArray(), 200, serializer<T>())

    @Test fun decodesPing() {
        val ping = ApiClient.reply(fixture("ping"), 200, serializer<PingInfo>())
        assertEquals(3, ping.api)
        assertFalse(Session.tooOld(ping))
        assertEquals("metric", ping.units)
        assertEquals(0.0, ping.calorieAdjustPct!!, 0.0)
        assertEquals("https://headwind.example.com", ping.serverUrl)
    }

    @Test fun anOlderApiIsTooOld() {
        assertTrue(Session.tooOld(decode<PingInfo>("""{"api": 2}""")))
        assertTrue(Session.tooOld(decode<PingInfo>("""{}""")))
    }

    @Test fun aSwitchedOffFeatureIsOffAndAnOlderServerHasEverythingOn() {
        val off = decode<PingInfo>("""{"api": 5, "features_off": ["nutrition", "live"]}""")
        assertTrue(!off.isOn(Feature.Nutrition) && !off.isOn(Feature.Live) && off.isOn(Feature.Gear) && off.isOn(Feature.Friends))
        assertTrue(decode<PingInfo>("""{"api": 4}""").isOn(Feature.Nutrition))
    }

    @Test fun theAnalysisShowsOnYourOwnActivityWithTheCoachOn() {
        val mine = decode<ActivityDetail>("""{"id": "a", "own": true, "kudos": "Good climb.\n\nRest tomorrow.\n"}""")
        assertEquals("Good climb.\n\nRest tomorrow.", mine.analysis(coachOn = true))
        assertNull(mine.analysis(coachOn = false))
        assertNull(decode<ActivityDetail>("""{"id": "a", "own": false, "kudos": "Good climb."}""").analysis(coachOn = true))
        assertNull(decode<ActivityDetail>("""{"id": "a", "own": true, "kudos": null}""").analysis(coachOn = true))
        assertNull(decode<ActivityDetail>("""{"id": "a", "own": true, "kudos": " "}""").analysis(coachOn = true))
        assertFalse(decode<PingInfo>("""{"api": 24, "features_off": ["coach"]}""").isOn(Feature.Coach))
    }

    @Test fun theSameRouteCardSaysWhoseTimesTheyAre() {
        fun route(before: Int, listed: Int) = decode<SameRoute>("""{"total": 6, "rank": 1, "first": "2026-10-01", "recent_count": $before,
            "best": {"id": "a", "date": "2026-10-01", "moving_s": 1500},
            "recent": [${List(listed) { """{"id": "$it", "date": "2026-10-01", "moving_s": 1500}""" }.joinToString()}]}""")
        assertEquals("your last 5", route(5, 5).lastTimes(null))
        assertEquals("Your last 5 here, newest first", route(5, 5).listTitle(null))
        assertEquals("Your last time here", route(1, 1).listTitle(null))
        assertEquals("Sam's last 5", route(5, 5).lastTimes("Sam"))
        assertEquals("Sam's last time here", route(1, 1).listTitle("Sam"))
        assertEquals("Since then, newest first", route(0, 5).listTitle("Sam"))
    }

    @Test fun readinessShowsWithoutABodyBattery() {
        val r = decode<Overview.Recovery>(
            """{"date": "2026-12-22", "readiness": 63, "readiness_word": "Usual", "readiness_reasons": ["You slept 5 h 32, and your usual is 6 h 48"],
                "body_battery": null, "vitals": [{"key": "respiration", "label": "Breathing rate", "unit": "breaths/min", "value": 17.1,
                "text": "17.1 breaths/min", "low": 12.1, "high": 16.2, "unusual": "high"}]}"""
        )
        assertEquals(63.0, r.shownReadiness!!, 0.0)
        assertEquals("Usual" to 1, r.readinessWord to r.readinessReasons?.size)
        assertEquals("17.1 breaths/min" to "high", r.vitals!!.single().let { it.text to it.unusual })
        assertNull(decode<Overview.Recovery>("""{"readiness": 63, "bodyBattery": 80}""").shownReadiness)
        assertNull("an older server", decode<Overview.Recovery>("""{"restingHR": 50}""").shownReadiness)
        assertEquals("Readiness 63 of 100. Usual. You slept 5 h 32. From Headwind", readinessWords(63.0, "Usual", listOf("You slept 5 h 32")))
    }

    @Test fun theWeightTrendNeedsApi5AndWeightOn() {
        assertTrue(decode<PingInfo>("""{"api": 5, "features_off": []}""").hasWeightTrend)
        assertFalse(decode<PingInfo>("""{"api": 5, "features_off": ["weight"]}""").hasWeightTrend)
        assertFalse(decode<PingInfo>("""{"api": 4}""").hasWeightTrend)
    }

    @Test fun theFirstPageHasTheGearAndDoneWithChoicesAndAnOlderServerSendsNeither() {
        val page = decode<ActivityPage>(
            """{"total": 0, "offset": 0, "items": [],
                "gear_choices": [{"group": "", "choices": [{"value": "none", "label": "No gear (every sport)"}]},
                                 {"group": "Bikes", "choices": [{"value": "bike-3", "label": "Old one (retired)"}]}],
                "with_choices": [{"value": "any", "label": "Anyone"}, {"value": "2", "label": "Sam"}],
                "world_choices": [{"value": "watopia", "label": "Watopia"}]}"""
        )
        assertEquals(listOf("", "Bikes"), page.gearChoices!!.map { it.group })
        assertEquals(ListChoice("bike-3", "Old one (retired)"), page.gearChoices!![1].choices[0])
        assertEquals("2", page.withChoices!!.keeping("2"))
        assertEquals("", page.withChoices!!.keeping("3"))              // no longer offered: no filter
        val older = decode<ActivityPage>("""{"total": 0, "offset": 0, "items": []}""")
        assertNull(older.gearChoices)
        assertNull(older.withChoices)
        assertEquals(listOf("watopia"), page.worldChoices!!.map { it.value })
        assertNull(older.worldChoices)
        assertEquals("Volcano Flat · 3 laps", decode<ActivityDetail.ZwiftRoute>(
            """{"slug": "volcano-flat", "name": "Volcano Flat", "laps": 3, "text": "Volcano Flat · 3 laps"}""").text)
    }

    @Test fun decodesAnActivityPage() {
        val page = decode<ActivityPage>(
            """{"total": 2, "offset": 0, "items": [
                 {"id": "17", "preview": [[51.5, -0.1]], "name": "Morning Ride", "sport": "Ride", "label": "Ride", "group": "ride",
                  "date": "2026-10-20T08:30:00", "distance_m": 42195, "moving_s": 5400, "elev_m": 320, "avg_speed_mps": 7.81,
                  "avg_hr": null, "calories": 900, "city": "Bristol", "rider": "Tom", "own": true},
                 {"id": "18", "name": "", "sport": "Yoga", "date": "2026-10-19T18:00:00", "rider": "Sam", "own": false}]}"""
        )
        assertEquals(2, page.items.size)
        val ride = page.items[0]
        assertEquals(42195.0, ride.distanceM!!, 0.0)
        assertEquals(5400.0, ride.movingS!!, 0.0)
        assertNull(ride.avgHr)
        assertEquals("Morning Ride", ride.title)
        assertEquals("Yoga", page.items[1].title)                 // an empty name falls back to the sport
        assertFalse(page.items[1].isOwn)
    }

    @Test fun decodesFriends() {
        val f = decode<FriendList>("""{"friends": [{"rider_id": 4, "name": "Sam", "last_synced": "2026-10-20 08:00:00"}]}""")
        assertEquals(4, f.friends[0].riderId)
    }

    @Test fun decodesTodayFromTheSharedIosFixture() {
        val today = ApiClient.reply(fixture("today"), 200, serializer<Today>())
        assertEquals("2026-10-17", today.date)
        assertEquals(1250.0, today.waterMl!!, 0.0)
        assertEquals(2, today.activityGoals?.size)
        assertEquals(2, today.challenges?.size)
        assertEquals("Porridge oats", today.entries?.first()?.foodName)
    }

    @Test fun decodesOverviewFromTheSharedIosFixture() {
        val overview = ApiClient.reply(fixture("overview"), 200, serializer<Overview>())
        assertEquals(3, overview.groups.size)
        assertEquals(60, overview.groups.first().totals["all"]?.count)
        assertEquals(12, overview.weeklyAll.size)
        assertEquals(48.0, overview.recovery?.restingHR!!, 0.0)
    }

    @Test fun decodesTheActivityDetailAndItsNestedDisplayData() {
        val detail = decode<ActivityDetail>(
            """{"id":"42","own":false,"rider":"Sam","label":"Ride","date":"2026-10-20",
               "track":[[51.5,-0.1],[51.6,-0.2]],"series":{"elevation":[{"d":0,"v":10}],"heartrate":[{"d":0,"v":120}]},
               "photos":[{"id":7,"caption":"View","url":"/api/v1/photos/a.jpg","thumb_url":"/api/v1/photos/a-thumb.jpg"}],
               "segments":[{"id":2,"segment_id":4,"name":"Climb","elapsed_s":60,"pr":true,"rivals":[{"name":"Sam","elapsed_s":61}]}]}"""
        )
        assertFalse(detail.own!!)
        assertEquals(2, detail.track?.size)
        assertEquals("/api/v1/photos/a-thumb.jpg", detail.photos?.single()?.thumbUrl)
        assertEquals(4, detail.segments?.single()?.segmentId)
        assertEquals("Sam", detail.segments?.single()?.rivals?.single()?.name)
    }

    /** As routes/api_v1._photo_list writes them for videos=1 (tests/test_strava_videos.py). */
    @Test fun decodesAVideoAmongThePhotos() {
        val photos = decode<ActivityDetail>(
            """{"id":"a","photos":[{"id":1,"url":"/api/v1/photos/act_1.jpg","thumb_url":"/api/v1/photos/act_1_t.jpg","video":false},
               {"id":2,"caption":"The drop","url":"/api/v1/photos/act_2.mp4","thumb_url":null,"video":true}]}"""
        ).photos!!
        assertEquals(listOf("photo", "video"), photos.map { it.noun })
        assertEquals("/api/v1/photos/act_1_t.jpg", photos[0].thumbUrl)
        assertTrue(photos[1].isVideo && photos[1].thumbUrl == null)
    }

    /** As routes/api_v1.gallery_list writes it (tests/test_phone_gallery.py). */
    @Test fun decodesTheGalleryAndPutsItInMonths() {
        val page = decode<GalleryPage>(
            """{"items": [
                 {"photo": {"id": 3, "caption": "At the top", "url": "/api/v1/photos/act_3.jpg", "video": false, "thumb_url": "/api/v1/photos/act_3_t.jpg"},
                  "activity": {"id": "ride", "name": "Hill loop", "sport": "GravelRide", "label": "Gravel ride", "group": "ride", "date": "2026-10-20T08:00:00"}},
                 {"photo": {"id": 2, "caption": null, "url": "/api/v1/photos/act_2.mp4", "video": true, "thumb_url": null},
                  "activity": {"id": "ride", "name": "Hill loop", "sport": "GravelRide", "label": "Gravel ride", "group": "ride", "date": "2026-10-20T08:00:00"}},
                 {"photo": {"id": 1, "caption": null, "url": "/api/v1/photos/act_1.jpg", "video": false, "thumb_url": "/api/v1/photos/act_1_t.jpg"},
                  "activity": {"id": "run", "name": null, "sport": "TrailRun", "label": "Trail run", "group": "foot", "date": ""}}],
                "after": "2025-05-01T09:00:00|run|0|1", "photos": 1204, "videos": 1, "sport": "", "year": "2026", "show": "",
                "sport_choices": [{"group": "", "choices": [{"value": "run", "label": "Runs"}]},
                                  {"group": "Rides", "choices": [{"value": "ride", "label": "All rides"}, {"value": "Ride", "label": "Ride"}]}],
                "years": ["2026", "2025"], "show_choices": [{"value": "photos", "label": "Photos only"}]}"""
        )
        assertEquals(listOf(false, true, false), page.items.map { it.photo.isVideo })
        assertEquals("Trail run", page.items[2].activity.title)                      // no name: its sport
        assertEquals(listOf("2026-10" to 2, "" to 1), GalleryPage.months(page.items).map { it.key to it.items.size })
        assertEquals("2026", page.year)
        assertEquals("ride", page.sportChoices!![1].choices[0].value)
        val later = decode<GalleryPage>("""{"items": [], "after": null}""")
        assertNull(later.after)
        assertNull(later.sportChoices)
    }

    @Test fun theGalleryCountsInWordsAndNeedsApi31() {
        assertEquals("%,d photos and 1 video".format(1204), GalleryPage.counted(1204, 1))
        assertEquals("1 photo", GalleryPage.counted(1, 0))
        assertEquals("2 videos", GalleryPage.counted(0, 2))
        assertEquals("0 photos", GalleryPage.counted(0, 0))
        assertEquals("October 2026", ActivityDates.month("2026-10", java.util.Locale.UK))
        assertEquals("No date", ActivityDates.month(""))
        assertTrue(decode<PingInfo>("""{"api": 31}""").hasGallery)
        assertFalse(decode<PingInfo>("""{"api": 30}""").hasGallery)
        assertFalse(decode<PingInfo>("""{"api": 31, "features_off": ["gallery"]}""").hasGallery)
    }

    /** As routes/api_v1._friend_photo_list writes them (tests/test_friend_photos.py). */
    @Test fun decodesAFriendsPhotos() {
        val detail = decode<ActivityDetail>(
            """{"id":"f1_ride","own":false,"photos":[{"id":5,"caption":"Top","url":"/api/v1/activities/f1_ride/friend-photo/5","video":false,
               "friend":true,"thumb_url":"/api/v1/activities/f1_ride/friend-photo/5/thumb","lat":51.5,"lng":-0.1,"placed_by":null}]}"""
        )
        val photo = detail.photos!!.single()
        assertEquals(true, photo.friend)
        assertEquals("/api/v1/activities/f1_ride/friend-photo/5/thumb", photo.thumbUrl)
        assertNull(decode<ActivityDetail>("""{"id":"a","photos":[{"id":1,"url":"/api/v1/photos/a.jpg"}]}""").photos!!.single().friend)
    }

    @Test fun decodesWhoAnActivityWasDoneWith() {
        val detail = decode<ActivityDetail>(
            """{"id":"mine","own":true,"with":[{"activity_id":"f1_r1","rider_id":2,"rider":"Sam","own":false,"shared_s":1815,
               "shared_m":10083,"text":"Together for 30 min of 2 h 00"}]}"""
        )
        val w = detail.with!!.single()
        assertEquals("f1_r1", w.activityId)
        assertEquals("Together for 30 min of 2 h 00", w.text)
        assertEquals(1815.0, w.sharedS)
        assertNull(decode<ActivityDetail>("""{"id":"a"}""").with)
        val item = decode<ActivityItem>("""{"id":"a","date":"2026-06-06T10:00:00","with":["Sam"]}""")
        assertEquals(listOf("Sam"), item.with)
    }

    @Test fun decodesTheirTrackAndTheSideBySide() {
        val detail = decode<ActivityDetail>(
            """{"id":"sams","own":false,"track_colour":"blue","with":[{"activity_id":"mine","rider":"Tom","own":true,"colour":"accent",
               "track":[[53.3,-1.7],[53.31,-1.71]]}]}"""
        )
        assertEquals("blue", detail.trackColour)
        assertEquals("accent", detail.with!!.single().colour)
        assertEquals(2, detail.with!!.single().track!!.size)
        val t = decode<Together>(
            """{"stretches":[{"from_s":600,"to_s":1800,"secs":1200},{"from_s":2400,"to_s":3000,"secs":600}],"clock_s":36000,
               "grid":[540,1000,2000,3060],"style":"speed","people":[
               {"activity_id":"mine","rider":"Tom","own":true,"colour":"accent","track":[[53.3,-1.7]],"track_s":[600],
                "speed":[5.1,null,6.2,6.0],"hr":[120,130,null,140],"dist_m":9000,"secs":1800,"avg_mps":5.0,"avg_hr":131,"max_hr":160},
               {"activity_id":"sams","rider":"Sam","own":false,"colour":"blue","track":[[53.3,-1.7]],"track_s":[620],
                "speed":[5.0,5.5,6.1,6.0],"hr":null,"dist_m":9100,"secs":1800,"avg_mps":5.05,"avg_hr":null,"max_hr":null}]}"""
        )
        assertEquals(listOf("Tom", "Sam"), t.people.map { it.rider })
        assertNull(t.people[1].hr)
        assertNull(t.people[0].speed[1])
        assertEquals(1800.0, t.sharedS, 0.0)
        assertEquals(listOf(540.0 to 600.0, 1800.0 to 2400.0, 3000.0 to 3060.0), t.apart)
        assertEquals(true, t.together(700.0))
        assertEquals(false, t.together(2000.0))
        assertEquals("10:10", t.clock(600.0))
        assertEquals("00:01", t.clock(86400.0 - 36000 + 60))
    }

    @Test fun decodesWeightHistoryAndItsTrendPoints() {
        val history = decode<WeightHistory>(
            """{"unit":"kg","raw":[{"date":"2026-10-20","kg":78.2,"trend_kg":78.1}],
               "trend":[{"date":"2026-10-19","kg":78.0},{"date":"2026-10-20","kg":78.1}],
               "summary":{"change_kg":-0.4,"period_days":30,"weekly_rate_kg":-0.1},"goal_weight_kg":75}"""
        )
        assertEquals(2, history.trend.size)
        assertEquals(78.1, history.trend.last().kg, 0.0)
        assertEquals(-0.1, history.summary?.weeklyRateKg!!, 0.0)
    }

    @Test fun keysAreCamelCasedAsSwiftDoes() {
        assertEquals("waterMl", ApiClient.camelCase("water_ml"))
        assertEquals("foodName", ApiClient.camelCase("foodName"))
        assertEquals("_private", ApiClient.camelCase("_private"))
        assertEquals("avgSpeedMps", ApiClient.camelCase("avg_speed_mps"))
        assertEquals("aUrl", ApiClient.camelCase("a_URL"))
    }

    @Test fun errorsSayWhatTheServerSaid() {
        val e = assertThrows(AppError.Server::class.java) { ApiClient.reply("""{"error": "no rider"}""".encodeToByteArray(), 409, serializer<PingInfo>()) }
        assertEquals("no rider", e.message)
        assertEquals(AppError.Unauthorised, ApiClient.failure(401, ByteArray(0)))
        assertEquals("The server replied with an error (HTTP 502).", ApiClient.failure(502, "<html>".encodeToByteArray()).message)
        assertThrows(AppError.UnexpectedResponse::class.java) { ApiClient.reply("<html>login</html>".encodeToByteArray(), 200, serializer<PingInfo>()) }
    }
}
