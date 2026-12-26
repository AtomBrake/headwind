package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.content.edit
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

/** A photo or a video on the phone that was taken during an activity. [uri]: its content address. [takenMs]: as [ActivityDetail.Photo.takenMs]. */
data class SuggestedPhoto(val uri: String, val takenMs: Long, val isVideo: Boolean = false) {
    /** Goes up with it: the server puts it on the map by this, and the app knows it by its time later. */
    val taken: String get() = CLOCK.format(Instant.ofEpochMilli(takenMs))

    companion object {
        private val CLOCK = DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm:ss.SSS'Z'").withZone(ZoneOffset.UTC)

        /** "1 photo", "3 videos" or "5 photos and 1 video". */
        fun count(photos: List<SuggestedPhoto>): String {
            val videos = photos.count { it.isVideo }
            return listOf(photos.size - videos to "photo", videos to "video").filter { it.first > 0 }
                .joinToString(" and ") { (n, noun) -> "$n $noun${if (n == 1) "" else "s"}" }
        }
    }
}

/**
 * Offers the photos and videos that were taken during an activity, on its page (api 34), as ios/Headwind/Activities/PhotoSuggestions.swift. Off
 * until the athlete turns it on in Settings, as it needs access to the photos, which the photo picker doesn't. Nothing leaves the phone before
 * the athlete adds it.
 */
class PhotoSuggestions(private val prefs: SharedPreferences?, private val look: () -> Access) {
    enum class Access { All, Some, None }

    private var isOn by mutableStateOf(prefs?.getBoolean(ON, false) ?: false)

    /** What Android lets the app see now. */
    var access by mutableStateOf(look())
        private set

    /** The activities whose suggestions the athlete dismissed, the newest last. */
    private var dismissed by mutableStateOf(prefs?.getString(DISMISSED, null)?.split('\n').orEmpty())

    /** Turned on, and the phone still lets the app see at least some photos. */
    val active: Boolean get() = isOn && access != Access.None

    /** After the request for access: it stays off when the athlete refused. */
    fun turn(on: Boolean) {
        refreshAccess()
        isOn = on && access != Access.None
        if (on) dismissed = emptyList()                 // those dismissed before come back
        save()
    }

    /** The athlete can change it in the settings of Android. */
    fun refreshAccess() { access = look() }

    fun offers(activity: String): Boolean = active && activity !in dismissed

    fun dismiss(activity: String) {
        dismissed = (dismissed - activity + activity).takeLast(500)
        save()
    }

    private fun save() { prefs?.edit { putBoolean(ON, isOn); putString(DISMISSED, dismissed.joinToString("\n").ifEmpty { null }) } }

    companion object {
        private const val ON = "on"
        private const val DISMISSED = "dismissed"

        /** The video of [found] that the photo picker gave as [uri], which ends in the same number, or null. Android's own picker only: a cloud
         * library has numbers of its own. */
        fun picked(uri: String, found: List<SuggestedPhoto>): SuggestedPhoto? {
            if ("com.android.providers.media" !in uri) return null
            val id = uri.replace("%3A", ":").takeLastWhile { it.isDigit() }.ifEmpty { return null }
            return found.find { it.isVideo && it.uri.substringAfterLast('/') == id }
        }

        /** Those of [found] that the activity doesn't have yet. [have]: when each of its photos was taken. One that came from the web or the
         * picker has its time to the second only. */
        fun missing(found: List<SuggestedPhoto>, have: List<Long>): List<SuggestedPhoto> {
            val exact = have.toSet()
            val seconds = have.filter { it % 1000 == 0L }.map { it / 1000 }.toSet()
            return found.filter { it.takenMs !in exact && it.takenMs / 1000 !in seconds }
        }
    }
}
