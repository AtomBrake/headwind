package io.github.atombrake.headwind.ui

import org.junit.Assert.assertEquals
import org.junit.Test

class ImagesTest {
    @Test fun zwiftsMapsComeDownToAtMost2048OnTheLongerSide() {
        assertEquals(4, sampleSize(8192, 6144, 2048))      // Watopia
        assertEquals(8, sampleSize(4096, 12288, 2048))     // New York, the longer side its height
        assertEquals(4, sampleSize(6144, 6144, 2048))      // France: 2 would leave 3072
        assertEquals(2, sampleSize(4096, 4096, 2048))      // London
    }

    @Test fun anImageThatFitsIsDecodedWhole() {
        assertEquals(1, sampleSize(2048, 2048, 2048))      // Crit City
        assertEquals(1, sampleSize(640, 480, 2048))
        assertEquals(2, sampleSize(2049, 100, 2048))
    }

    @Test fun anUnreadableImageIsLeftToTheDecoder() {
        assertEquals(1, sampleSize(-1, -1, 2048))          // what BitmapFactory gives as the size of something that isn't an image
    }
}
