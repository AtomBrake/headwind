package io.github.atombrake.headwind.ui

import io.github.atombrake.headwind.core.ActivityDetail
import org.junit.Assert.assertEquals
import org.junit.Test

class MapPhotosTest {
    private val photo = ActivityDetail.Photo(id = 1, url = "/a.jpg", thumbUrl = "/a_t.jpg")
    private val video = ActivityDetail.Photo(id = 2, url = "/b.mp4", thumbUrl = "/b_t.jpg", video = true)
    private val unreadable = ActivityDetail.Photo(id = 3, url = "/c.mp4", video = true)
    private val all = listOf(photo, video, unreadable)

    @Test fun aPhotoWaitsForItsThumbnailAndAVideoIsAPlaySignUntilThen() {
        assertEquals(listOf(video to null, unreadable to null), withThumbs(all, emptyMap<String, String>()))
    }

    @Test fun eachPinHasItsThumbnailOnceItIsHere() {
        assertEquals(listOf(photo to "A", video to "B", unreadable to null), withThumbs(all, mapOf("/a_t.jpg" to "A", "/b_t.jpg" to "B")))
    }
}
