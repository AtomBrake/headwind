package io.github.atombrake.headwind

import android.Manifest
import android.content.ContentUris
import android.content.ContentValues
import android.graphics.Bitmap
import android.graphics.Color
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import androidx.compose.ui.test.assertIsNotEnabled
import androidx.compose.ui.test.assertIsOff
import androidx.compose.ui.test.assertIsOn
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.exifinterface.media.ExifInterface
import androidx.test.platform.app.InstrumentationRegistry
import io.github.atombrake.headwind.core.ActivityDetail
import kotlinx.coroutines.runBlocking
import kotlinx.serialization.json.JsonElement
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.io.File
import java.time.Instant
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter

/**
 * hw_photos: photos on the phone from the time of an activity are offered on its page. The test puts three in the library, two of them from that
 * time, and deletes all it made. It gives the app its access itself: the question of the system isn't part of the app.
 */
class PhotoSuggestionsUiTest : LiveServerTest() {
    private val phone = InstrumentationRegistry.getInstrumentation()
    private val resolver = phone.targetContext.contentResolver

    /** A photo as the camera saves it, taken then. */
    private fun take(at: Long, colour: Int): Uri {
        val clock = DateTimeFormatter.ofPattern("yyyy:MM:dd HH:mm:ss").withZone(ZoneOffset.UTC)
        val file = File.createTempFile("camera", ".jpg", phone.targetContext.cacheDir)
        file.outputStream().use { Bitmap.createBitmap(800, 600, Bitmap.Config.ARGB_8888).apply { eraseColor(colour) }.compress(Bitmap.CompressFormat.JPEG, 90, it) }
        ExifInterface(file).apply {
            setAttribute(ExifInterface.TAG_DATETIME_ORIGINAL, clock.format(Instant.ofEpochMilli(at)))
            setAttribute(ExifInterface.TAG_OFFSET_TIME_ORIGINAL, "+00:00")
            saveAttributes()
        }
        val uri = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, ContentValues().apply {
            put(MediaStore.MediaColumns.DISPLAY_NAME, "headwind-test-$at.jpg")
            put(MediaStore.MediaColumns.MIME_TYPE, "image/jpeg")
            put(MediaStore.MediaColumns.RELATIVE_PATH, "DCIM/Camera/")
            put(MediaStore.MediaColumns.DATE_TAKEN, at)
            put(MediaStore.MediaColumns.IS_PENDING, 1)
        })!!
        resolver.openOutputStream(uri)!!.use { out -> file.inputStream().use { it.copyTo(out) } }
        resolver.update(uri, ContentValues().apply { put(MediaStore.MediaColumns.IS_PENDING, 0) }, null, null)
        file.delete()
        return uri
    }

    private fun tiles() = compose.onAllNodesWithTag("suggested-tile").fetchSemanticsNodes().size

    @Test fun photosFromTheActivityAreOfferedAddedAndDismissed() {
        assumeTrue("The test writes to the library as Android 10 and later let it", Build.VERSION.SDK_INT >= 29)
        val id = activityFrom("hw_photos")
        fun detail() = runBlocking { api.get<ActivityDetail>("activities/$id", mapOf("videos" to "1")) }
        val span = detail().photoSpan!!
        val before = detail().photos.orEmpty().map { it.id }
        val permissions = if (Build.VERSION.SDK_INT >= 33) listOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO) else listOf(Manifest.permission.READ_EXTERNAL_STORAGE)
        permissions.forEach { phone.uiAutomation.grantRuntimePermission(phone.targetContext.packageName, it) }
        val first = (span.fromMs / 1000 + 600) * 1000
        val made = listOf(take(first, Color.RED), take(first + 60_000, Color.BLUE), take(span.toMs + 3_600_000, Color.GREEN))
        try {
            tab("Settings")
            val switch = compose.onNodeWithTag("settings-suggest-photos").performScrollTo()
            if (runCatching { switch.assertIsOff() }.isFailure) switch.performClick()
            switch.assertIsOff().performClick()
            switch.assertIsOn()

            open(id)
            waitForTag("suggested-photos").performScrollTo()
            compose.waitUntil("the two from its time", 15_000) { tiles() == 2 }
            compose.onNodeWithText("2 photos. Select the ones to add.").assertExists()
            compose.onNodeWithTag("suggested-add").assertIsNotEnabled()
            compose.onAllNodesWithTag("suggested-tile")[0].performClick()
            compose.onNodeWithTag("suggested-add").performClick()
            compose.waitUntil("it is on the server", 30_000) { detail().photos.orEmpty().size == before.size + 1 }
            val added = detail().photos.orEmpty().last()
            assertEquals(first, added.takenMs)
            assertEquals("its time gives its place", "time", added.placedBy)
            compose.waitUntil("only the other one is left", 15_000) { tiles() == 1 }

            compose.onNodeWithTag("suggested-dismiss").performScrollTo().performClick()
            compose.waitUntil("nothing is offered", 5_000) { !has("suggested-photos") }
        } finally {
            made.forEach { resolver.delete(ContentUris.withAppendedId(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, ContentUris.parseId(it)), null, null) }
            runBlocking { (detail().photos.orEmpty().map { it.id } - before.toSet()).forEach { api.delete<JsonElement>("activities/$id/photos/$it") } }
        }
    }
}
