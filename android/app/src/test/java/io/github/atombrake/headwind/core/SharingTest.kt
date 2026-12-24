package io.github.atombrake.headwind.core

import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId

/** Links anyone can open to the way an activity went (GET /api/v1/shares/activity/<id>, routes/api_v1.shares); as ShareLinkTests on iOS. */
class SharingTest {
    private inline fun <reified T> decode(json: String): T = ApiClient.reply(json.encodeToByteArray(), 200, serializer<T>())

    @Test fun whatTheServerSays() {
        val got = decode<ShareInfo>(
            """{"links": [{"id": 3, "name": "For Jo", "url": "https://h.example/share/hws_x", "created": "2026-12-20 08:00:00", "expires": "2026-12-27 08:00:00"},
                          {"id": 2, "name": "Shared route", "url": null, "created": "2026-12-19 08:00:00", "expires": null}],
                "name": "", "days": [1, 7, 30, 90], "cut": true, "hidden": false, "why": null, "settings_url": null, "zones_url": "/settings/sharing#privacy"}"""
        )
        assertEquals(listOf(3, 2), got.links.map { it.id })
        assertEquals("https://h.example/share/hws_x", got.links[0].url)
        assertNull(got.links[1].url)
        assertTrue(got.cut && !got.hidden && got.why == null && got.days == listOf(1, 7, 30, 90))
        assertTrue(got.links[1].terms().endsWith("works until you switch it off"))
        assertTrue("27" in got.links[0].terms(ZoneId.of("UTC")))
    }

    @Test fun noOutsideAddress() {
        val got = decode<ShareInfo>("""{"links": [], "why": "Headwind has no outside address.", "settings_url": "/settings/address#address"}""")
        assertEquals("Headwind has no outside address." to "/settings/address#address", got.why to got.settingsUrl)
    }

    @Test fun anOlderServerDoesntSayAnActivityCanBeShared() {
        assertNull(decode<ActivityDetail>("""{"id": "a1", "own": true}""").canShare)
        assertEquals(true, decode<ActivityDetail>("""{"id": "a1", "own": true, "can_share": true}""").canShare)
    }

    @Test fun noExpiryIsLeftOutOfTheRequest() {
        assertEquals(setOf("name"), ShareWords.request("x", null).keys)
        assertEquals("7", ShareWords.request("x", 7)["days"].toString())
    }

    @Test fun aSafeFileName() {
        assertEquals("Ridge & back.gpx", ShareWords.filename("Ridge & back"))
        assertEquals("Shared route.gpx", ShareWords.filename(""))
        assertEquals("Out A B loop.gpx", ShareWords.filename("Out: A/B  \"loop\"\n"))
        assertEquals("Shared route.gpx", ShareWords.filename("../.."))
    }
}
