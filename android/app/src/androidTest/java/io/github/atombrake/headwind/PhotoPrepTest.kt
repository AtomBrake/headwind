package io.github.atombrake.headwind

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import androidx.exifinterface.media.ExifInterface
import androidx.test.platform.app.InstrumentationRegistry
import io.github.atombrake.headwind.ui.PhotoPrep
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** A photo as the phone's camera makes it, prepared for the server. It needs the decoder and the metadata of a device, but no server. */
class PhotoPrepTest {
    private val folder = InstrumentationRegistry.getInstrumentation().targetContext.cacheDir

    /** 2400 x 1800 with a red top left corner, and "turn it 90 degrees" in its metadata. */
    private fun fromTheCamera(): ByteArray {
        val bitmap = Bitmap.createBitmap(2400, 1800, Bitmap.Config.ARGB_8888).apply { eraseColor(Color.WHITE) }
        Canvas(bitmap).drawRect(0f, 0f, 600f, 600f, Paint().apply { color = Color.RED })
        val file = File.createTempFile("camera", ".jpg", folder)
        file.outputStream().use { bitmap.compress(Bitmap.CompressFormat.JPEG, 95, it) }
        ExifInterface(file).apply {
            setAttribute(ExifInterface.TAG_ORIENTATION, ExifInterface.ORIENTATION_ROTATE_90.toString())
            setLatLong(51.5, -2.25)
            setAttribute(ExifInterface.TAG_DATETIME_ORIGINAL, "2026:10:20 18:30:00")
            setAttribute(ExifInterface.TAG_OFFSET_TIME_ORIGINAL, "+01:00")
            setAttribute(ExifInterface.TAG_MODEL, "A phone")
            saveAttributes()
        }
        return file.readBytes().also { file.delete() }
    }

    @Test fun itIsUprightSmallerAndKeepsOnlyWhereAndWhen() {
        val out = PhotoPrep.jpeg(fromTheCamera(), keepPlace = true, folder)!!
        val picture = BitmapFactory.decodeByteArray(out, 0, out.size)
        assertEquals(1200 to 1600, picture.width to picture.height)
        assertTrue("The red corner is now at the top right", Color.green(picture.getPixel(1150, 50)) < 80 && Color.green(picture.getPixel(50, 50)) > 200)
        val exif = ExifInterface(out.inputStream())
        assertEquals(51.5, exif.latLong!![0], 0.001)
        assertEquals(-2.25, exif.latLong!![1], 0.001)
        assertEquals("2026:10:20 18:30:00", exif.getAttribute(ExifInterface.TAG_DATETIME_ORIGINAL))
        assertEquals("+01:00", exif.getAttribute(ExifInterface.TAG_OFFSET_TIME_ORIGINAL))
        assertNull(exif.getAttribute(ExifInterface.TAG_MODEL))
        assertEquals(0, exif.rotationDegrees)
    }

    @Test fun withoutThePlaceNothingIsKeptAndWhatIsNoPictureIsRefused() {
        val exif = ExifInterface(PhotoPrep.jpeg(fromTheCamera(), keepPlace = false, folder)!!.inputStream())
        assertNull(exif.latLong)
        assertNull(exif.getAttribute(ExifInterface.TAG_DATETIME_ORIGINAL))
        assertNull(PhotoPrep.jpeg("not a picture".toByteArray(), keepPlace = true, folder))
    }
}
