package io.github.atombrake.headwind.core

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.atombrake.headwind.core.LogValue.Companion.count
import io.github.atombrake.headwind.core.LogValue.Companion.id
import io.github.atombrake.headwind.core.LogValue.Companion.line
import io.github.atombrake.headwind.core.LogValue.Companion.why
import io.github.atombrake.headwind.core.LogValue.Companion.word
import kotlinx.coroutines.CancellationException
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import kotlinx.serialization.KSerializer
import kotlinx.serialization.Serializable
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.descriptors.PrimitiveKind
import kotlinx.serialization.descriptors.PrimitiveSerialDescriptor
import kotlinx.serialization.encoding.Decoder
import kotlinx.serialization.encoding.Encoder
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.put
import java.io.File
import java.io.IOException
import java.net.URI
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.temporal.ChronoUnit
import java.util.UUID
import kotlin.math.roundToInt

/** A finished recording on this phone: its figures, the server that it is for, how its upload goes, and the photos that wait to go with it. */
@Serializable
data class SavedRide(
    @Serializable(StoredId::class) val id: UUID,
    val summary: RideSummary,
    val status: Status = Status.Pending,
    /** Why the last upload failed, or what the server said of it. */
    val message: String? = null,
    /** The activity on the server, once it is there. */
    val serverId: String? = null,
    /** File names in the photo folder of this recording, in the sequence in which they go up. A video's ends in .mp4. */
    val photos: List<String> = emptyList(),
    /** The address of the server that the phone was paired with. It goes there and nowhere else, unless the user sends it to another one. */
    val server: String? = null,
) {
    /** [Rejected]: the server refused the recording itself, thus the app doesn't try again on its own. */
    @Serializable enum class Status { Pending, Uploading, Uploaded, Failed, Rejected }

    val name: String get() = summary.name()
    val host: String? get() = server?.let { runCatching { URI(it).host }.getOrNull() ?: it }

    /** A timed session is its summary alone. */
    val hasTrack: Boolean get() = summary.sport.usesGps
    val waits: Boolean get() = status == Status.Pending || status == Status.Failed

    /** Never while the phone is unpaired; one with no server of its own goes to the next. */
    fun belongsTo(address: String?): Boolean = address != null && (server == null || isSameServer(server, address))
}

object StoredId : KSerializer<UUID> {
    override val descriptor = PrimitiveSerialDescriptor("UUID", PrimitiveKind.STRING)
    override fun serialize(encoder: Encoder, value: UUID) = encoder.encodeString(value.toString())
    override fun deserialize(decoder: Decoder): UUID = UUID.fromString(decoder.decodeString())
}

/** What POST /api/v1/activities gets for a recording (ios/Shared/Uploader.swift). The id is its client_id, so a second try after a lost reply makes no second copy. */
object Uploader {
    /** The fields beside the GPX file. */
    fun fields(ride: SavedRide): Map<String, String> = buildMap {
        put("sport", ride.summary.sport.serverSport)
        put("name", ride.name)
        put("client_id", ride.id.toString())
        put("source", "android")
        ride.summary.bikeId?.let { put("bike_id", "$it") }
        ride.summary.kitId?.let { put("kit_id", "$it") }
        ride.summary.workoutId?.let { put("workout_id", "$it") }
    }

    /** A timed session (services/manual_activity.create), with the start in the time of the phone, which the server keeps. */
    fun session(ride: SavedRide, zone: ZoneId = ZoneId.systemDefault()): JsonObject = buildJsonObject {
        val s = ride.summary
        put("sport", s.sport.serverSport)
        put("start", DateTimeFormatter.ISO_OFFSET_DATE_TIME.format(Instant.ofEpochMilli(s.start).truncatedTo(ChronoUnit.SECONDS).atZone(zone)))
        put("duration_s", s.movingS.roundToInt())
        if (s.sport.hasDistance) put("distance_m", s.distance)
        put("name", ride.name)
        put("client_id", ride.id.toString())
        put("source", "android")
        s.bikeId?.let { put("bike_id", it) }
        s.kitId?.let { put("kit_id", it) }
        s.workoutId?.let { put("workout_id", it) }
    }
}

@Serializable
private data class UploadReply(val status: String, val id: JsonPrimitive? = null)

/**
 * The recordings on this phone, and their upload (ios/Headwind/Record/RideStore.swift). Each is written here first. One that doesn't get to the
 * server stays and goes later: when the app opens, when there is a connection, or after the next recording. All of it is on the main thread.
 */
class RideStore(
    private val folder: File,
    private val session: Session,
    /** The server that a new recording is for. */
    private val serverForNew: () -> String? = { session.pairing?.server },
    /** Something waits to go up: the app asks Android to run it when there is a connection, also when the app is closed. */
    private val onWaiting: () -> Unit = {},
    private val onUploaded: () -> Unit = {},
    /** Takes a video that waited here, once its activity is on the server: the path of the activity, the file and its id. False when it can't. */
    private val takeVideo: (String, File, UUID) -> Boolean = { _, _, _ -> false },
) {
    var rides by mutableStateOf(emptyList<SavedRide>())
        private set

    /** Per recording, the photo that goes up now. It can't be removed, because the server possibly has it already. */
    val sendingPhoto = mutableStateMapOf<UUID, String>()
    private var uploading = false
    private var again = false
    private val index = File(folder, "index.json")

    init {
        folder.mkdirs()
        load()
    }

    /** For the count on the Recordings button. */
    val pendingCount: Int get() = rides.count { it.status != SavedRide.Status.Uploaded && it.status != SavedRide.Status.Rejected }

    fun waitingCount(server: String): Int = rides.count { it.waits && it.belongsTo(server) }

    fun find(id: UUID): SavedRide? = rides.firstOrNull { it.id == id }

    /** Keeps a finished recording, or throws and keeps nothing. The same id a second time is the same recording. */
    fun add(gpx: ByteArray?, summary: RideSummary, id: UUID): SavedRide {
        find(id)?.let { return it }
        val ride = SavedRide(id, summary, server = serverForNew())
        val before = rides
        try {
            if (gpx != null) write(gpxFile(ride), gpx)
            rides = (rides + ride).sortedByDescending { it.summary.start }
            save()
        } catch (e: IOException) {
            rides = before
            gpxFile(ride).delete()
            AppLog.upload.error("Keeping {}: {}", logged(ride), why(e))
            throw AppError.Storage(e)
        }
        AppLog.upload.info("Kept {} on the phone, to upload", logged(ride))
        return ride
    }

    fun delete(ride: SavedRide) {
        AppLog.upload.info("{} deleted from the phone", logged(ride))
        gpxFile(ride).delete()
        photoFolder(ride.id).deleteRecursively()
        rides = rides.filter { it.id != ride.id }
        saveQuietly()
    }

    fun gpxFile(ride: SavedRide) = File(folder, "${ride.id}.gpx")

    // Photos

    /** A photo (PhotoPrep made it small) goes up after its recording, and never holds the recording up. */
    suspend fun addPhoto(jpeg: ByteArray, ride: SavedRide) = add("${UUID.randomUUID()}.jpg", ride) { write(it, jpeg) }

    /** A video waits here as it was picked, and VideoUploads takes it once the recording is on the server. [copy] writes the file. */
    suspend fun addVideo(ride: SavedRide, copy: (File) -> Unit) = add("${UUID.randomUUID()}$VIDEO", ride) { file -> withContext(Dispatchers.IO) { copy(file) } }

    private suspend fun add(name: String, ride: SavedRide, save: suspend (File) -> Unit) {
        try {
            photoFolder(ride.id).mkdirs()
            save(photoFile(ride, name))
        } catch (e: IOException) {
            photoFile(ride, name).delete()
            throw AppError.Storage(e)
        }
        update(ride.id) { it.copy(photos = it.photos + name) }
        val now = find(ride.id) ?: return
        if (now.status == SavedRide.Status.Uploaded && now.belongsTo(session.pairing?.server)) uploadPhotos(now)
        if (find(ride.id)?.photos.orEmpty().isNotEmpty()) onWaiting()
    }

    fun photoFile(ride: SavedRide, name: String) = File(photoFolder(ride.id), name)

    fun removePhoto(ride: SavedRide, name: String) {
        if (sendingPhoto[ride.id] == name) return
        photoFile(ride, name).delete()
        update(ride.id) { it.copy(photos = it.photos - name) }
    }

    fun movePhoto(ride: SavedRide, from: Int, to: Int) = update(ride.id) {
        if (from !in it.photos.indices || to !in it.photos.indices) it
        else it.copy(photos = it.photos.toMutableList().apply { add(to, removeAt(from)) })
    }

    private fun photoFolder(id: UUID) = File(File(folder, "Photos"), "$id")

    /**
     * One request each, in sequence. The recording is read again for each, because the user can change its photos meanwhile, and can pair the phone
     * with a different server: an activity with the same id there is another one, so the rest waits.
     */
    private suspend fun uploadPhotos(ride: SavedRide) {
        val activity = ride.serverId ?: return
        if (ride.id in sendingPhoto) return
        try {
            while (true) {
                val latest = find(ride.id) ?: return
                val name = latest.photos.firstOrNull() ?: return
                if (!latest.belongsTo(session.pairing?.server)) return
                sendingPhoto[ride.id] = name
                val file = photoFile(ride, name)
                if (isVideo(name)) {
                    if (!takeVideo("activities/$activity", file, UUID.fromString(name.removeSuffix(VIDEO)))) {
                        AppLog.upload.error("A video of {}: its file is missing", id(ride.id))
                        file.delete()
                    }
                    update(ride.id) { it.copy(photos = it.photos - name) }
                    continue
                }
                val jpeg = try { file.readBytes() } catch (_: IOException) { null }
                if (jpeg == null) AppLog.upload.error("A photo of {}: its file is missing", id(ride.id))
                else try {
                    session.call(latest.server) { it.upload<JsonElement>("activities/$activity/photos", jpeg, name, mapOf("client_id" to name.removeSuffix(".jpg"))) }
                    AppLog.upload.info("A photo of {} uploaded", id(ride.id))
                } catch (e: AppError) {
                    // One that the server refuses, or whose activity is gone, is dropped. With no connection the others wait too.
                    val dropped = e.isRejection || e.isNotFound
                    AppLog.upload.error("A photo of {}, {}: {}", id(ride.id), if (dropped) line("dropped") else line("waiting"), why(e))
                    if (!dropped) return
                }
                file.delete()
                update(ride.id) { it.copy(photos = it.photos - name) }
            }
        } finally {
            sendingPhoto.remove(ride.id)
        }
    }

    // Upload

    /** Uploads all that waits for the paired server, the oldest first, and then the photos. A call during an upload makes it go round again. */
    suspend fun uploadPending() {
        val server = session.pairing?.server ?: return
        if (uploading) { again = true; return }
        rides.filter { it.server == null }.forEach { r -> update(r.id) { it.copy(server = server) } }
        uploading = true
        try {
            val tried = mutableSetOf<UUID>()
            do {
                again = false
                val now = session.pairing?.server
                for (ride in rides.reversed().filter { it.waits && it.belongsTo(now) && it.id !in tried }) {
                    tried += ride.id
                    if (!upload(ride.id)) return
                }
            } while (again)
            rides.filter { it.status == SavedRide.Status.Uploaded && it.photos.isNotEmpty() }.forEach { uploadPhotos(it) }
        } finally {
            uploading = false
        }
    }

    /** False when there seems to be no connection, so that the others aren't tried. */
    private suspend fun upload(id: UUID): Boolean {
        val ride = find(id) ?: return true
        if (!ride.belongsTo(session.pairing?.server)) return true               // paired with another one meanwhile
        fun failed(why: String?) = update(id) { it.copy(status = SavedRide.Status.Failed, message = why) }
        val gpx = if (!ride.hasTrack) null else try { gpxFile(ride).readBytes() } catch (_: IOException) {
            AppLog.upload.error("Uploading {}: its file is missing", logged(ride))
            failed("The recording file is missing.")
            return true
        }
        if (session.serverTooOld) {
            AppLog.upload.error("Uploading {}: {}", logged(ride), why(AppError.serverTooOld))
            failed(AppError.serverTooOld.message)
            return false
        }
        update(id) { it.copy(status = SavedRide.Status.Uploading, message = null) }
        AppLog.upload.info("Uploading {}, {} KB of GPX", logged(ride), count((gpx?.size ?: 0) / 1024))
        try {
            val reply = session.call(ride.server) { client ->
                if (gpx != null) client.upload<UploadReply>("activities", gpx, "${ride.name}.gpx", Uploader.fields(ride), "application/gpx+xml", UPLOAD_S)
                else client.post<UploadReply>("activities", Uploader.session(ride))
            }
            val isNew = reply.status == "created"
            update(id) { it.copy(status = SavedRide.Status.Uploaded, serverId = reply.id?.contentOrNull, message = if (isNew) null else "Already on the server") }
            AppLog.upload.info("{} {}", logged(ride), if (isNew) line("uploaded") else line("was already on the server"))
            onUploaded()
            return true
        } catch (e: AppError) {
            AppLog.upload.error("Uploading {}, {}: {}", logged(ride), if (e.isRejection) line("not tried again") else line("waiting"), why(e))
            update(id) { it.copy(status = if (e.isRejection) SavedRide.Status.Rejected else SavedRide.Status.Failed, message = e.message) }
            return !e.isNetwork && e !is AppError.Unauthorised && e !is AppError.NotPaired
        } catch (e: CancellationException) {
            update(id) { it.copy(status = SavedRide.Status.Pending, message = null) }
            throw e
        }
    }

    /** Tries one again that the server refused, for example after an update of the server. */
    suspend fun retry(ride: SavedRide) {
        if (!ride.belongsTo(session.pairing?.server)) return
        update(ride.id) { it.copy(status = SavedRide.Status.Pending, message = null) }
        uploadPending()
    }

    /** One that waits for a different server goes to the paired one, only when the user asks. */
    suspend fun sendToPaired(ride: SavedRide) {
        val server = session.pairing?.server ?: return
        if (ride.status == SavedRide.Status.Uploaded || ride.status == SavedRide.Status.Uploading) return
        update(ride.id) { it.copy(server = server, status = SavedRide.Status.Pending, message = null) }
        uploadPending()
    }

    /** The bike of a ride. Before the upload it goes with it; after, the server is told first, and the phone changes only when it agrees. */
    suspend fun setBike(bike: Int, ride: SavedRide) {
        if (!ride.summary.sport.isRide) return
        tellServer(ride, "bike", "bike_id", bike)
        update(ride.id) { it.copy(summary = it.summary.copy(bikeId = bike)) }
    }

    suspend fun setKit(kit: Int, ride: SavedRide) {
        if (ride.summary.sport.isRide) return
        tellServer(ride, "kit", "kit_id", kit)
        update(ride.id) { it.copy(summary = it.summary.copy(kitId = kit)) }
    }

    private suspend fun tellServer(old: SavedRide, what: String, key: String, gear: Int) {
        val ride = find(old.id) ?: return
        if (ride.status == SavedRide.Status.Uploading) throw AppError.Validation("The app is uploading this recording. Change its $what after it is on the server.")
        if (ride.status != SavedRide.Status.Uploaded) return
        if (!ride.belongsTo(session.pairing?.server)) {
            throw AppError.Validation("This recording is on ${ride.host ?: "a different server"}, and this phone is now paired with a different server.")
        }
        val activity = ride.serverId
            ?: throw AppError.Validation("Headwind did not tell the app which activity this recording is. Change its $what on the page of the activity.")
        session.call(ride.server) { it.post<JsonElement>("activities/$activity/$what", buildJsonObject { put(key, gear) }) }
    }

    /** The same server at a new address: its recordings go there. */
    fun serverMoved(from: String, to: String) {
        rides = rides.map { if (isSameServer(it.server, from)) it.copy(server = to) else it }
        saveQuietly()
    }

    private fun update(id: UUID, change: (SavedRide) -> SavedRide) {
        rides = rides.map { if (it.id == id) change(it) else it }
        saveQuietly()
    }

    private fun load() {
        val text = try { index.readText() } catch (_: IOException) { return }        // none yet
        rides = try {
            // An upload that stopped with the app waits again
            json.decodeFromString(ListSerializer(SavedRide.serializer()), text).map { if (it.status == SavedRide.Status.Uploading) it.copy(status = SavedRide.Status.Pending) else it }
        } catch (_: IllegalArgumentException) {
            AppLog.upload.error("The list of recordings can't be read")
            index.renameTo(File(folder, "index.unreadable.json"))                   // not written over: the recordings beside it are still there
            emptyList()
        }
    }

    private fun save() = write(index, json.encodeToString(ListSerializer(SavedRide.serializer()), rides).encodeToByteArray())

    private fun saveQuietly() {
        try { save() } catch (e: IOException) { AppLog.upload.error("Saving the list of recordings: {}", why(e)) }
    }

    /** All of it or none: a phone that stops halfway keeps the file as it was. */
    private fun write(file: File, bytes: ByteArray) {
        val part = File(file.path + ".part")
        part.writeBytes(bytes)
        if (!part.renameTo(file)) throw IOException("rename")
    }

    private fun logged(ride: SavedRide) = line("{} {}", word(ride.summary.sport), id(ride.id))

    companion object {
        private const val VIDEO = ".mp4"
        fun isVideo(name: String) = name.endsWith(VIDEO)

        private const val UPLOAD_S = 120L
        private val json = Json { ignoreUnknownKeys = true; explicitNulls = false }
    }
}
