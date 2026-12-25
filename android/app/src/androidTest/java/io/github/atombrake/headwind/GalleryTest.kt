package io.github.atombrake.headwind

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollToNode
import io.github.atombrake.headwind.core.GalleryPage
import kotlinx.coroutines.runBlocking
import org.junit.Assume.assumeTrue
import org.junit.Test

/** The gallery, against a server with photos and at least one video (api 30). It changes nothing there. */
class GalleryTest : LiveServerTest() {
    private fun page(vararg filters: Pair<String, String>) = runBlocking { api.get<GalleryPage>("gallery", mapOf(*filters)) }

    private fun openGallery() {
        tab("Activities")
        waitForTag("gallery-row").performClick()
        waitForTag("gallery")
    }

    @Test fun aPhotoOpensLargeAndThenItsActivity() {
        val photo = page("show" to "photos").items.firstOrNull()
        assumeTrue("The server needs a photo", photo != null)
        openGallery()
        compose.onNodeWithTag("gallery").performScrollToNode(hasTestTag("gallery-photo"))
        compose.onAllNodesWithTag("gallery-photo").onFirst().performClick()
        waitForTag("gallery-viewer").assertIsDisplayed()
        waitFor(hasContentDescription("Activity photo"))
        compose.onNodeWithText("Open the activity").performClick()
        waitForTag("activity-page")
        back()
        waitForTag("gallery")
        back()
        waitForTag("activities")
    }

    @Test fun aLargePhotoAndTheFilterStayWhenThePhoneTurns() {
        val photos = page("show" to "photos")
        assumeTrue("The server needs a photo", photos.items.isNotEmpty())
        openGallery()
        waitFor(hasContentDescription("Show")).performClick()
        waitForText("Photos only").performClick()
        waitFor(hasText(GalleryPage.counted(photos.photos!!, 0)))
        waitForTag("gallery-photo").performClick()
        waitForTag("gallery-viewer")
        compose.activityRule.scenario.recreate()                                    // what turning the phone does
        waitForTag("gallery-viewer")
        waitForText("Close").performClick()
        waitFor(hasText(GalleryPage.counted(photos.photos!!, 0)))
    }

    @Test fun aFilterShowsOnlyTheVideosAndAnotherAllAgain() {
        val videos = page("show" to "videos")
        assumeTrue("The server needs a video", videos.items.isNotEmpty())
        openGallery()
        waitFor(hasContentDescription("Show")).performClick()
        waitForText("Videos only").performClick()
        waitFor(hasText(GalleryPage.counted(0, videos.videos!!)))
        waitForTag("gallery-video").performClick()
        waitForTag("video-player")
        waitForText("Close").performClick()
        waitFor(hasContentDescription("Show")).performClick()
        waitForText("Photos and videos").performClick()
        val all = page()
        waitFor(hasText(GalleryPage.counted(all.photos!!, all.videos!!)))
    }

    @Test fun scrollingLoadsTheNextPage() {
        val first = page("limit" to "60")
        assumeTrue("The server needs more than 60 photos", first.after != null)
        openGallery()
        val next = page("after" to first.after!!).items.last().activity
        compose.waitUntil(30_000) {
            runCatching { compose.onNodeWithTag("gallery").performScrollToNode(hasText(next.title)) }.isSuccess
        }
    }
}
