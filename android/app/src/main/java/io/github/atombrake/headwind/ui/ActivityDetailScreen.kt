package io.github.atombrake.headwind.ui

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import android.util.LruCache
import android.widget.VideoView
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Add
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Share
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.MutableState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.layout.onPlaced
import androidx.compose.ui.layout.positionInParent
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.net.toUri
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.atombrake.headwind.core.ActivityChange
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.ActivityPath
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.ChartPlace
import io.github.atombrake.headwind.core.ChartSpan
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.Finding
import io.github.atombrake.headwind.core.FindingReply
import io.github.atombrake.headwind.core.FindingWords
import io.github.atombrake.headwind.core.PhotoSuggestions
import io.github.atombrake.headwind.core.PhotosReply
import io.github.atombrake.headwind.core.SameRoute
import io.github.atombrake.headwind.core.SameRouteReply
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.SuggestedPhoto
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.VideoPlace
import io.github.atombrake.headwind.core.VideoUploads
import io.github.atombrake.headwind.core.WaitingVideo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Polyline
import java.util.UUID

/** An answer pressed on a finding's card, with its input when it takes one. */
private data class GivenAnswer(val finding: Finding, val answer: Finding.Answer, val input: JsonElement? = null)

/** What's picked out on the map and the charts, as the web's purple. */
private val PICKED = Color(0xFF9C27B0)

@Serializable private data class CommuteReply(val commute: Boolean? = null)
@Serializable private data class DeletedReply(val deleted: Boolean? = null)

@Composable
fun ActivityDetailScreen(item: ActivityItem, onBack: () -> Unit, onDeleted: (String) -> Unit) {
    // The screens that open in place of this one until Back. They are after all state of this page, thus Back finds it as it was.
    var opened by androidx.compose.runtime.saveable.rememberSaveable(item.id, stateSaver = jsonSaver(ActivityItem.serializer())) { mutableStateOf<ActivityItem?>(null) }   // done together, or another time on the same route
    var comparing by remember(item.id) { mutableStateOf<ActivityDetail.DoneWith?>(null) }  // side by side with theirs (api 11)
    var sharing by remember(item.id) { mutableStateOf<String?>(null) }
    var cropping by remember(item.id) { mutableStateOf<String?>(null) }                  // the Crop screen (api 25)
    var segment by remember(item.id) { mutableStateOf<ActivityDetail.SegmentEffort?>(null) }
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var detail by remember(item.id) { mutableStateOf<ActivityDetail?>(null) }
    var loads by remember(item.id) { mutableStateOf(0) }           // each refresh asks for a friend's photos again
    var sameRoute by remember(item.id) { mutableStateOf<SameRoute?>(null) }
    val scroll = androidx.compose.runtime.saveable.rememberSaveable(item.id, saver = androidx.compose.foundation.ScrollState.Saver) { androidx.compose.foundation.ScrollState(0) }
    var error by remember(item.id) { mutableStateOf<AppError?>(null) }
    var actionError by remember { mutableStateOf<AppError?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    var captionPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var selectedPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var placingPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var deletingPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var busy by remember { mutableStateOf(false) }
    var asking by remember { mutableStateOf<GivenAnswer?>(null) }
    var dating by remember { mutableStateOf<GivenAnswer?>(null) }
    // The recording kept in place of this one, when a date set in To check showed it to be a copy of another
    var id by remember(item.id) { mutableStateOf(item.id) }
    // Where a finding is, picked out on the map and the charts
    var picked by remember(item.id) { mutableStateOf<Finding.Place?>(null) }
    val context = LocalContext.current
    val path = ActivityPath.of(id)

    opened?.let { other ->
        ActivityDetailScreen(other, onBack = { opened = null }, onDeleted = { opened = null })
        return
    }
    comparing?.let { other ->
        TogetherScreen(id, other, onBack = { comparing = null })
        return
    }
    sharing?.let { shared ->
        ShareTrackScreen("activity", shared, onBack = { sharing = null })
        return
    }
    cropping?.let { cropped ->
        CropScreen(cropped, item.sport, onDone = { cropping = null })
        return
    }
    segment?.let { s ->
        SegmentScreen(s.segmentId, s.name, onBack = { segment = null })
        return
    }

    suspend fun load() {
        try {
            detail = session.load(ActivityPath.of(id), mapOf("inputs" to "1", "videos" to "1"))     // this app can give a date to set (api 13) and play a video (api 21)
            loads++
            error = null
        } catch (e: AppError) {
            error = e
            return
        }
        // After the activity, as on the web: it can take a moment. No card when it fails.
        if (session.info?.hasSameRoute == true) scope.launch {
            sameRoute = try { session.load<SameRouteReply>("${ActivityPath.of(id)}/matched").matched } catch (_: AppError) { null }
        }
    }

    /** Shown at once, and put back if the server refuses (POST .../commute). */
    fun setCommute(on: Boolean) {
        val before = detail?.commute
        detail = detail?.copy(commute = on)
        scope.launch {
            try {
                session.call { it.post<CommuteReply>("$path/commute", buildJsonObject { put("commute", on) }) }
            } catch (e: AppError) {
                detail = detail?.copy(commute = before)
                actionError = e
            }
        }
    }

    fun performAction(action: suspend () -> Unit) {
        scope.launch {
            busy = true
            try { action(); actionError = null } catch (e: AppError) { actionError = e } finally { busy = false }
        }
    }

    val videos = headwindApp().videos
    var onPhone by remember(item.id) { mutableStateOf(emptyList<SuggestedPhoto>()) }
    val photoPicker = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(10)) { picked ->
        if (picked.isNotEmpty()) performAction {
            val server = session.pairing?.server                 // it has this activity: what is left goes to no other
            for (uri in picked) {
                if (VideoPrep.isVideo(context, uri)) {
                    // Goes up in the background (VideoWork). With its time from the library, it isn't offered while it is made smaller
                    videos.add(path, VideoPlace(taken = PhotoSuggestions.picked("$uri", onPhone)?.taken), server, VideoPrep.copy(context, uri))
                    continue
                }
                val jpeg = PhotoPrep.jpeg(context, uri, keepPlace = true)
                val reply = session.call(server) { client ->
                    client.upload<PhotosReply>("$path/photos?videos=1", jpeg, "photo.jpg", mapOf("client_id" to UUID.randomUUID().toString()))
                }
                detail = detail?.copy(photos = reply.photos)
            }
        }
    }
    // The photos on the phone from the time of the activity, looked for again when the app is back in front
    val suggestions = headwindApp().suggestions
    var resumed by remember { mutableStateOf(0) }
    LifecycleResumeEffect(Unit) {
        suggestions.refreshAccess()
        resumed++
        onPauseOrDispose {}
    }
    LaunchedEffect(detail?.photoSpan, suggestions.active, resumed) {
        onPhone = detail?.photoSpan?.takeIf { suggestions.active && detail?.own != false }?.let { PhotoLibrary.taken(context, it) }.orEmpty()
    }
    val suggested = if (!suggestions.offers(path)) emptyList() else {
        PhotoSuggestions.missing(onPhone, detail?.photos.orEmpty().mapNotNull { it.takenMs } + videos.of(path).mapNotNull { it.place.takenMs })
    }

    fun addSuggested(these: List<SuggestedPhoto>) = performAction {
        val server = session.pairing?.server
        for (photo in these) {
            if (photo.isVideo) {
                videos.add(path, VideoPlace(taken = photo.taken), server, VideoPrep.copy(context, photo.uri.toUri()))
                continue
            }
            val jpeg = PhotoPrep.jpeg(context, photo.uri.toUri(), keepPlace = false)          // its time goes beside it, and gives its place
            val reply = session.call(server) { client ->
                client.upload<PhotosReply>("$path/photos?videos=1", jpeg, "photo.jpg", mapOf("client_id" to UUID.randomUUID().toString(), "taken" to photo.taken))
            }
            detail = detail?.copy(photos = reply.photos)
        }
    }
    LaunchedEffect(videos.arrived) { videos.arrived?.let { (activity, photos) -> if (activity == path) detail = detail?.copy(photos = photos) } }

    /** Answer a finding (POST .../findings/<kind>/<answer>), then load the activity again so the stats and charts show the heights now in use. */
    fun sendAnswer(given: GivenAnswer) = performAction {
        val body = buildJsonObject { given.input?.let { put("input", it) } }
        id = session.call { it.post<FindingReply>("$path/findings/${given.finding.kind}/${given.answer.id}", body) }.id
        picked = null
        load()
    }

    fun undo(change: ActivityChange) = performAction {
        session.call { it.post<FindingReply>("$path/changes/${change.id}/undo", buildJsonObject {}) }
        picked = null
        load()
    }

    LaunchedEffect(item.id) { load() }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text(detail?.name?.takeIf { it.isNotBlank() } ?: item.title, maxLines = 1, overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis) },
            navigationIcon = { TextButton(onClick = onBack) { Text("Back") } },
            actions = {
                if (detail?.own == true && detail?.canShare == true) IconButton(onClick = { sharing = id }, Modifier.testTag("share-track")) {
                    Icon(Icons.Filled.Share, contentDescription = "Share")
                }
                if (detail?.own == true && detail?.canCrop == true) Box {
                    var more by remember { mutableStateOf(false) }
                    IconButton(onClick = { more = true }, Modifier.testTag("activity-more")) { Icon(Icons.Filled.MoreVert, contentDescription = "More") }
                    DropdownMenu(expanded = more, onDismissRequest = { more = false }) {
                        DropdownMenuItem(text = { Text("Crop the start or end") }, onClick = { more = false; cropping = id })
                    }
                }
                if (detail?.own ?: item.isOwn) IconButton(onClick = { confirmDelete = true }) {
                    Icon(Icons.Filled.Delete, contentDescription = "Delete activity", tint = MaterialTheme.colorScheme.error)
                }
            },
        )
        Text(listOfNotNull(ActivityDates.long(detail?.date ?: item.date).takeIf { it.isNotEmpty() }, detail?.city).joinToString(" · "),
            Modifier.fillMaxWidth().padding(horizontal = 16.dp).padding(bottom = 6.dp).testTag("activity-when"),
            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
        when {
            detail == null -> NotLoaded(error, ::load)
            else -> ActivityBody(
                item, detail!!, session.units, session, path, busy, loads, scroll, sameRoute, error,
                onAddPhoto = {
                    photoPicker.launch(PickVisualMediaRequest(
                        if (session.info?.canAddVideos == true) ActivityResultContracts.PickVisualMedia.ImageAndVideo else ActivityResultContracts.PickVisualMedia.ImageOnly,
                    ))
                },
                suggested = suggested,
                onAddSuggested = ::addSuggested,
                onDismissSuggested = { suggestions.dismiss(path) },
                onEditCaption = { captionPhoto = it },
                onOpenPhoto = { selectedPhoto = it },
                onDeletePhoto = { deletingPhoto = it },
                onMovePhoto = { from, to ->
                    val photos = detail?.photos.orEmpty().toMutableList()
                    if (to in photos.indices && from in photos.indices) {
                        val moved = photos.removeAt(from)
                        photos.add(to, moved)
                        performAction {
                            val ids = buildJsonArray { photos.forEach { add(kotlinx.serialization.json.JsonPrimitive(it.id)) } }
                            val reply = session.call { it.post<PhotosReply>("$path/photos/order?videos=1", buildJsonObject { put("ids", ids) }) }
                            detail = detail?.copy(photos = reply.photos)
                        }
                    }
                },
                onRefresh = ::load,
                onCommute = ::setCommute,
                onOpen = { opened = it },
                onSegment = { segment = it },
                onAnalysis = { detail = detail?.copy(kudos = it) },
                onOpenWith = { w ->
                    opened = ActivityItem(id = w.activityId, sport = detail?.sport, date = detail?.date ?: item.date, rider = w.rider, own = w.own)
                },
                onCompare = { comparing = it },
                picked = picked,
                onPick = { picked = it },
                onUndo = ::undo,
                onAnswer = { given ->
                    when {
                        given.answer.input?.type == "datetime" -> dating = given
                        given.answer.confirm == null -> sendAnswer(given)
                        else -> asking = given
                    }
                },
            )
        }
    }

    actionError?.let { failure ->
        AlertDialog(
            onDismissRequest = { actionError = null },
            title = { Text("There was an error") },
            text = { Text(failure.message) },
            confirmButton = { TextButton(onClick = { actionError = null }) { Text("OK") } },
        )
    }
    asking?.let { given ->
        AlertDialog(
            onDismissRequest = { asking = null },
            title = { Text(given.answer.confirm.orEmpty()) },
            confirmButton = { TextButton(onClick = { asking = null; sendAnswer(given) }) { Text(given.answer.label) } },
            dismissButton = { TextButton(onClick = { asking = null }) { Text("Cancel") } },
        )
    }
    dating?.let { given ->
        StartDialog(given.answer, onDismiss = { dating = null }) { whenText ->
            dating = null
            sendAnswer(given.copy(input = JsonPrimitive(whenText)))
        }
    }
    if (confirmDelete) AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Delete this activity?") },
        text = { Text("It goes to Recently deleted on the server for 30 days, and you can restore it from there. A Garmin sync does not bring it back.") },
        confirmButton = {
            TextButton(onClick = {
                confirmDelete = false
                performAction {
                    session.call { it.delete<DeletedReply>(path) }
                    onDeleted(item.id)
                }
            }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
        },
        dismissButton = { TextButton(onClick = { confirmDelete = false }) { Text("Cancel") } },
    )
    deletingPhoto?.let { photo ->
        AlertDialog(
            onDismissRequest = { deletingPhoto = null },
            title = { Text("Delete ${photo.noun}?") },
            confirmButton = {
                TextButton(onClick = {
                    deletingPhoto = null
                    performAction {
                        val reply = session.call { it.delete<PhotosReply>("$path/photos/${photo.id}?videos=1") }
                        detail = detail?.copy(photos = reply.photos)
                    }
                }) { Text("Delete", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { deletingPhoto = null }) { Text("Cancel") } },
        )
    }
    captionPhoto?.let { photo ->
        CaptionDialog(photo.caption.orEmpty(), onDismiss = { captionPhoto = null }) { text ->
            captionPhoto = null
            performAction {
                val reply = session.call {
                    it.patch<PhotosReply>("$path/photos/${photo.id}?videos=1", buildJsonObject { put("caption", text) })
                }
                detail = detail?.copy(photos = reply.photos)
            }
        }
    }
    placingPhoto?.let { photo ->
        PlacePhotoDialog(detail?.track.orEmpty(), photo, detail?.photos.orEmpty().filter { it.id != photo.id }, session, onClose = { placingPhoto = null }) { at ->
            performAction {
                val reply = session.call {
                    it.patch<PhotosReply>("$path/photos/${photo.id}?videos=1", buildJsonObject { put("lat", at?.first); put("lng", at?.second) })
                }
                detail = detail?.copy(photos = reply.photos)
            }
        }
    }
    selectedPhoto?.let { photo ->
        AlertDialog(
            onDismissRequest = { selectedPhoto = null },
            title = { Text(photo.caption?.takeIf { it.isNotBlank() } ?: "Activity ${photo.noun}") },
            text = {
                if (photo.isVideo) AuthenticatedVideo(photo.url, session)
                else AuthenticatedPhoto(photo.url, session, Modifier.fillMaxWidth().height(360.dp), ContentScale.Fit, photo.friend == true)
            },
            confirmButton = { TextButton(onClick = { selectedPhoto = null }) { Text("Close") } },
            // Only your own, on a track with real places
            dismissButton = if (detail?.own == true && detail?.zwiftWorld == null && detail?.track.orEmpty().size > 1) ({
                TextButton(onClick = { selectedPhoto = null; placingPhoto = photo }) { Text(if (photo.lat != null) "Move on the map" else "Place on the map") }
            }) else null,
        )
    }
}

@Composable
private fun ActivityBody(
    item: ActivityItem,
    detail: ActivityDetail,
    units: Units,
    session: io.github.atombrake.headwind.core.Session,
    path: String,
    busy: Boolean,
    loads: Int,
    scroll: androidx.compose.foundation.ScrollState,
    sameRoute: SameRoute?,
    error: AppError?,
    onAddPhoto: () -> Unit,
    suggested: List<SuggestedPhoto>,
    onAddSuggested: (List<SuggestedPhoto>) -> Unit,
    onDismissSuggested: () -> Unit,
    onEditCaption: (ActivityDetail.Photo) -> Unit,
    onOpenPhoto: (ActivityDetail.Photo) -> Unit,
    onDeletePhoto: (ActivityDetail.Photo) -> Unit,
    onMovePhoto: (Int, Int) -> Unit,
    onRefresh: suspend () -> Unit,
    onCommute: (Boolean) -> Unit,
    onOpen: (ActivityItem) -> Unit,
    onSegment: (ActivityDetail.SegmentEffort) -> Unit,
    onAnalysis: (String) -> Unit,
    onOpenWith: (ActivityDetail.DoneWith) -> Unit,
    onCompare: (ActivityDetail.DoneWith) -> Unit,
    picked: Finding.Place?,
    onPick: (Finding.Place?) -> Unit,
    onUndo: (ActivityChange) -> Unit,
    onAnswer: (GivenAnswer) -> Unit,
) {
    val own = detail.own ?: item.isOwn
    val photos = detail.photos.orEmpty()
    val pins = rememberPins(photos, session, loads)
    val group = io.github.atombrake.headwind.core.ActivitySport.group(detail.sport)
    CardPage(onRefresh, Modifier.testTag("activity-page"), scroll) {
        error?.let { Text("Could not refresh: ${it.message}", color = MaterialTheme.colorScheme.error) }
        if (!own) CardContent("") {
            val synced = ActivityDates.synced(detail.synced)
            Text("${detail.rider ?: item.rider ?: "A friend"}'s ${if (group == "ride") "ride" else "activity"}, synced from their instance${if (synced.isEmpty()) "" else " on $synced"}.")
            Text("You see the activity as they recorded it. They make changes there, and the next sync brings them here.",
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        detail.with?.takeIf { it.isNotEmpty() }?.let { people ->      // who it was done with, under the title on the web; a row opens theirs
            CardContent("Done together") {
                people.forEach { w ->
                    Column(Modifier.fillMaxWidth().clickable { onOpenWith(w) }.padding(vertical = 4.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(10.dp).clip(androidx.compose.foundation.shape.CircleShape)
                                .background(PersonColour.of(w.colour, Accent)))
                            Text("  With ${w.rider ?: "a friend"}", style = MaterialTheme.typography.titleSmall)
                        }
                        w.text?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                    }
                    TextButton(onClick = { onCompare(w) }, Modifier.testTag("with-compare")) {
                        Text(if (people.size == 1) "Compare speed and heart rate" else "Compare with ${w.rider ?: "them"}")
                    }
                }
            }
        }
        detail.findings.orEmpty().filter { it.waiting }.forEach { FindingCard(it, units, busy, picked, onPick, onAnswer) }   // at the top, as on the web
        // The place in the recording that a finger on a chart showed last: on each chart and on the map. None after the recording changes.
        val point = remember(detail.series, detail.trackI) { mutableStateOf<Double?>(null) }
        fun spot() = point.value?.let(detail::spot)
        // The map (or, with none, the charts) goes to the top of the screen when a finding's place is picked out
        var here by remember { mutableStateOf(0) }
        LaunchedEffect(picked) { if (picked != null) scroll.animateScrollTo(here) }
        Box(Modifier.fillMaxWidth().onPlaced { here = it.positionInParent().y.toInt() })
        picked?.let { place ->
            TextButton(onClick = { onPick(null) }, Modifier.testTag("picked-clear")) { Text("Showing ${place.label} · Clear") }
        }
        if (detail.zwiftWorld != null && detail.track.orEmpty().size > 1) {
            ZwiftActivityMap(detail, session, picked?.line.orEmpty(), ::spot) { ZwiftPins(it, pins, onOpenPhoto) }
        } else if (detail.track.orEmpty().size > 1) {
            // A new map for a new track (a crop, or its undo): it's drawn once, when it's made
            androidx.compose.runtime.key(detail.track) {
                ActivityMap(detail.track.orEmpty(), PersonColour.of(detail.trackColour, Accent),
                    detail.with.orEmpty().map { it.track.orEmpty() to PersonColour.of(it.colour, Accent) }, picked?.line.orEmpty(), pins, ::spot, onOpenPhoto)
            }
        }
        CardContent(detail.label ?: detail.sport ?: "Activity") {
            val sport = Sport.of(detail.sport)
            val stats = buildList {
                detail.distanceM?.takeIf { it > 0 }?.let { add("Distance" to (sport?.let { s -> units.distance(it, s) } ?: units.distance(it))) }
                detail.movingS?.takeIf { it > 0 }?.let { add("Moving time" to Units.duration(it)) }
                detail.avgSpeedMps?.takeIf { it > 0 }?.let {
                    val labelAndValue = when (group) {
                        "foot" -> "Avg pace" to units.pace(it)
                        "swim" -> "Avg pace" to units.swimPace(it)
                        else -> "Avg speed" to units.speed(it)
                    }
                    add(labelAndValue)
                }
                if (group == "ride" || group == "foot") detail.elevM?.takeIf { it > 0 }?.let { add("Climbing" to units.elevation(it)) }
                detail.avgHr?.takeIf { it > 0 }?.let { add("Avg heart rate" to "${Units.whole(it)} bpm") }
                detail.maxHr?.takeIf { it > 0 }?.let { add("Max heart rate" to "${Units.whole(it)} bpm") }
                detail.avgWatts?.takeIf { it > 0 }?.let { add("Avg power" to "${Units.whole(it)} W") }
                detail.maxWatts?.takeIf { it > 0 }?.let { add("Max power" to "${Units.whole(it)} W") }
                detail.cadence?.takeIf { it > 0 }?.let { add("Cadence" to "${Units.whole(it)} rpm") }
                detail.calories?.takeIf { it > 0 }?.let { add("Calories" to Units.whole(it)) }
                detail.steps?.takeIf { it > 0 }?.let { add("Steps" to Units.whole(it)) }
                detail.runningForm?.strideM?.let { add("Stride length" to "%.2f m".format(it)) }
                detail.runningForm?.contactMs?.let { add("Ground contact time" to "${Units.whole(it)} ms") }
                detail.runningForm?.oscillationCm?.let { add("Vertical oscillation" to "%.1f cm".format(it)) }
            }
            StatGrid(stats.map { (caption, value) -> Figure(value, caption) })
            detail.zwiftRoute?.let {
                androidx.compose.material3.HorizontalDivider(Modifier.padding(vertical = 8.dp))
                Row(Modifier.fillMaxWidth().testTag("zwift-route"), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Zwift route")
                    Text(it.text, Modifier.weight(1f), textAlign = androidx.compose.ui.text.style.TextAlign.End, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            if (own) {
                androidx.compose.material3.HorizontalDivider()
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Text("Commute", Modifier.weight(1f))
                    androidx.compose.material3.Switch(detail.commute == true, onCommute, Modifier.testTag("commute"))
                }
            }
        }
        detail.weather?.let { weather ->
            val text = listOfNotNull(
                weather.summary,
                weather.tempC?.let { "${Units.whole(if (units.metric) it else it * 9 / 5 + 32)} °${if (units.metric) "C" else "F"}" },
                weather.windKph?.let { "wind ${Units.whole(if (units.metric) it else it / 1.609)} ${if (units.metric) "km/h" else "mph"}" },
            )
                .joinToString(" · ")
            if (text.isNotBlank()) CardContent("Weather") { Text(text) }
        }
        // Speed for anything but a ride too while it's asked about a speed that can't be right, so there's a chart to see it on
        val doubted = detail.findings.orEmpty().any { it.kind == "looks_wrong" && it.waiting && !it.show.isNullOrEmpty() }
        detail.series?.let { series ->
            listOfNotNull(
                series.elevation?.takeIf { it.isNotEmpty() }?.let { "Elevation" to it },
                series.speed?.takeIf { it.isNotEmpty() }?.takeIf { group == "ride" || doubted }?.let { "Speed" to it },
                series.heartrate?.takeIf { it.isNotEmpty() }?.let { "Heart rate" to it },
                series.watts?.takeIf { it.isNotEmpty() }?.let { "Power" to it },
            ).forEachIndexed { n, (title, points) ->
                val factor = when (title) {
                    "Elevation" -> if (units.metric) 1.0 else 3.28084
                    "Speed" -> if (units.metric) 3.6 else 2.236936
                    else -> 1.0
                }
                val suffix = when (title) {
                    "Elevation" -> if (units.metric) " · m" else " · ft"
                    "Speed" -> if (units.metric) " · km/h" else " · mph"
                    "Heart rate" -> " · bpm"
                    "Power" -> " · W"
                    else -> ""
                }
                val tint = when (title) { "Elevation" -> GOOD; "Speed" -> WATER; "Heart rate" -> BAD; else -> BEHIND }
                CardContent(title + suffix) { 
                    ActivitySeriesChart(points.map { it.copy(v = it.v * factor) }, tint, units, point, if (title == "Speed") 1 else 0, hint = n == 0, picked)
                }
            }
        }
        val changes = detail.changes
        if (changes == null) {          // a server before api 17: the answered findings, to undo
            detail.findings.orEmpty().filter { !it.waiting }.forEach { FindingCard(it, units, busy, picked, onPick, onAnswer) }
        } else if (changes.isNotEmpty()) ChangesCard(changes, busy, onUndo)
        detail.segments?.takeIf { it.isNotEmpty() }?.let { segments ->
            CardContent("Segments") { SegmentRows(segments, detail.segmentRate, units, if (session.info?.hasSegmentScreen == true) onSegment else null) }
        }
        sameRoute?.let { SameRouteCard(it, if (own) null else detail.rider ?: item.rider ?: "A friend", onOpen) }
        if (own || photos.isNotEmpty()) {
            CardContent(if (photos.any { it.isVideo }) "Photos and videos" else "Photos") {
                if (busy) Text("Saving…", color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (own && suggested.isNotEmpty()) SuggestedPhotosCard(suggested, enabled = !busy, onDismissSuggested, onAddSuggested)
                if (own) OutlinedButton(onClick = onAddPhoto, enabled = !busy) {
                    Icon(Icons.Filled.Add, contentDescription = null); Text(if (session.info?.canAddVideos == true) "Add photos or videos" else "Add photos")
                }
                val uploads = headwindApp().videos
                val going = if (own) uploads.of(path) else emptyList()
                if (photos.isEmpty() && going.isEmpty()) Text("No photos yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                photos.forEachIndexed { index, photo ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        val tile = Modifier.size(72.dp).clip(RoundedCornerShape(8.dp)).clickable { onOpenPhoto(photo) }.testTag("${photo.noun}-tile")
                        MediaTile(photo, session, tile, loads)
                        Column(Modifier.weight(1f)) {
                            Text(photo.caption?.takeIf { it.isNotBlank() } ?: if (photo.isVideo) "Video" else "Photo", maxLines = 2)
                            if (own) TextButton(onClick = { onEditCaption(photo) }, enabled = !busy) { Text("Caption") }
                        }
                        if (own) {
                            IconButton(onClick = { onMovePhoto(index, index - 1) }, enabled = index > 0 && !busy) {
                                Icon(Icons.Filled.KeyboardArrowUp, contentDescription = "Move ${photo.noun} up")
                            }
                            IconButton(onClick = { onMovePhoto(index, index + 1) }, enabled = index < photos.lastIndex && !busy) {
                                Icon(Icons.Filled.KeyboardArrowDown, contentDescription = "Move ${photo.noun} down")
                            }
                            IconButton(onClick = { onDeletePhoto(photo) }, enabled = !busy) {
                                Icon(Icons.Filled.Delete, contentDescription = "Delete ${photo.noun}")
                            }
                        }
                    }
                }
                going.forEach { WaitingVideoRow(it, uploads) }
            }
        }
        listOfNotNull(detail.description, detail.notes).firstOrNull { it.isNotBlank() }?.let { CardContent("Notes") { Text(it) } }
        if (own && session.isOn(Feature.Coach)) AnalysisCard(path, detail, session, onAnalysis)
    }
}

/** An activity's track in its athlete's colour, with those it was done with as beads in theirs over it (api 11). [spot]: the point that the
 * charts show. */
@Composable
internal fun ActivityMap(
    track: List<List<Double>>, colour: Color = Color(0xFF2373D2), others: List<Pair<List<List<Double>>, Color>> = emptyList(),
    picked: List<List<Double>> = emptyList(), pins: List<Pair<ActivityDetail.Photo, android.graphics.Bitmap?>> = emptyList(),
    spot: () -> List<Double>? = { null }, onOpenPhoto: (ActivityDetail.Photo) -> Unit = {},
) {
    val shown = remember { ShownPart() }
    val dots = remember { PointDots() }
    val onMap = remember { PhotoPins() }
    val accent = Accent
    AndroidView(
        modifier = Modifier.fillMaxWidth().height(260.dp).clip(RoundedCornerShape(16.dp)).testTag("activity-map"),
        factory = { ctx ->
            val points = track.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null }
            MapView(ctx).apply {
                useHeadwindTiles()
                overlays.add(Polyline().apply {
                    setPoints(points)
                    outlinePaint.color = colour.toArgb()
                    outlinePaint.strokeWidth = 4 * ctx.resources.displayMetrics.density
                })
                others.forEach { (line, c) ->
                    overlays.add(Polyline().apply {
                        setPoints(line.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null })
                        outlinePaint.color = c.toArgb()
                        outlinePaint.strokeWidth = 5 * ctx.resources.displayMetrics.density
                        outlinePaint.strokeCap = android.graphics.Paint.Cap.ROUND
                        outlinePaint.strokeJoin = android.graphics.Paint.Join.ROUND
                        outlinePaint.pathEffect = android.graphics.DashPathEffect(floatArrayOf(1f, 9 * ctx.resources.displayMetrics.density), 0f)
                    })
                }
                if (points.isNotEmpty()) fitTo(points)
            }
        },
        update = { map ->
            shown.show(map, picked, track)
            onMap.show(map, pins, accent, onOpen = onOpenPhoto)
            dots.show(map, listOf(spot() to POINT))
        },
        onRelease = { it.onDetach() },
    )
    MapCredit()
}

/**
 * One figure along the activity, with its scale and the distance below. The points are at even spaces, as the server sends them. A finger on it
 * sets [point], and each chart of the activity shows its own value there. [decimals]: of that value. [hint]: say so before the first touch.
 */
@Composable
private fun ActivitySeriesChart(
    points: List<ActivityDetail.Point>, tint: Color, units: Units, point: MutableState<Double?>, decimals: Int, hint: Boolean, picked: Finding.Place? = null,
) {
    val lo = points.minOf { it.v }
    val hi = points.maxOf { it.v }.coerceAtLeast(lo + 1)
    val pad = (hi - lo) * 0.05
    val last = points.lastIndex.coerceAtLeast(1)
    val far = ChartPlace.hasDistance(points)
    fun distance(i: Int) = if (!far || (points[i].d <= 0 && i > 0)) "" else if (i == 0) "0" else units.distance(points[i].d)
    val labels = listOf(0, points.lastIndex / 2, points.lastIndex).distinct().map { it.toDouble() / last to distance(it) }
    val now = point.value?.let { ChartPlace.on(points, it) }
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    // Above the chart, thus the finger does not cover it; the line is always there, so that the page does not move
    Row(Modifier.testTag("chart-reading"), horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        if (point.value != null) Text(now?.let { Units.upTo(it.v, decimals) } ?: "–", style = MaterialTheme.typography.labelMedium)
        Text(if (now != null && far) "at ${units.segmentDistance(now.d)}" else if (hint && point.value == null) "Drag along a chart to read a point." else "",
            style = MaterialTheme.typography.labelSmall, color = faint)
    }
    val edges = remember { ChartEdges() }
    Chart(lo - pad, hi + pad, ticks(lo - pad, hi + pad, 3), { Units.upTo(it, 1) }, labels,
        Modifier.testTag("activity-chart").readsAlong(points, edges) { point.value = points[Math.round(it * points.lastIndex).toInt()].place }, height = 150.dp) { plot ->
        edges.left = plot.x(0.0)
        edges.width = plot.width
        picked?.let { ChartSpan.of(it, points) }?.let { (from, to) ->
            drawRect(PICKED.copy(alpha = 0.22f), Offset(plot.x(from.toDouble()), plot.ceiling),
                androidx.compose.ui.geometry.Size((to - from) * plot.width, plot.floor - plot.ceiling))
        }
        val line = Path()
        points.forEachIndexed { i, p -> plot.at(i.toDouble() / last, p.v).let { if (i == 0) line.moveTo(it.x, it.y) else line.lineTo(it.x, it.y) } }
        val area = Path().apply { addPath(line); lineTo(plot.x(points.lastIndex.toDouble() / last), plot.floor); lineTo(plot.x(0.0), plot.floor); close() }
        drawPath(area, tint.copy(alpha = 0.15f))
        drawPath(line, tint, style = Stroke(2.dp.toPx()))
        now?.let {
            val at = plot.at(points.indexOf(it).toDouble() / last, it.v)
            drawLine(faint, Offset(at.x, plot.ceiling), Offset(at.x, plot.floor), 1.dp.toPx())
            drawCircle(tint, 4.dp.toPx(), at)
        }
    }
}

/** The efforts in the sequence done, each with its lap, PR, speed or pace, and its change since the effort before. Below it are the fastest of the
 * others that day: green when faster than this effort, red when slower. A row opens the segment. */
@Composable
private fun SegmentRows(efforts: List<ActivityDetail.SegmentEffort>, rate: String?, units: Units, onOpen: ((ActivityDetail.SegmentEffort) -> Unit)?) {
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    efforts.forEachIndexed { i, e ->
        if (i > 0) androidx.compose.material3.HorizontalDivider()
        Column(Modifier.fillMaxWidth().then(if (onOpen != null) Modifier.clickable { onOpen(e) } else Modifier).padding(vertical = 4.dp).testTag("segment-row"),
            verticalArrangement = Arrangement.spacedBy(2.dp)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(e.name, Modifier.weight(1f, fill = false), style = MaterialTheme.typography.titleSmall)
                e.lap?.let { Text("lap $it", style = MaterialTheme.typography.bodySmall, color = faint) }
                if (e.pr == true) PrBadge()
                androidx.compose.foundation.layout.Spacer(Modifier.weight(0.01f))
                Text((if (e.approx == true) "≈ " else "") + Units.clock(e.elapsedS), style = MaterialTheme.typography.titleSmall,
                    color = if (e.pr == true) MaterialTheme.colorScheme.primary else Color.Unspecified)
            }
            Row {
                Text(listOfNotNull(e.avgSpeedMps?.takeIf { it > 0 }?.let { units.rate(it, rate) }, e.distanceM?.takeIf { it > 0 }?.let { units.segmentDistance(it) }).joinToString(" · "),
                    Modifier.weight(1f), style = MaterialTheme.typography.bodySmall, color = faint)
                TrendLabel(e.trend)
            }
            e.rivals.orEmpty().forEach { r ->
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    Text(r.name, style = MaterialTheme.typography.bodySmall)
                    if (r.pr == true) PrBadge()
                    androidx.compose.foundation.layout.Spacer(Modifier.weight(1f))
                    Text(Units.clock(r.elapsedS), style = MaterialTheme.typography.labelMedium,
                        color = if (r.elapsedS < e.elapsedS) LocalStatus.current.good else if (r.elapsedS > e.elapsedS) LocalStatus.current.bad else faint)
                    TrendLabel(r.trend)
                }
            }
        }
    }
}

/** "↑ 0:10" in green when faster than the effort before, "↓ 0:10" in red when slower, or a dash. */
@Composable
private fun TrendLabel(trend: ActivityDetail.Trend?) {
    when (trend?.dir) {
        "up" -> Text("↑ ${Units.clock(trend.deltaS)}", style = MaterialTheme.typography.labelMedium, color = LocalStatus.current.good)
        "down" -> Text("↓ ${Units.clock(trend.deltaS)}", style = MaterialTheme.typography.labelMedium, color = LocalStatus.current.bad)
        else -> Text("—", style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** The photos and the frames of videos shown last, by their address, so that scrolling back does not get them again. In memory only, and never a
 * friend's: their Headwind decides each time. */
internal object PictureCache {
    private val kept = object : LruCache<String, Bitmap>((Runtime.getRuntime().maxMemory() / 8).toInt()) {
        override fun sizeOf(key: String, value: Bitmap) = value.byteCount
    }

    operator fun get(path: String): Bitmap? = kept.get(path)
    operator fun set(path: String, picture: Bitmap) { kept.put(path, picture) }
}

/** A photo, fetched with the token. A [friend]'s comes from their Headwind each time, which can take a while or not answer: it says so, as the
 * web and the iPhone do. [loads]: fetch it again when this changes. */
@Composable
internal fun AuthenticatedPhoto(
    path: String,
    session: io.github.atombrake.headwind.core.Session,
    modifier: Modifier = Modifier,
    contentScale: ContentScale = ContentScale.Crop,
    friend: Boolean = false,
    loads: Int = 0,
) {
    var loading by remember(path) { mutableStateOf(true) }
    val bitmap by produceState<Bitmap?>(if (friend) null else PictureCache[path], path, if (friend) loads else 0) {
        if (value == null || friend) value = runCatching {
            val apiPath = path.removePrefix("/api/v1/")
            val bytes = session.call { it.data(apiPath) }
            withContext(Dispatchers.Default) { BitmapFactory.decodeByteArray(bytes, 0, bytes.size) }
        }.getOrNull()?.also { if (!friend) PictureCache[path] = it }
        loading = false
    }
    if (bitmap != null) Image(bitmap!!.asImageBitmap(), contentDescription = "Activity photo", modifier, contentScale = contentScale)
    else Box(modifier, contentAlignment = Alignment.Center) {
        if (loading) CircularProgressIndicator(Modifier.size(24.dp))
        else Text(if (friend) "Not available now" else "Photo\nunavailable", textAlign = androidx.compose.ui.text.style.TextAlign.Center, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** A video's address on the server and the token its player sends with every request (Range requests, so it streams). */
private fun videoSource(path: String, session: io.github.atombrake.headwind.core.Session): Pair<String, Map<String, String>>? =
    session.pairing?.let { "${it.server}$path" to mapOf("Authorization" to "Bearer ${it.token}") }

/** The tile of a photo or a video: its thumbnail, with a ▶ over a video's. */
@Composable
internal fun MediaTile(photo: ActivityDetail.Photo, session: io.github.atombrake.headwind.core.Session, modifier: Modifier, loads: Int = 0) {
    val thumb = photo.thumbUrl
    if (thumb == null) VideoTile(photo.url, session, modifier)
    else if (!photo.isVideo) AuthenticatedPhoto(thumb, session, modifier, friend = photo.friend == true, loads = loads)
    else Box(modifier, contentAlignment = Alignment.Center) {
        AuthenticatedPhoto(thumb, session, Modifier.fillMaxSize())
        PlayMark()
    }
}

/** A video that the server has no thumbnail of: a frame half a second in, as on the web and the iPhone. */
@Composable
private fun VideoTile(path: String, session: io.github.atombrake.headwind.core.Session, modifier: Modifier) {
    val frame by produceState(PictureCache[path], path) {
        if (value == null) value = withContext(Dispatchers.IO) {
            runCatching {
                val (url, headers) = videoSource(path, session) ?: return@runCatching null
                val reader = MediaMetadataRetriever()
                try {
                    reader.setDataSource(url, headers)
                    reader.getScaledFrameAtTime(500_000, MediaMetadataRetriever.OPTION_CLOSEST_SYNC, 320, 320)
                } finally {
                    reader.release()
                }
            }.getOrNull()
        }?.also { PictureCache[path] = it }
    }
    Box(modifier.background(MaterialTheme.colorScheme.surfaceVariant), contentAlignment = Alignment.Center) {
        frame?.let { Image(it.asImageBitmap(), contentDescription = null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        PlayMark()
    }
}

@Composable
private fun PlayMark() = Icon(Icons.Filled.PlayArrow, contentDescription = "Play video", tint = Color.White,
    modifier = Modifier.background(Color.Black.copy(alpha = 0.5f), androidx.compose.foundation.shape.CircleShape).padding(4.dp))

/** A video on its way to the server, below the photos that are there. */
@Composable
private fun WaitingVideoRow(video: WaitingVideo, uploads: VideoUploads) {
    val failed = video.state == WaitingVideo.State.Failed
    val sent = uploads.progress[video.id]
    Row(Modifier.fillMaxWidth().testTag("waiting-video"), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        LocalThumb(uploads.file(video), isVideo = true, side = 72.dp)
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(when (video.state) {
                WaitingVideo.State.Preparing, WaitingVideo.State.Waiting -> "Video waiting to upload"
                WaitingVideo.State.Sending -> "Video uploading" + (sent?.let { " · ${(it * 100).toInt()}%" } ?: "")
                WaitingVideo.State.Failed -> "Video not uploaded"
            })
            video.message?.let {
                Text(it, style = MaterialTheme.typography.bodySmall, color = if (failed) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (failed) TextButton(onClick = { uploads.retry(video) }) { Text("Try again") }
            else if (sent != null) LinearProgressIndicator(progress = { sent }, Modifier.fillMaxWidth())
        }
        if (video.state != WaitingVideo.State.Sending) IconButton(onClick = { uploads.remove(video) }) { Icon(Icons.Filled.Delete, contentDescription = "Remove the video") }
    }
}

/** A video playing, from when it opens to when it closes, with a button to pause it or play it again. */
@Composable
internal fun AuthenticatedVideo(path: String, session: io.github.atombrake.headwind.core.Session) {
    val source = remember(path) { videoSource(path, session) } ?: return
    var view by remember { mutableStateOf<VideoView?>(null) }
    var playing by remember { mutableStateOf(true) }
    var failed by remember { mutableStateOf(false) }
    var loaded by remember { mutableStateOf(false) }
    var shape by remember { mutableStateOf<Float?>(null) }         // width over height, once it's loaded: VideoView stretches to fill what it's given
    if (failed) {
        Text("The app could not play this video.")
        return
    }
    Column(horizontalAlignment = Alignment.CenterHorizontally) {
        Box(Modifier.fillMaxWidth().weight(1f, fill = false).height(360.dp), contentAlignment = Alignment.Center) {      // lower on a phone on its side
            AndroidView(
                modifier = (shape?.let { Modifier.aspectRatio(it) } ?: Modifier.fillMaxSize()).testTag("video-player"),
                factory = { ctx ->
                    VideoView(ctx).apply {
                        setVideoURI(source.first.toUri(), source.second)
                        setOnPreparedListener {
                            if (it.videoWidth > 0 && it.videoHeight > 0) shape = it.videoWidth.toFloat() / it.videoHeight
                            loaded = true
                            start()
                        }
                        setOnCompletionListener { playing = false }
                        setOnErrorListener { _, _, _ -> failed = true; true }
                        view = this
                    }
                },
                onRelease = { it.stopPlayback() },
            )
            if (!loaded) CircularProgressIndicator()
        }
        TextButton(onClick = {
            view?.let { if (playing) it.pause() else it.start() }
            playing = !playing
        }, enabled = loaded) { Text(if (playing) "Pause" else "Play") }
    }
}

@Composable
private fun CaptionDialog(initial: String, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    var caption by remember(initial) { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Caption") },
        text = { OutlinedTextField(caption, { caption = it }, modifier = Modifier.testTag("caption-field"), singleLine = false) },
        confirmButton = { TextButton(onClick = { onSave(caption) }) { Text("Save") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

/**
 * One of an activity's findings as the web activity page shows it (templates/_checks.html) and the iPhone app's FindingCard: a question in
 * the warning colours while it waits, else a card to undo the answer. The title, text and buttons come from the server, so a kind this app
 * doesn't know yet still shows and can be answered; a climb adds the recorded and the map's climbs and the stretches where the recording left
 * the ground, and an uplift day its climbs to tick as lifts. Where it is can be picked out on the map and the charts.
 */
@Composable
private fun FindingCard(
    finding: Finding, units: Units, busy: Boolean, picked: Finding.Place?, onPick: (Finding.Place?) -> Unit, onAnswer: (GivenAnswer) -> Unit,
) {
    val lifts = finding.answers.firstNotNullOfOrNull { a -> a.input?.takeIf { it.type == "lifts" }?.options }.orEmpty()
    var ticks by remember(finding) { mutableStateOf(lifts.map { it.ticked ?: false }) }
    var pickLifts by remember(finding.kind) { mutableStateOf(false) }
    val places = finding.show.orEmpty()

    fun given(answer: Finding.Answer) = GivenAnswer(finding, answer, if (answer.input?.type != "lifts") null else buildJsonArray {
        lifts.forEachIndexed { i, l -> add(buildJsonObject { put("t0", l.t0); put("t1", l.t1); put("ticked", ticks[i]) }) }
    })
    val warning = Color(0xFFFF9800)
    androidx.compose.material3.Card(
        modifier = Modifier.fillMaxWidth().testTag("finding-${finding.kind}"),
        colors = if (finding.waiting) androidx.compose.material3.CardDefaults.cardColors(containerColor = warning.copy(alpha = 0.12f))
            else androidx.compose.material3.CardDefaults.cardColors(),
        border = if (finding.waiting) androidx.compose.foundation.BorderStroke(1.dp, warning.copy(alpha = 0.45f)) else null,
    ) {
        Column(Modifier.fillMaxWidth().padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(finding.title, style = MaterialTheme.typography.titleMedium)
            finding.climb?.let { climb ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    FindingStat(climb.recordedM?.let { units.elevation(it) } ?: "none", "Recorded climb")
                    climb.mapM?.let { FindingStat("≈ " + units.elevation(it), "The map's") }
                    if (finding.waiting && climb.stretches.isNotEmpty()) climb.patchedM?.let { FindingStat("≈ " + units.elevation(it), "Stretches fixed") }
                }
                if (finding.waiting) FindingWords.stretches(climb, units, finding.show.orEmpty())?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            finding.text?.takeIf { it.isNotBlank() }?.let {
                Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (lifts.isNotEmpty()) {
                TextButton(onClick = { pickLifts = !pickLifts }, Modifier.testTag("finding-lifts")) {
                    Text(if (pickLifts) "Hide the lifts" else "Select the lifts yourself")
                }
                if (pickLifts) lifts.forEachIndexed { i, lift ->
                    val climb = finding.uplift?.climbs?.getOrNull(i)?.takeIf { it.t0 == lift.t0 }
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                        androidx.compose.material3.Checkbox(ticks[i], { on -> ticks = ticks.toMutableList().also { it[i] = on } },
                            Modifier.testTag("finding-lift-$i"))
                        Column(Modifier.weight(1f)) {
                            Text(FindingWords.lift(lift, climb, units), style = MaterialTheme.typography.bodyMedium)
                            Text(FindingWords.why(climb?.why, finding.uplift?.snow == true), style = MaterialTheme.typography.bodySmall,
                                color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                        if (places.size == lifts.size) TextButton(onClick = { onPick(places[i].takeIf { it != picked }) }) {
                            Text(if (places[i] == picked) "Clear" else "Show")
                        }
                    }
                }
            } else if (finding.waiting && places.isNotEmpty()) {
                Text(if (places.any { it.line.isNotEmpty() }) "Show on the map:" else "Show on the charts:", style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
                places.forEachIndexed { i, place ->
                    TextButton(onClick = { onPick(place.takeIf { it != picked }) }, Modifier.testTag("finding-show-$i")) {
                        Text(place.label, color = if (place == picked) LocalStatus.current.extreme else MaterialTheme.colorScheme.primary)
                    }
                }
            }
            finding.answers.forEachIndexed { i, answer ->
                val tag = Modifier.testTag("finding-answer-${answer.id}")
                if (i == 0 && finding.waiting) Button(onClick = { onAnswer(given(answer)) }, enabled = !busy, modifier = tag) { Text(answer.label) }
                else OutlinedButton(onClick = { onAnswer(given(answer)) }, enabled = !busy, modifier = tag) { Text(answer.label) }
            }
        }
    }
}

@Composable
private fun androidx.compose.foundation.layout.RowScope.FindingStat(value: String, caption: String) {
    Column(Modifier.weight(1f)) {
        Text(value, style = MaterialTheme.typography.titleSmall)
        Text(caption, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** An activity's history as the web page's Changes card (api 17): what was changed and what you answered, newest first, with Undo where it can be. */
@Composable
private fun ChangesCard(changes: List<ActivityChange>, busy: Boolean, onUndo: (ActivityChange) -> Unit) {
    CardContent("Changes") {
        changes.forEachIndexed { i, c ->
            if (i > 0) androidx.compose.material3.HorizontalDivider()
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Column(Modifier.weight(1f)) {
                    val colour = if (c.undone) MaterialTheme.colorScheme.onSurfaceVariant else MaterialTheme.colorScheme.onSurface
                    Text(c.what, style = MaterialTheme.typography.bodyMedium, color = colour)
                    c.figures.forEach { Text("${it.label} ${it.before} → ${it.after}", style = MaterialTheme.typography.bodySmall, color = colour) }
                    Text(c.note, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    if (!c.canUndo) c.blockedBy?.let {
                        Text("Undo “$it” first", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                if (c.canUndo) OutlinedButton(onClick = { onUndo(c) }, enabled = !busy, modifier = Modifier.testTag("change-undo-${c.kind}")) { Text("Undo") }
            }
        }
    }
}

/** The local date, then the time, an activity really started, for a device whose clock was wrong; onSave gets "2026-10-20T18:30". */
@OptIn(androidx.compose.material3.ExperimentalMaterial3Api::class)
@Composable
private fun StartDialog(answer: Finding.Answer, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    val date = androidx.compose.material3.rememberDatePickerState()
    val time = androidx.compose.material3.rememberTimePickerState(is24Hour = android.text.format.DateFormat.is24HourFormat(LocalContext.current))
    var day by remember { mutableStateOf<java.time.LocalDate?>(null) }
    val chosen = day
    if (chosen == null) {
        androidx.compose.material3.DatePickerDialog(
            onDismissRequest = onDismiss,
            confirmButton = {
                // The picker's days are midnights in UTC
                TextButton(enabled = date.selectedDateMillis != null, onClick = {
                    day = date.selectedDateMillis?.let { java.time.Instant.ofEpochMilli(it).atZone(java.time.ZoneOffset.UTC).toLocalDate() }
                }) { Text("Next") }
            },
            dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
        ) { androidx.compose.material3.DatePicker(date) }
    } else AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text(answer.input?.label ?: answer.label) },
        text = { androidx.compose.material3.TimePicker(time) },
        confirmButton = {
            TextButton(onClick = { onSave(chosen.atTime(time.hour, time.minute).format(java.time.format.DateTimeFormatter.ofPattern("yyyy-MM-dd'T'HH:mm"))) }) {
                Text(answer.label)
            }
        },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

/** The part of a map's track picked out, and the map moved to it: back to the whole track when nothing is. */
private class ShownPart {
    private var line: List<List<Double>> = emptyList()
    private var overlays: List<org.osmdroid.views.overlay.Overlay> = emptyList()

    fun show(map: MapView, picked: List<List<Double>>, track: List<List<Double>>) {
        if (picked == line) return
        line = picked
        map.overlays.removeAll(overlays)
        fun points(l: List<List<Double>>) = l.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null }
        val part = points(picked)
        overlays = if (part.isEmpty()) emptyList() else listOf(Polyline().apply {
            // One reading has no length: drawn as a dot by its round cap, from a point beside itself
            setPoints(if (part.size > 1) part else listOf(part[0], GeoPoint(part[0].latitude + 1e-6, part[0].longitude)))
            outlinePaint.color = PICKED.toArgb()
            outlinePaint.strokeWidth = 7 * map.resources.displayMetrics.density
            outlinePaint.strokeCap = android.graphics.Paint.Cap.ROUND
            outlinePaint.strokeJoin = android.graphics.Paint.Join.ROUND
        })
        map.overlays.addAll(overlays)
        part.ifEmpty { points(track) }.takeIf { it.isNotEmpty() }?.let { map.fitTo(it, animated = true) }
        map.invalidate()
    }
}

/** The colour of the point that the charts show, on the map: the web's --c-yellow. */
internal val POINT = Color(0xFFCA8A04)

/** The dots that show on a map where the point of the charts is, each in its colour; none for a place that is null. */
internal class PointDots {
    private var shown: List<Pair<List<Double>?, Color>> = emptyList()
    private var dots: List<MapDot> = emptyList()

    fun show(map: MapView, places: List<Pair<List<Double>?, Color>>) {
        if (places == shown) return
        shown = places
        map.overlays.removeAll(dots)
        dots = places.mapNotNull { (at, colour) -> at?.takeIf { it.size >= 2 }?.let { MapDot(GeoPoint(it[0], it[1]), colour.toArgb()) } }
        map.overlays.addAll(dots)
        map.invalidate()
    }
}
