package io.github.atombrake.headwind.core

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.atombrake.headwind.core.LogValue.Companion.count
import io.github.atombrake.headwind.core.LogValue.Companion.id
import io.github.atombrake.headwind.core.LogValue.Companion.why
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.sync.Mutex
import kotlinx.coroutines.sync.withLock
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.Json
import java.io.File
import java.io.IOException
import java.time.DateTimeException
import java.time.OffsetDateTime
import java.time.format.DateTimeFormatter
import java.util.UUID
import kotlin.math.min

/** The server's reply to each change of an activity's photos: all of them as they now are, with its videos. */
@Serializable data class PhotosReply(val photos: List<ActivityDetail.Photo> = emptyList())

/** Where and when a video was taken, for the server to put it on the map: the smaller copy that the app makes does not keep it. */
@Serializable
data class VideoPlace(val lat: Double? = null, val lng: Double? = null, val taken: String? = null) {
    val fields: Map<String, String> get() = buildMap {
        if (lat != null && lng != null) { put("lat", "$lat"); put("lng", "$lng") }
        taken?.let { put("taken", it) }
    }

    /** [taken] in milliseconds since 1970: the library and the file can say the same time in different ways. */
    val takenMs: Long? get() = taken?.let { try { OffsetDateTime.parse(it).toInstant().toEpochMilli() } catch (_: DateTimeException) { null } }

    /** What the photo library says of a video wins over its file. */
    fun filled(file: VideoPlace) = VideoPlace(lat ?: file.lat, if (lat == null) file.lng else lng, taken ?: file.taken)

    companion object {
        private val ISO6709 = Regex("""^([+-]\d{1,3}(?:\.\d+)?)([+-]\d{1,3}(?:\.\d+)?)""")
        private val CLOCK = DateTimeFormatter.ofPattern("yyyyMMdd'T'HHmmss[.SSS]XX")

        /** From what Android reads in the file: "+51.5200-000.1003/" and "20261001T073000.000Z". A camera that has no clock says 1904 or 1970. */
        fun of(location: String?, date: String?): VideoPlace {
            val (lat, lng) = location?.let(ISO6709::find)?.destructured?.let { (a, b) -> a.toDouble() to b.toDouble() } ?: (null to null)
            val taken = date?.let { try { OffsetDateTime.parse(it, CLOCK) } catch (_: DateTimeException) { null } }?.takeIf { it.year >= 2000 }
            return VideoPlace(lat, lng, taken?.let(DateTimeFormatter.ISO_OFFSET_DATE_TIME::format))
        }
    }
}

/** How to make a video smaller before it goes up: H.264, which every browser plays, with [shortSide] pixels on its short side. */
data class VideoPlan(val shortSide: Int, val bitrate: Int) {
    companion object {
        /** Below the 100 MB that Cloudflare lets through. The server takes 200 MB (photos.MAX_VIDEO_BYTES). */
        const val TARGET_BYTES = 90L * 1024 * 1024
        const val SERVER_BYTES = 200L * 1024 * 1024
        const val MAX_MINUTES = 10
        private const val SOUND = 200_000L

        /** The short side, its usual bits a second, and the least it still looks good with. */
        private val STEPS = listOf(Triple(1080, 8_000_000L, 5_000_000L), Triple(720, 5_000_000L, 2_500_000L), Triple(480, 2_500_000L, 0L))
        val tooLong = AppError.Validation("That video is too long. The maximum is $MAX_MINUTES minutes.")

        /** Null for one that can go as it is. [plays]: an MP4 or MOV file with H.264. */
        fun of(shortSide: Int, longSide: Int, seconds: Double, bytes: Long, plays: Boolean): VideoPlan? {
            if (plays && shortSide <= 1080 && longSide <= 1920 && bytes <= TARGET_BYTES) return null
            if (seconds > MAX_MINUTES * 60) throw tooLong
            val room = (TARGET_BYTES * 8 * 0.95 / maxOf(seconds, 1.0)).toLong() - SOUND
            val (side, usual, _) = STEPS.first { room >= it.third }
            return VideoPlan(if (shortSide > 0) min(side, shortSide) else side, min(usual, room).toInt())
        }
    }
}

/** A video on its way to an activity. Its file is [VideoUploads]' own copy: as it was picked while [State.Preparing], and then the smaller one. */
@Serializable
data class WaitingVideo(
    /** Its client_id on the server too: a second try after a lost reply adds nothing. */
    @Serializable(StoredId::class) val id: UUID,
    /** The path of the activity, "activities/<id>". */
    val activity: String,
    val server: String,
    val state: State = State.Preparing,
    val place: VideoPlace = VideoPlace(),
    /** Why it did not go up. */
    val message: String? = null,
    val added: Long = 0,
) {
    /** [Failed]: the server or the phone can't use this video. Only the user can try it again or remove it. */
    @Serializable enum class State { Preparing, Waiting, Sending, Failed }
}

/**
 * The videos that go to activities, one after the other (ios/Headwind/Core/VideoUploads.swift). They stay here until the server has them, also
 * when their page closes or the app stops. All of it is on the main thread.
 */
class VideoUploads(
    private val folder: File,
    private val session: Session,
    private val now: () -> Long = System::currentTimeMillis,
    /** Runs [send] with the app closed too. */
    private val onWaiting: () -> Unit = {},
    /** Makes the first file into the second, small enough to send, and reads where and when it was taken. */
    private val prepare: suspend (File, File) -> VideoPlace,
) {
    var videos by mutableStateOf(emptyList<WaitingVideo>())
        private set

    /** Per video, how much of it is on the server, from 0 to 1. */
    val progress = mutableStateMapOf<UUID, Float>()

    /** The photos of the activity that got the last video, for its page. */
    var arrived by mutableStateOf<Pair<String, List<ActivityDetail.Photo>>?>(null)
        private set
    private val sending = Mutex()
    val isSending: Boolean get() = sending.isLocked
    private val index = File(folder, "index.json")

    init {
        folder.mkdirs()
        load()
    }

    fun of(activity: String): List<WaitingVideo> = videos.filter { it.activity == activity && here(it) }

    /** Something can go up now. */
    val waits: Boolean get() = videos.any { here(it) && it.state != WaitingVideo.State.Failed }

    private fun here(video: WaitingVideo) = isSameServer(video.server, session.pairing?.server)

    /**
     * Keeps a copy of a picked video, which [write] puts in the file it is given. [place]: where and when it was taken, if that is known already.
     * [on]: the server that has the activity, because the phone can be paired with another one while a file is copied.
     */
    suspend fun add(activity: String, place: VideoPlace = VideoPlace(), on: String? = session.pairing?.server, write: (File) -> Unit) {
        val server = on ?: throw AppError.NotPaired
        val id = UUID.randomUUID()
        val file = original(id)
        try {
            withContext(Dispatchers.IO) { write(file) }
        } catch (e: IOException) {
            file.delete()
            throw AppError.Storage(e)
        }
        keep(id, activity, server, place)
    }

    /** Takes over the file of a video that waited with its recording (RideStore). False when it can't. */
    fun adopt(activity: String, file: File, id: UUID): Boolean {
        if (videos.none { it.id == id }) {
            val server = session.pairing?.server ?: throw AppError.NotPaired
            if (!file.renameTo(original(id))) return false
            keep(id, activity, server)
        }
        return true
    }

    private fun keep(id: UUID, activity: String, server: String, place: VideoPlace = VideoPlace()) {
        videos = videos + WaitingVideo(id, activity, server, place = place, added = now())
        save()
        AppLog.upload.info("Kept video {}, {} KB, to upload", id(id), count((original(id).length() / 1024).toInt()))
        onWaiting()
    }

    fun remove(video: WaitingVideo) {
        videos = videos.filter { it.id != video.id }
        progress.remove(video.id)
        original(video.id).delete()
        small(video.id).delete()
        save()
    }

    fun retry(video: WaitingVideo) {
        update(video.id) { it.copy(state = if (small(video.id).exists()) WaitingVideo.State.Waiting else WaitingVideo.State.Preparing, message = null) }
        onWaiting()
    }

    /** Sends all that can go, the oldest first. A second call waits for the first. */
    suspend fun send() = sending.withLock {
        while (true) {
            val next = videos.firstOrNull { here(it) && it.state != WaitingVideo.State.Failed } ?: return@withLock
            if (!(prepared(next) && upload(next.id))) return@withLock
        }
    }

    /** False when nothing more can go now. */
    private suspend fun prepared(video: WaitingVideo): Boolean {
        if (video.state != WaitingVideo.State.Preparing) return true
        val part = File(folder, "${video.id}.part.mp4")
        try {
            val place = prepare(original(video.id), part)
            if (!part.renameTo(small(video.id))) throw AppError.Storage(IOException("rename"))
            original(video.id).delete()
            update(video.id) { it.copy(state = WaitingVideo.State.Waiting, place = it.place.filled(place)) }
            AppLog.upload.info("Video {} is ready, {} KB", id(video.id), count((small(video.id).length() / 1024).toInt()))
            if (videos.none { it.id == video.id }) small(video.id).delete()          // removed meanwhile
        } catch (e: AppError) {
            AppLog.upload.error("Preparing video {}: {}", id(video.id), why(e))
            update(video.id) { it.copy(state = WaitingVideo.State.Failed, message = e.message) }
        } finally {
            part.delete()
        }
        return true
    }

    private suspend fun upload(id: UUID): Boolean {
        val video = videos.firstOrNull { it.id == id && it.state == WaitingVideo.State.Waiting } ?: return true        // failed, or removed
        if (!here(video)) return true                                               // paired with another one while it was made smaller: it waits
        update(id) { it.copy(state = WaitingVideo.State.Sending, message = null) }
        try {
            val reply = session.call(video.server) { client ->
                client.uploadFile<PhotosReply>("${video.activity}/photos?videos=1", small(id), "video.mp4", mapOf("client_id" to "$id") + video.place.fields, "video/mp4", REPLY_S) {
                    progress[id] = it
                }
            }
            AppLog.upload.info("Video {} uploaded", id(id))
            remove(video)
            arrived = video.activity to reply.photos
            return true
        } catch (e: AppError) {
            AppLog.upload.error("Uploading video {}: {}", id(id), why(e))
            when {
                e.isNotFound -> remove(video)                                       // the activity is gone
                e.isRejection -> update(id) { it.copy(state = WaitingVideo.State.Failed, message = e.message) }
                else -> { update(id) { it.copy(message = e.message) }; return false }
            }
            return true
        } finally {
            progress.remove(id)
            update(id) { if (it.state == WaitingVideo.State.Sending) it.copy(state = WaitingVideo.State.Waiting) else it }
        }
    }

    /** The same server at a new address: its videos go there. */
    fun serverMoved(from: String, to: String) {
        videos = videos.map { if (isSameServer(it.server, from)) it.copy(server = to) else it }
        save()
    }

    /** A frame for the tile comes from this. */
    fun file(video: WaitingVideo): File = small(video.id).takeIf { it.exists() } ?: original(video.id)

    private fun original(id: UUID) = File(folder, "$id.original")
    private fun small(id: UUID) = File(folder, "$id.mp4")

    private fun update(id: UUID, change: (WaitingVideo) -> WaitingVideo) {
        val after = videos.map { if (it.id == id) change(it) else it }
        if (after == videos) return
        videos = after
        save()
    }

    /** One that waits for a month, for a server that this phone left, goes. */
    private fun load() {
        val all = try {
            json.decodeFromString(ListSerializer(WaitingVideo.serializer()), index.readText())
        } catch (_: IOException) {
            emptyList()
        } catch (_: IllegalArgumentException) {
            AppLog.upload.error("The list of videos can't be read")
            emptyList()
        }
        videos = all.filter { now() - it.added < KEEP_MS }.map { if (it.state == WaitingVideo.State.Sending) it.copy(state = WaitingVideo.State.Waiting) else it }
        val known = videos.map { "${it.id}" }.toSet()
        folder.listFiles()?.filter { it != index && it.name.substringBefore('.') !in known }?.forEach { it.delete() }
        if (videos.size != all.size) save()
    }

    private fun save() {
        try {
            val part = File(index.path + ".part")
            part.writeText(json.encodeToString(ListSerializer(WaitingVideo.serializer()), videos))
            if (!part.renameTo(index)) throw IOException("rename")
        } catch (e: IOException) {
            AppLog.upload.error("Saving the list of videos: {}", why(e))
        }
    }

    private companion object {
        /** The server cleans the file before it replies. */
        const val REPLY_S = 120L
        const val KEEP_MS = 30L * 24 * 3600 * 1000
        val json = Json { ignoreUnknownKeys = true; explicitNulls = false }
    }
}
