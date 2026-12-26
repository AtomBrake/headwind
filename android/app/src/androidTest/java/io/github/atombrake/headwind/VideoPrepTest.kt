package io.github.atombrake.headwind

import android.media.MediaExtractor
import android.media.MediaFormat
import androidx.test.platform.app.InstrumentationRegistry
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.ui.VideoPrep
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertThrows
import org.junit.Test
import java.io.File

/** A video prepared for the server, with the video codecs of a device but no server. hevc-4k.mov is generated, and the iPhone's tests use it too. */
class VideoPrepTest {
    private val phone = InstrumentationRegistry.getInstrumentation()
    private val folder = phone.targetContext.cacheDir

    @Test fun aLargeHevcVideoBecomesASmallerH264One() {
        val original = File.createTempFile("video", ".original", folder)
        val target = File.createTempFile("video", ".mp4", folder)
        val tracks = MediaExtractor()
        try {
            phone.context.assets.open("hevc-4k.mov").use { from -> original.outputStream().use { from.copyTo(it) } }
            runBlocking { VideoPrep.prepare(phone.targetContext, original, target) }
            tracks.setDataSource(target.path)
            val formats = (0 until tracks.trackCount).map(tracks::getTrackFormat).associateBy { it.getString(MediaFormat.KEY_MIME) }
            assertEquals(setOf("video/avc", "audio/mp4a-latm"), formats.keys)
            val picture = formats.getValue("video/avc")
            assertEquals(1920 to 1080, picture.getInteger(MediaFormat.KEY_WIDTH) to picture.getInteger(MediaFormat.KEY_HEIGHT))
            assertFalse("It doesn't say where it was taken", "+51.7" in target.readText(Charsets.ISO_8859_1))
            assertNotNull(VideoPrep.frame(target, 200))
        } finally {
            tracks.release()
            original.delete()
            target.delete()
        }
    }

    @Test fun whatIsNoVideoIsRefused() {
        val file = File.createTempFile("video", ".original", folder).apply { writeText("no video") }
        val refused = assertThrows(AppError.Validation::class.java) { runBlocking { VideoPrep.prepare(phone.targetContext, file, File(folder, "none.mp4")) } }
        assertEquals("The app could not read that video.", refused.message)
        file.delete()
    }
}
