package io.github.atombrake.headwind.core

import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.LocalDate

/** Friend codes: read, made, and run out (routes/api_v1.friend_token, services/feed_tokens.py); as FriendLinkTests on iOS. */
class FriendsTest {
    private val code = "hwfc_eyJ1IjoiaHR0cHM6Ly9hLmV4YW1wbGUiLCJpIjoiaHdmaV94In0"

    private inline fun <reified T> decode(json: String): T = ApiClient.reply(json.encodeToByteArray(), 201, serializer<T>())

    private fun share(more: String = "") =
        decode<FriendShare>("""{"id": 6, "url": "https://h.example", "code": "$code", "link": "headwind://friend?c=$code"$more}""")

    @Test fun readsACodeOrItsLink() {
        for (text in listOf(code, "  $code\n", "headwind://friend?c=$code", "HEADWIND://FRIEND?c=$code")) assertEquals(code, FriendLink.code(text))
        for (text in listOf("", "hwfc_", "hwf_aFeedTokenNotACode0123456789", "headwind://friend?c=nonsense", "headwind://friend",
            "headwind://pair?u=https%3A%2F%2Fa.example&t=hw_x", "https://a.example/?c=$code")) assertNull(text, FriendLink.code(text))
    }

    @Test fun aFriendLinkIsntTakenForPairing() {
        val session = Session(MemoryPairingStore(), null)
        session.offer("headwind://friend?c=$code")
        assertEquals(code, session.pendingFriendCode)
        assertNull(session.pendingLink)
    }

    @Test fun aCodeRunsOut() {
        val made = MadeCode.of("Sam", share(""", "token": "", "expires": "14:32", "expires_in": 900"""), asked = 1_000)
        assertEquals("15 min left", made.left(1_000))
        assertEquals("2 min left", made.left(901_000 - 61_000))
        assertEquals("1 min left", made.left(901_000 - 60_000))
        assertEquals("59 s left", made.left(901_000 - 59_000))
        assertFalse(made.hasRunOut(900_999))
        assertTrue(made.hasRunOut(901_000))
    }

    @Test fun aCodeFromAnOlderServerDoesntRunOut() {
        val made = MadeCode.of("Sam", share(), asked = 0)
        assertNull(made.left())
        assertFalse(made.hasRunOut(Long.MAX_VALUE))
    }

    @Test fun whatIsAskedFor() {
        val body = FriendShares(photos = true).request(" Sam ", LocalDate.of(2026, 6, 25), null, "https://h.example")
        assertEquals("""{"name":"Sam","rides":true,"segments":true,"foods":true,"out_now":false,"photos":true,"since":"2026-06-25","server_url":"https://h.example"}""",
            body.toString())
        assertEquals("false", FriendShares(activities = false, photos = true).request("Sam", null, null, "x")["photos"].toString())
        assertFalse(FriendShares(activities = false, segments = false, foods = false, outNow = true).any)
    }

    @Test fun theDates() {
        val today = LocalDate.of(2026, 12, 25)
        val since = LocalDate.of(2026, 1, 1)
        assertEquals(null to null, ShareRange.All.window(since, today, today))
        assertEquals(LocalDate.of(2026, 6, 25) to null, ShareRange.SixMonths.window(since, today, today))
        assertEquals(LocalDate.of(2026, 11, 25) to null, ShareRange.Month.window(since, today, today))
        assertEquals(today to null, ShareRange.Today.window(since, today, today))
        assertEquals(since to today, ShareRange.Custom.window(since, today, today))
        assertEquals(since to null, ShareRange.Custom.window(since, null, today))
    }

    @Test fun whoACodeConnectsTo() {
        val got = decode<FriendProbe>("""{"url": "https://h.example", "riders": [{"name": "Al", "isDefault": false}, {"name": "Sam", "isDefault": true}]}""")
        assertEquals("Sam", got.first?.shownAs)
        assertEquals("", FriendProbe.Rider("Default rider", true).shownAs)
        assertNull(decode<FriendProbe>("""{"url": "https://h.example", "riders": []}""").first)
    }

    @Test fun photosAndNewCodesNeedApi23WithFriendsOn() {
        val new = PingInfo(api = 23)
        assertTrue(new.hasFriendPhotos && new.canRenewFriendCode)
        for (ping in listOf(PingInfo(api = 22), PingInfo(api = 23, featuresOff = listOf("friends")))) {
            assertFalse(ping.hasFriendPhotos || ping.canRenewFriendCode)
        }
    }
}
