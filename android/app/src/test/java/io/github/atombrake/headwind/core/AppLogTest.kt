package io.github.atombrake.headwind.core

import kotlinx.coroutines.test.runTest
import mockwebserver3.MockResponse
import mockwebserver3.MockWebServer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Before
import org.junit.Rule
import org.junit.Test
import org.junit.rules.TemporaryFolder
import java.io.IOException
import java.net.ConnectException
import java.net.UnknownHostException
import java.security.cert.CertificateException
import java.time.ZonedDateTime
import java.util.UUID
import javax.net.ssl.SSLHandshakeException
import kotlin.concurrent.thread

/** The cases of AppLogTests.swift. */
class AppLogTest {
    @get:Rule val temp = TemporaryFolder()

    /** What must never reach the log, and turns up in what the code around it handles. */
    private val token = "hw_LogTestToken0123456789abcdefghijklmnop"
    private val host = "logtest-private.example.com"
    private val link = "https://logtest-private.example.com/live/LogTestShareLink"
    private val friendCode = "hwfc_LogTestFriendCode0123456789"
    private val quoted = "$token $link $friendCode 51.987654,-2.123456 173 bpm Zebedee"
    private val secrets = listOf("LogTestToken", "logtest-private", "LogTestShareLink", "hwfc_", "51.98", "-2.123456", "Zebedee", "173 ", "localhost", "127.0.0.1")

    private fun expectNoSecrets(text: String) = secrets.forEach { assertFalse("The log has $it", it in text) }
    private val logged get() = AppLog.file!!.text

    @Before fun start() = AppLog.start(temp.newFolder("logs of the app"))

    @Test fun anErrorIsLoggedByItsKindAndNeverItsMessage() {
        val tls = SSLHandshakeException("$host is not trusted").apply { initCause(CertificateException(quoted)) }
        assertEquals(
            "no answer from the server: SSLHandshakeException (TLS failed) < CertificateException (certificate not trusted)", LogReason.of(AppError.Network(tls)),
        )
        assertEquals(
            "no answer from the server: UnknownHostException (offline, or address not found)",
            LogReason.of(AppError.Network(UnknownHostException("Unable to resolve host \"$host\""))),
        )
        assertEquals("the server answered HTTP 422", LogReason.of(AppError.Server(422, quoted)))
        assertEquals("the server is too old", LogReason.of(AppError.serverTooOld))
        val errors = listOf(
            tls, IOException(quoted, IOException(link)), AppError.Network(ConnectException("Failed to connect to $host")), AppError.Server(422, quoted),
            AppError.Validation(quoted), AppError.Storage(IOException(quoted)), AppError.Unauthorised, AppError.UnexpectedResponse, AppError.NotPaired,
        )
        errors.forEach { expectNoSecrets(LogReason.of(it)) }
    }

    @Test fun aLineSaysWhichRecordingAndHowLong() {
        val id = UUID.fromString("1a2b3c4d-0000-0000-0000-000000000000")
        AppLog.sync.info("{} {} after {}, {} tries{}", LogValue.word(Sport.Run), LogValue.id(id), LogValue.seconds(61.7), LogValue.count(3), LogValue.line(", waiting"))
        assertTrue(logged, logged.endsWith("[sync] Run 1A2B3C4D after 62 s, 3 tries, waiting\n"))
        AppLog.sync.error("{} {}{}", LogValue.id(null), LogValue.seconds(Double.POSITIVE_INFINITY))
        assertTrue("a value that was left out stops nothing", logged.endsWith("[sync] FAILED (no id) ? s?\n"))
    }

    @Test fun theFileIsKeptAcrossRunsAndCapped() {
        val folder = temp.newFolder("logs")
        LogFile(folder, 1000).append("from the run before")
        val file = LogFile(folder, 1000)
        file.append("from this run")
        assertEquals("from the run before\nfrom this run\n", file.text)

        for (i in 0 until 500) file.append("line $i")
        assertTrue(folder.listFiles()!!.sumOf { it.length() } <= 2000)
        assertTrue(file.text.endsWith("line 498\nline 499\n") && "from the run before" !in file.text)
        val kept = file.text.trim().lines().map { it.removePrefix("line ").toInt() }
        assertEquals("no line lost or cut where the files change over", (kept[0]..499).toList(), kept)
    }

    @Test fun writersOnSeveralThreadsDoNotCutEachOthersLines() {
        val file = LogFile(temp.newFolder("threads"))
        (0 until 8).map { t -> thread { for (i in 0 until 25) file.append("line $t.$i end") } }.forEach { it.join() }
        val lines = file.text.trim().lines()
        assertTrue(lines.size == 200 && lines.all { it.startsWith("line ") && it.endsWith(" end") })
    }

    @Test fun theExportHasTheVersionsAndTheLog() {
        val log = LogFile(temp.newFolder("export"))
        log.append("the phone's line")
        val folder = temp.newFolder("shared")
        folder.resolve("yesterday's.txt").writeText("old")
        val file = LogExport.write(log, folder, ZonedDateTime.parse("2026-12-24T10:31:07.214+01:00"))
        assertEquals("Headwind log 2026-12-24.txt", file.name)
        assertEquals("only the last one stays on the phone", listOf(file), folder.listFiles()!!.toList())
        val text = file.readText()
        assertTrue(text, text.startsWith("== Android phone ==\nApp ${LogExport.version}, Android "))
        assertTrue(text, text.endsWith("\nWritten 2026-12-24T10:31:07+01:00\n\nthe phone's line\n"))
    }

    @Test fun aRunStartsWithItsVersion() {
        val folder = temp.newFolder("runs")
        AppLog.start(folder)
        AppLog.start(folder)
        assertEquals(2, logged.trim().lines().count { "[app] Started: Headwind ${LogExport.version}" in it })
    }

    /** The app's own code, against a server that answers with everything the log must not have. */
    @Test fun pairingAndAFriendsCodeLeaveNoTrace() = runTest {
        MockWebServer().use { server ->
            server.start()
            val candidate = Pairing(server.url("/").toString().trimEnd('/'), token)
            val session = Session(MemoryPairingStore(), null)
            fun reply(status: Int, body: String) = server.enqueue(MockResponse.Builder().code(status).body(body).build())

            reply(422, """{"error": "Refused $quoted"}""")
            runCatching { session.pair(candidate) }
            assertTrue(logged, logged.endsWith("[sync] FAILED Pairing: the server answered HTTP 422\n"))
            reply(200, """{"ok": true, "api": 25, "rider": "Zebedee"}""")
            session.pair(candidate)
            assertTrue(logged, logged.endsWith("[sync] Paired, server API 25\n"))
            reply(500, """{"error": "$quoted"}""")
            session.refreshInfo()
            assertTrue(logged, logged.endsWith("[sync] FAILED Asking the server for its settings: the server answered HTTP 500\n"))
            session.offer("headwind://friend?c=$friendCode")
            session.offer("headwind://pair?u=https%3A%2F%2F$host&t=$token")
            reply(401, "{}")
            runCatching { session.load<ActivityPage>(ActivityPath.LIST) }
            assertTrue(logged, "[sync] FAILED The server refused this phone's token (HTTP 401)\n" in logged)
            runCatching { session.pair("not a link $token") }
            assertTrue(logged, logged.endsWith("[sync] FAILED Pairing: not a pairing link\n"))
        }
        expectNoSecrets(logged)
    }
}
