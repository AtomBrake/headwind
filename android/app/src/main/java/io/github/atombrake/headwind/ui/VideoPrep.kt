package io.github.atombrake.headwind.ui

import android.content.Context
import android.graphics.Bitmap
import android.media.MediaExtractor
import android.media.MediaFormat
import android.media.MediaMetadataRetriever
import android.os.Build
import androidx.annotation.OptIn
import androidx.core.net.toUri
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.util.UnstableApi
import androidx.media3.container.MdtaMetadataEntry
import androidx.media3.container.Mp4LocationData
import androidx.media3.effect.Presentation
import androidx.media3.transformer.Composition
import androidx.media3.transformer.DefaultEncoderFactory
import androidx.media3.transformer.EditedMediaItem
import androidx.media3.transformer.EditedMediaItemSequence
import androidx.media3.transformer.Effects
import androidx.media3.transformer.ExportException
import androidx.media3.transformer.ExportResult
import androidx.media3.transformer.InAppMp4Muxer
import androidx.media3.transformer.Transformer
import androidx.media3.transformer.VideoEncoderSettings
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.LogValue.Companion.why
import io.github.atombrake.headwind.core.VideoPlace
import io.github.atombrake.headwind.core.VideoPlan
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * Videos for the server, as VideoPrep in the iPhone app: a large one, or one that not every browser plays (HEVC), becomes a smaller H.264 copy
 * (VideoPlan). The server has no encoder.
 */
internal object VideoPrep {
    private class Read(val place: VideoPlace, val plan: VideoPlan?, val isMp4: Boolean, val sound: Boolean)

    private val unreadable = AppError.Validation("The app could not read that video.")

    suspend fun prepare(context: Context, original: File, target: File): VideoPlace {
        val read = withContext(Dispatchers.IO) { read(original) }
        if (read.plan != null) try {
            shrink(context, original, target, read.plan, read.sound)
            return read.place
        } catch (e: ExportException) {
            AppLog.upload.error("Making a video smaller: {}", why(e))
            // This phone can't: the server takes it as it is, if it can
            if (!read.isMp4 || original.length() > VideoPlan.SERVER_BYTES) throw unreadable
        }
        try {
            withContext(Dispatchers.IO) { original.copyTo(target, overwrite = true) }
        } catch (e: IOException) {
            throw AppError.Storage(e)
        }
        return read.place
    }

    private fun read(file: File): Read {
        val reader = MediaMetadataRetriever()
        val tracks = MediaExtractor()
        try {
            reader.setDataSource(file.path)
            tracks.setDataSource(file.path)
            fun number(key: Int) = reader.extractMetadata(key)?.toLongOrNull() ?: 0
            val kinds = (0 until tracks.trackCount).map { tracks.getTrackFormat(it).getString(MediaFormat.KEY_MIME).orEmpty() }
            val picture = kinds.firstOrNull { it.startsWith("video/") } ?: throw unreadable
            val sides = listOf(number(MediaMetadataRetriever.METADATA_KEY_VIDEO_WIDTH), number(MediaMetadataRetriever.METADATA_KEY_VIDEO_HEIGHT)).map { it.toInt() }.sorted()
            val isMp4 = file.inputStream().use { s -> ByteArray(8).also { s.read(it) }.decodeToString(4, 8) == "ftyp" }
            val place = VideoPlace.of(reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_LOCATION), reader.extractMetadata(MediaMetadataRetriever.METADATA_KEY_DATE))
            val plan = VideoPlan.of(sides[0], sides[1], number(MediaMetadataRetriever.METADATA_KEY_DURATION) / 1000.0, file.length(), isMp4 && picture == MimeTypes.VIDEO_H264)
            return Read(place, plan, isMp4, kinds.any { it.startsWith("audio/") })
        } catch (e: AppError) {
            throw e                                     // too long
        } catch (e: IOException) {
            throw unreadable
        } catch (e: RuntimeException) {                 // what the two throw for a file that is not a video
            throw unreadable
        } finally {
            reader.release()
            tracks.release()
        }
    }

    @OptIn(UnstableApi::class)
    private suspend fun shrink(context: Context, original: File, target: File, plan: VideoPlan, sound: Boolean) = withContext(Dispatchers.Main) {
        suspendCancellableCoroutine { waiting ->
            val transformer = Transformer.Builder(context)
                .setVideoMimeType(MimeTypes.VIDEO_H264)
                .setAudioMimeType(MimeTypes.AUDIO_AAC)
                .setEncoderFactory(DefaultEncoderFactory.Builder(context).setRequestedVideoEncoderSettings(VideoEncoderSettings.Builder().setBitrate(plan.bitrate).build()).build())
                // Without where it was taken, which goes beside it: an iPhone's video says it in a key of its own
                .setMuxerFactory(InAppMp4Muxer.Factory { all -> all.removeAll { it is Mp4LocationData || it is MdtaMetadataEntry && "location" in it.key } })
                .addListener(object : Transformer.Listener {
                    override fun onCompleted(composition: Composition, exportResult: ExportResult) = waiting.resume(Unit)
                    override fun onError(composition: Composition, exportResult: ExportResult, exportException: ExportException) = waiting.resumeWithException(exportException)
                }).build()
            val item = EditedMediaItem.Builder(MediaItem.fromUri(original.toUri()))
                .setEffects(Effects(emptyList(), listOf(Presentation.createForShortSide(plan.shortSide)))).build()
            val whole = Composition.Builder(if (sound) EditedMediaItemSequence.withAudioAndVideoFrom(listOf(item)) else EditedMediaItemSequence.withVideoFrom(listOf(item)))
                // H.264 has no HDR, which looks grey without this. OpenGL can do it from Android 10.
                .apply { if (Build.VERSION.SDK_INT >= 29) setHdrMode(Composition.HDR_MODE_TONE_MAP_HDR_TO_SDR_USING_OPEN_GL) }.build()
            waiting.invokeOnCancellation { transformer.cancel() }
            transformer.start(whole, target.path)
        }
    }

    /** A frame half a second in, for a tile. */
    fun frame(file: File, side: Int): Bitmap? = runCatching {
        val reader = MediaMetadataRetriever()
        try {
            reader.setDataSource(file.path)
            reader.getScaledFrameAtTime(500_000, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, side, side)
        } finally {
            reader.release()
        }
    }.getOrNull()

    fun isVideo(context: Context, uri: android.net.Uri): Boolean = context.contentResolver.getType(uri)?.startsWith("video/") == true

    /** For VideoUploads.add. */
    fun copy(context: Context, uri: android.net.Uri): (File) -> Unit = { file ->
        val from = try { context.contentResolver.openInputStream(uri) } catch (e: SecurityException) { throw IOException(e) } ?: throw IOException("no file")
        from.use { input -> file.outputStream().use { input.copyTo(it) } }
    }
}
