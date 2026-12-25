package io.github.atombrake.headwind.ui

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Matrix
import android.net.Uri
import androidx.core.graphics.scale
import androidx.exifinterface.media.ExifInterface
import io.github.atombrake.headwind.core.AppError
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException

/**
 * Photos for the server, as PhotoPrep in the iPhone app: each is drawn again as an upright JPEG of at most 1600 px (photos.FULL), thus its own
 * metadata stays behind. A photo for an activity ([keepPlace]) keeps only where and when it was taken. The server reads these to put it on the
 * map of the activity, and then removes them.
 */
internal object PhotoPrep {
    const val MAX_SIDE = 1600
    private const val QUALITY = 84

    private val PLACE = listOf(ExifInterface.TAG_GPS_LATITUDE, ExifInterface.TAG_GPS_LATITUDE_REF, ExifInterface.TAG_GPS_LONGITUDE, ExifInterface.TAG_GPS_LONGITUDE_REF)
    private val TIME = listOf(ExifInterface.TAG_DATETIME_ORIGINAL, ExifInterface.TAG_OFFSET_TIME_ORIGINAL)

    /** The tags to keep, from all that the photo has: the position only with its four parts, and the offset only with its time. */
    fun kept(read: (String) -> String?): Map<String, String> {
        val place = PLACE.mapNotNull { tag -> read(tag)?.let { tag to it } }
        val time = TIME.mapNotNull { tag -> read(tag)?.let { tag to it } }
        return (if (place.size == PLACE.size) place else emptyList()).plus(if (read(TIME[0]) != null) time else emptyList()).toMap()
    }

    suspend fun jpeg(context: Context, uri: Uri, keepPlace: Boolean): ByteArray = withContext(Dispatchers.IO) {
        try {
            val bytes = context.contentResolver.openInputStream(uri)?.use { it.readBytes() } ?: throw unreadable()
            jpeg(bytes, keepPlace, context.cacheDir) ?: throw unreadable()
        } catch (e: IOException) {
            throw AppError.Validation("The app could not read the selected photo: ${e.message ?: "file access failed"}")
        } catch (e: SecurityException) {
            throw unreadable()
        }
    }

    private fun unreadable() = AppError.Validation("The app could not read the selected photo.")

    /** Null when [bytes] is not a picture that this phone can read. */
    fun jpeg(bytes: ByteArray, keepPlace: Boolean, folder: File): ByteArray? {
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
        // Not below the size to send: twice as large at the most, and then scaled
        val sample = sampleSize(bounds.outWidth, bounds.outHeight, MAX_SIDE * 2 - 1)
        val first = BitmapFactory.decodeByteArray(bytes, 0, bytes.size, BitmapFactory.Options().apply { inSampleSize = sample }) ?: return null
        val exif = runCatching { ExifInterface(bytes.inputStream()) }.getOrNull()
        val sized = maxOf(first.width, first.height).let { long ->
            if (long <= MAX_SIDE) first
            else first.scale((first.width.toLong() * MAX_SIDE / long).toInt().coerceAtLeast(1), (first.height.toLong() * MAX_SIDE / long).toInt().coerceAtLeast(1))
        }
        val upright = turned(sized, exif)
        val file = File.createTempFile("photo", ".jpg", folder)
        try {
            file.outputStream().use { if (!upright.compress(Bitmap.CompressFormat.JPEG, QUALITY, it)) return null }
            val keep = if (keepPlace && exif != null) kept(exif::getAttribute) else emptyMap()
            if (keep.isNotEmpty()) ExifInterface(file).apply {
                keep.forEach { (tag, value) -> setAttribute(tag, value) }
                saveAttributes()
            }
            return file.readBytes()
        } finally {
            file.delete()
        }
    }

    /** A camera stores the picture as its sensor had it, with the turn to make in the metadata. */
    private fun turned(bitmap: Bitmap, exif: ExifInterface?): Bitmap {
        val degrees = exif?.rotationDegrees ?: 0
        val flipped = exif?.isFlipped == true
        if (degrees == 0 && !flipped) return bitmap
        val matrix = Matrix().apply {
            if (flipped) postScale(-1f, 1f)
            postRotate(degrees.toFloat())
        }
        return Bitmap.createBitmap(bitmap, 0, 0, bitmap.width, bitmap.height, matrix, true)
    }
}
