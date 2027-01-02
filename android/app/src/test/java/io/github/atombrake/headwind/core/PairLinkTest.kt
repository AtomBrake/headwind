package io.github.atombrake.headwind.core

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertThrows
import org.junit.Assert.assertTrue
import org.junit.Test

/** The same cases as PairLinkTests in ios/HeadwindTests/HeadwindTests.swift. */
class PairLinkTest {
    private val token = "hw_TestOnlyNotARealToken0123456789abcdefghij"

    private fun failure(body: () -> Any): String? = try { body(); null } catch (e: AppError) { e.message }

    @Test fun parsesTheQrLink() {
        val p = PairLink.offer("headwind://pair?u=https%3A%2F%2Fbike.example.com%2Fhw&t=$token")
        assertEquals("https://bike.example.com/hw", p.server)
        assertEquals(token, p.token)
        assertEquals("bike.example.com", p.host)
    }

    @Test fun aPlusInTheLinkStaysAPlus() {
        assertEquals("${token}+x", PairLink.offer("headwind://pair?u=https%3A%2F%2Fa.example&t=${token}+x").token)
    }

    @Test fun trimsWhitespaceAndTrailingSlashes() {
        val p = PairLink.make("  https://bike.example.com//\n", " $token ")
        assertEquals("https://bike.example.com", p.server)
        assertEquals(token, p.token)
    }

    @Test fun readsALinkWithAOneTimeCode() {
        val code = "hwp_TestOnlyNotARealCode0123456789abcdefghij"
        assertEquals(PairOffer("https://bike.example.com", code = code), PairLink.offer("headwind://pair?u=https%3A%2F%2Fbike.example.com&c=$code"))
        assertEquals(AppError.notAPairingLink.message, failure { PairLink.offer("headwind://pair?u=https%3A%2F%2Fbike.example.com&c=hwp_short") })
        assertEquals(AppError.notAPairingLink.message, failure { PairLink.offer("headwind://pair?u=https%3A%2F%2Fbike.example.com&c=$token") })
        assertEquals(AppError.insecureServer.message, failure { PairLink.offer("headwind://pair?u=http%3A%2F%2Fbike.example.com&c=$code") })
    }

    @Test fun theCaseOfAPathIsPartOfTheAddress() {
        val here = Pairing("https://example.com/Sam", token)
        assertTrue(here.isSameServer("HTTPS://Example.com/Sam"))
        assertFalse(here.isSameServer("https://example.com/sam"))
        assertFalse(here.isSameServer("https://example.com") || here.isSameServer("http://example.com/Sam") || here.isSameServer("https://example.com:8443/Sam"))
        assertFalse(isSameServer(null, null) || isSameServer(here.server, null))
    }

    @Test fun rejectsOtherLinks() {
        assertEquals(AppError.notAPairingLink.message, failure { PairLink.offer("https://bike.example.com") })
        assertEquals(AppError.notAPairingLink.message, failure { PairLink.offer("headwind://open?u=x") })
    }

    @Test fun rejectsPlainHttpExceptLocalDebug() {
        assertEquals(AppError.insecureServer.message, failure { PairLink.make("http://bike.example.com", token, allowsLocalHttp = true) })
        assertEquals(AppError.insecureServer.message, failure { PairLink.make("http://192.168.1.20:5001", token, allowsLocalHttp = true) })
        assertEquals(AppError.insecureServer.message, failure { PairLink.make("http://localhost:5001", token, allowsLocalHttp = false) })
        assertThrows(AppError::class.java) { PairLink.make("ftp://localhost", token, allowsLocalHttp = true) }
        assertEquals("http://localhost:5001", PairLink.make("http://localhost:5001", token, allowsLocalHttp = true).server)
    }

    @Test fun rejectsMissingOrMalformedTokens() {
        assertEquals(AppError.badToken.message, failure { PairLink.make("https://a.example", "") })
        assertEquals(AppError.badToken.message, failure { PairLink.make("https://a.example", "abc_123456789012345678901") })
        assertEquals(AppError.badToken.message, failure { PairLink.offer("headwind://pair?u=https%3A%2F%2Fa.example") })
        assertEquals(AppError.missingServer.message, failure { PairLink.make("", token) })
    }
}
