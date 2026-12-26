package io.github.atombrake.headwind.core

import io.github.atombrake.headwind.core.PhotoSuggestions.Access
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The photos on the phone from the time of an activity, as PhotoSuggestionTests of the iPhone app. */
class PhotoSuggestionsTest {
    private val start = 1_790_838_000_000           // 2026-10-01T07:00:00Z

    private fun read(json: String) = ApiClient.reply(json.encodeToByteArray(), 200, ActivityDetail.serializer())

    @Test fun theDetailHasTheSpanAndWhenEachPhotoWasTaken() {
        val detail = read("""
            {"id": "5", "photo_span": {"from_ms": 1790837700000, "to_ms": 1790841900000},
             "photos": [{"id": 1, "url": "/a.jpg", "taken_ms": 1790838000123}, {"id": 2, "url": "/b.jpg", "taken_ms": null}]}""")
        assertEquals(ActivityDetail.PhotoSpan(start - 300_000, start + 3_900_000), detail.photoSpan)
        assertEquals(listOf(start + 123, null), detail.photos!!.map { it.takenMs })
        assertNull(read("""{"id": "5"}""").photoSpan)
    }

    @Test fun onesThatTheActivityHasAreNotOffered() {
        val found = listOf(0, 123, 456, 5000).map { SuggestedPhoto("$it", start + it) }
        fun left(vararg have: Long) = PhotoSuggestions.missing(found, have.toList()).map { it.uri }
        assertEquals(listOf("0", "123", "456", "5000"), left())
        assertEquals("another one in the same second stays", listOf("0", "456", "5000"), left(start + 123))
        assertEquals("one from the web has its time to the second", listOf("5000"), left(start))
    }

    @Test fun itsTimeGoesUpToTheMillisecond() {
        assertEquals("2026-10-01T07:00:00.007Z", SuggestedPhoto("a", start + 7).taken)
        assertEquals("2026-10-01T07:00:00.000Z", SuggestedPhoto("a", start).taken)
    }

    @Test fun aVideoOnItsWayFromThePickerIsNotOffered() {
        assertEquals(start + 1_800_000, VideoPlace.of(null, "20261001T073000.000Z").takenMs)
        assertEquals(start + 1_800_000, VideoPlace(taken = "2026-10-01T08:30:00+01:00").takenMs)
        assertEquals(start + 1_800_007, VideoPlace(taken = "2026-10-01T07:30:00.007Z").takenMs)
        assertNull(VideoPlace(taken = "yesterday").takenMs)
        assertNull(VideoPlace().takenMs)
        val video = SuggestedPhoto("v", start + 1_800_400, isVideo = true)
        val going = listOf(VideoPlace.of(null, "20261001T073000.000Z").takenMs!!)
        assertEquals("its file says it to the second", emptyList<SuggestedPhoto>(), PhotoSuggestions.missing(listOf(video), going))
    }

    @Test fun aPickedVideoIsFoundOnThePhone() {
        val video = SuggestedPhoto("content://media/external/video/media/33", start, isVideo = true)
        val found = listOf(SuggestedPhoto("content://media/external/images/media/34", start), video)
        assertEquals(video, PhotoSuggestions.picked("content://media/picker/0/com.android.providers.media.photopicker/media/33", found))
        assertEquals(video, PhotoSuggestions.picked("content://com.android.providers.media.documents/document/video%3A33", found))
        assertNull("a picture", PhotoSuggestions.picked("content://media/picker/0/com.android.providers.media.photopicker/media/34", found))
        assertNull("part of a number", PhotoSuggestions.picked("content://media/picker/0/com.android.providers.media.photopicker/media/133", found))
        assertNull("a cloud library", PhotoSuggestions.picked("content://media/picker/0/com.example.cloud/media/33", found))
    }

    @Test fun itIsOffUntilTurnedOnAndADismissedActivityStaysDismissed() {
        var access = Access.None
        val suggestions = PhotoSuggestions(null) { access }
        assertFalse(suggestions.offers("activities/5"))
        suggestions.turn(true)
        access = Access.Some
        suggestions.refreshAccess()
        assertFalse("the athlete refused it when asked", suggestions.offers("activities/5"))
        suggestions.turn(true)
        assertTrue(suggestions.offers("activities/5"))
        suggestions.dismiss("activities/5")
        assertTrue(!suggestions.offers("activities/5") && suggestions.offers("activities/6"))
        access = Access.None
        suggestions.refreshAccess()
        assertFalse("access was taken away", suggestions.offers("activities/6"))
        access = Access.All
        suggestions.turn(false)
        assertFalse(suggestions.offers("activities/6"))
        suggestions.turn(true)
        assertTrue("off and on shows the dismissed ones again", suggestions.offers("activities/5"))
    }

    @Test fun theyAreCountedInWords() {
        val photo = SuggestedPhoto("a", 0)
        val video = SuggestedPhoto("b", 0, isVideo = true)
        assertEquals(listOf("1 photo", "2 videos", "2 photos and 1 video"),
            listOf(listOf(photo), listOf(video, video), listOf(photo, photo, video)).map(SuggestedPhoto::count))
    }
}
