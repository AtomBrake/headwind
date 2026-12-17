package io.github.atombrake.headwind.core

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

    @Test fun theWeightTrendNeedsApi5AndWeightOn() {
        assertTrue(decode<PingInfo>("""{"api": 5, "features_off": []}""").hasWeightTrend)
        assertFalse(decode<PingInfo>("""{"api": 5, "features_off": ["weight"]}""").hasWeightTrend)
        assertFalse(decode<PingInfo>("""{"api": 4}""").hasWeightTrend)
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
        assertEquals("The server answered with an error (HTTP 502).", ApiClient.failure(502, "<html>".encodeToByteArray()).message)
        assertThrows(AppError.UnexpectedResponse::class.java) { ApiClient.reply("<html>login</html>".encodeToByteArray(), 200, serializer<PingInfo>()) }
    }
}
