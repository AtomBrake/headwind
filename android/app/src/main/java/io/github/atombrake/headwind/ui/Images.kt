package io.github.atombrake.headwind.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory

/** The [BitmapFactory.Options.inSampleSize] that brings an image's longer side to at most [maxPixels]: a power of two, as the decoder rounds
 *  any other down to one. 1 for an image that already fits, or whose size couldn't be read. */
internal fun sampleSize(width: Int, height: Int, maxPixels: Int): Int {
    val longer = maxOf(width, height)
    var sample = 1
    while (longer > maxPixels.toLong() * sample) sample *= 2
    return sample
}

/** The image decoded straight to at most [maxPixels] on its longer side, never whole first: Android refuses to draw a bitmap over about 100 MB,
 *  and an 8192 x 6144 one takes 201 MB. Null when it isn't an image. */
internal fun decodeAtMost(bytes: ByteArray, maxPixels: Int): Bitmap? {
    val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
    BitmapFactory.decodeByteArray(bytes, 0, bytes.size, bounds)
    val options = BitmapFactory.Options().apply { inSampleSize = sampleSize(bounds.outWidth, bounds.outHeight, maxPixels) }
    return BitmapFactory.decodeByteArray(bytes, 0, bytes.size, options)
}
