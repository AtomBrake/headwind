package io.github.atombrake.headwind.core

import android.os.Build
import android.system.ErrnoException
import android.util.Log
import io.github.atombrake.headwind.BuildConfig
import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.net.ConnectException
import java.net.SocketException
import java.net.SocketTimeoutException
import java.net.UnknownHostException
import java.security.cert.CertificateException
import java.time.LocalDate
import java.time.ZonedDateTime
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.Locale
import java.util.UUID
import java.util.concurrent.CancellationException
import javax.net.ssl.SSLException
import kotlin.math.abs
import kotlin.math.roundToLong

/**
 * What the app logs, a category each, so that a failed upload or a dropped sensor can be traced afterwards. The Android side of
 * ios/Shared/AppLog.swift. Every line goes to logcat (tag "Headwind") and to a small file on the phone ([LogFile]), because an app can read
 * only a short part of logcat, and not that of its earlier runs. Settings → Export logs shares the file ([LogExport]).
 *
 * Say what happened and why it failed, not every GPS point or reading. Never a token, a link, a friend's code, a position, a health figure, a
 * name or a server's address. The words of a line are written in the code, and a value goes in only as a [LogValue], which has no kind for a
 * string. tests/test_app_logging.py checks that the words are plain, with nothing put into them.
 */
object AppLog {
    /** Pairing, the server's /ping and the food diary's queue. */
    val sync = LogChannel("sync")

    /** A recording: start, pauses, end, and gaps in the GPS. */
    val recording = LogChannel("recording")

    /** The recordings on the phone, and their way to the server. */
    val upload = LogChannel("upload")

    /** The readings that go to /api/v1/live. */
    val live = LogChannel("live")

    /** This phone's log; null until [start]. */
    @Volatile var file: LogFile? = null
        private set

    /** The first line of each run says which version it is. */
    fun start(folder: File) {
        file = LogFile(folder)
        file?.append(LogChannel.stamped("app", "Started: Headwind ${LogExport.version}, ${LogExport.system}"))
    }
}

class LogChannel(private val name: String) {
    /** AppLog.sync.info("Paired, server API {}", count(api)): each {} takes the next value. */
    fun info(words: String, vararg values: LogValue) {
        val text = LogValue.line(words, *values).text
        Log.i(TAG, "[$name] $text")
        AppLog.file?.append(stamped(name, text))
    }

    /** Something failed; end it with why(error). */
    fun error(words: String, vararg values: LogValue) {
        val text = "FAILED " + LogValue.line(words, *values).text
        Log.e(TAG, "[$name] $text")
        AppLog.file?.append(stamped(name, text))
    }

    companion object {
        private const val TAG = "Headwind"
        private val time = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSSxxx", Locale.ROOT)

        /** "2026-12-24T10:31:07.214+00:00 [sync] Unpaired" */
        internal fun stamped(category: String, text: String, at: ZonedDateTime = ZonedDateTime.now()) = "${time.format(at)} [$category] $text"
    }
}

/** A value in a line. Only the kinds here exist, so a string from a server, a sensor or the user can't get in by mistake. */
class LogValue private constructor(internal val text: String) {
    companion object {
        /** How many of something. Not a health figure. */
        fun count(n: Int) = LogValue(n.toString())

        /** A length of time, to the second. */
        fun seconds(s: Double) = LogValue(if (s.isFinite() && abs(s) < 1e9) "${s.roundToLong()} s" else "? s")

        /** The first part of a recording's or a sensor's id: enough to follow it through the log, and to find a recording's on the server. */
        fun id(id: UUID?) = LogValue(id?.toString()?.take(8)?.uppercase(Locale.ROOT) ?: "(no id)")

        /** One of an enum's own words: a sport, a kind of sensor. */
        fun word(word: Enum<*>) = LogValue(word.name)

        /** Another line, for a phrase that only some have: if (moving) line(" at the new address") else line(""). */
        fun line(words: String, vararg values: LogValue): LogValue {
            val parts = words.split("{}")
            return LogValue(parts.withIndex().joinToString("") { (i, part) -> if (i == 0) part else (values.getOrNull(i - 1)?.text ?: "?") + part })
        }

        /** Why something failed: [LogReason]. */
        fun why(error: Throwable) = LogValue(LogReason.of(error))
    }
}

/**
 * An error as the log gives it: its kind and code, never its message. A system message can name the server ("Unable to resolve host
 * bike.example.com"), and the server's own can quote what it was sent.
 */
object LogReason {
    fun of(error: Throwable): String = when (error) {
        is AppError.Network -> "no answer from the server: ${error.cause?.let { code(it) } ?: "no reason"}"
        is AppError.Validation -> own[error] ?: "the app wouldn't take it"
        is AppError.NotPaired -> "not paired"
        is AppError.Unauthorised -> "the server refused the token (HTTP 401)"
        is AppError.Server -> "the server answered HTTP ${error.status}"
        is AppError.UnexpectedResponse -> "the reply wasn't Headwind's"
        is AppError.Storage -> "couldn't write on this phone: ${error.cause?.let { code(it) } ?: "no reason"}"
        else -> code(error)
    }

    /** The app's own refusals worth telling apart. */
    private val own by lazy {
        mapOf<AppError, String>(
            AppError.serverTooOld to "the server is too old", AppError.notAPairingLink to "not a pairing link", AppError.missingServer to "no address",
            AppError.insecureServer to "not https", AppError.badToken to "not a token",
            AppError.rideTooShort to "too short to save", AppError.sessionTooShort to "too short to save",
        )
    }

    /** "ConnectException (couldn't connect) < ErrnoException 111", with the errors under it. */
    private fun code(error: Throwable, depth: Int = 0): String {
        if (error is AppError) return of(error)
        val number = if (error is ErrnoException) " ${error.errno}" else ""
        val words = words(error)?.let { " ($it)" } ?: ""
        val under = error.cause?.takeIf { depth < 2 && it !== error }?.let { " < " + code(it, depth + 1) } ?: ""
        return error.javaClass.simpleName.ifEmpty { "an error" } + number + words + under
    }

    private fun words(error: Throwable): String? = when (error) {
        is UnknownHostException -> "offline, or address not found"
        is SocketTimeoutException -> "timed out"
        is ConnectException -> "couldn't connect"
        is SocketException -> "connection lost"
        is CertificateException -> "certificate not trusted"
        is SSLException -> "TLS failed"
        is CancellationException -> "cancelled"
        else -> null
    }
}

/**
 * The log on the phone: one line after another, kept across runs. Capped: at [limit] bytes the file becomes the previous one, in place of the one
 * before it, so there are never more than two of them.
 */
class LogFile(private val folder: File, private val limit: Long = STANDARD_LIMIT) {
    private val current get() = File(folder, "headwind.log")
    private val previous get() = File(folder, "headwind.1.log")

    init {
        folder.mkdirs()
    }

    /** Written before this returns, so the last line before a crash is there. A log that can't be written is no reason to stop anything. */
    @Synchronized
    fun append(line: String) {
        val data = (line + "\n").encodeToByteArray()
        try {
            val size = current.length()
            var keep = true
            if (size > 0 && size + data.size > limit) {
                previous.delete()
                keep = current.renameTo(previous)               // couldn't be moved: starting it again holds the cap
            }
            FileOutputStream(current, keep).use { it.write(data) }
        } catch (_: IOException) {
        }
    }

    /** Everything kept, oldest first. */
    val text: String
        @Synchronized get() = listOf(previous, current).joinToString("") { f -> runCatching { f.readText() }.getOrDefault("") }

    companion object {
        const val STANDARD_LIMIT = 512L * 1024
    }
}

/** The log as a text file to share. */
object LogExport {
    val version get() = "${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})"

    /** "Android 17 (API 37), Google Pixel 10 Pro". */
    val system get() = "Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT}), ${Build.MANUFACTURER} ${Build.MODEL}"

    fun text(log: LogFile, now: ZonedDateTime = ZonedDateTime.now()): String = """
        |== Android phone ==
        |App $version, $system
        |Written ${DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(now.truncatedTo(ChronoUnit.SECONDS))}
        |
        |
    """.trimMargin() + log.text

    /** The file for the share sheet, in a cache folder of its own that is emptied each time (res/xml/shared_files.xml). */
    fun write(log: LogFile, folder: File, now: ZonedDateTime = ZonedDateTime.now()): File = try {
        folder.deleteRecursively()
        folder.mkdirs()
        File(folder, "Headwind log ${LocalDate.from(now)}.txt").apply { writeText(text(log, now)) }
    } catch (e: IOException) {
        throw AppError.Storage(e)
    }
}
