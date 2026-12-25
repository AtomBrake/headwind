package io.github.atombrake.headwind.ui

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.media.MediaMetadataRetriever
import android.widget.VideoView
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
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
import androidx.compose.foundation.verticalScroll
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
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import androidx.core.graphics.scale
import androidx.core.net.toUri
import io.github.atombrake.headwind.core.ActivityChange
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.ActivityPath
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.ChartSpan
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.Finding
import io.github.atombrake.headwind.core.FindingReply
import io.github.atombrake.headwind.core.FindingWords
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonArray
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import org.osmdroid.config.Configuration
import org.osmdroid.tileprovider.tilesource.XYTileSource
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.Polyline
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.UUID
import kotlin.math.ln
import kotlin.math.tan

@Serializable private data class PhotosReply(val photos: List<ActivityDetail.Photo> = emptyList())
/** An answer pressed on a finding's card, with its input when it takes one. */
private data class GivenAnswer(val finding: Finding, val answer: Finding.Answer, val input: JsonElement? = null)

/** What's picked out on the map and the charts, as the web's purple. */
private val PICKED = Color(0xFF9C27B0)

@Serializable private data class DeletedReply(val deleted: Boolean? = null)

@Composable
fun ActivityDetailScreen(item: ActivityItem, onBack: () -> Unit, onDeleted: (String) -> Unit) {
    // Another athlete's activity done together with this one, opened from the With card: in place of this one until Back
    var opened by remember(item.id) { mutableStateOf<ActivityItem?>(null) }
    opened?.let { other ->
        ActivityDetailScreen(other, onBack = { opened = null }, onDeleted = { opened = null })
        return
    }
    // ...or the two side by side (api 11), from its Compare
    var comparing by remember(item.id) { mutableStateOf<ActivityDetail.DoneWith?>(null) }
    comparing?.let { other ->
        TogetherScreen(item.id, other, onBack = { comparing = null })
        return
    }
    var sharing by remember(item.id) { mutableStateOf<String?>(null) }
    sharing?.let { shared ->
        ShareTrackScreen(shared, onBack = { sharing = null })
        return
    }
    // The Crop screen (api 25); the activity loads again after it
    var cropping by remember(item.id) { mutableStateOf<String?>(null) }
    cropping?.let { cropped ->
        CropScreen(cropped, item.sport, onDone = { cropping = null })
        return
    }
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var detail by remember(item.id) { mutableStateOf<ActivityDetail?>(null) }
    var loads by remember(item.id) { mutableStateOf(0) }           // each Refresh asks for a friend's photos again
    var error by remember(item.id) { mutableStateOf<AppError?>(null) }
    var actionError by remember { mutableStateOf<AppError?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    var captionPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var selectedPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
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

    suspend fun load() {
        try {
            detail = session.load(ActivityPath.of(id), mapOf("inputs" to "1", "videos" to "1"))     // this app can give a date to set (api 13) and play a video (api 21)
            loads++
            error = null
        } catch (e: AppError) {
            error = e
        }
    }

    fun performAction(action: suspend () -> Unit) {
        scope.launch {
            busy = true
            try { action(); actionError = null } catch (e: AppError) { actionError = e } finally { busy = false }
        }
    }

    val photoPicker = rememberLauncherForActivityResult(ActivityResultContracts.GetContent()) { uri ->
        if (uri != null) performAction {
            val jpeg = withContext(Dispatchers.IO) { compressPhoto(context, uri) }
            val reply = session.call { client ->
                client.upload<PhotosReply>("$path/photos?videos=1", jpeg, "photo.jpg", mapOf("client_id" to UUID.randomUUID().toString()))
            }
            detail = detail?.copy(photos = reply.photos)
        }
    }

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
            title = { Text(detail?.name?.takeIf { it.isNotBlank() } ?: item.title) },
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
        when {
            detail == null && error == null -> CenterMessage { CircularProgressIndicator() }
            detail == null && error != null -> CenterMessage {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Could not load the activity")
                    Text(error?.message.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            detail != null -> ActivityBody(
                item, detail!!, session.units, session, path, busy, loads,
                onAddPhoto = { photoPicker.launch("image/*") },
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
                onRefresh = { scope.launch { load() } },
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
            title = { Text("Could not update the activity") },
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
    selectedPhoto?.let { photo ->
        AlertDialog(
            onDismissRequest = { selectedPhoto = null },
            title = { Text(photo.caption?.takeIf { it.isNotBlank() } ?: "Activity ${photo.noun}") },
            text = {
                if (photo.isVideo) AuthenticatedVideo(photo.url, session)
                else AuthenticatedPhoto(photo.url, session, Modifier.fillMaxWidth().height(360.dp), ContentScale.Fit, photo.friend == true)
            },
            confirmButton = { TextButton(onClick = { selectedPhoto = null }) { Text("Close") } },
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
    onAddPhoto: () -> Unit,
    onEditCaption: (ActivityDetail.Photo) -> Unit,
    onOpenPhoto: (ActivityDetail.Photo) -> Unit,
    onDeletePhoto: (ActivityDetail.Photo) -> Unit,
    onMovePhoto: (Int, Int) -> Unit,
    onRefresh: () -> Unit,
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
    val group = io.github.atombrake.headwind.core.ActivitySport.group(detail.sport)
    val scroll = androidx.compose.foundation.rememberScrollState()
    Column(Modifier.fillMaxSize().verticalScroll(scroll).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (!own) CardContent("Friend activity") {
            Text("${detail.rider ?: item.rider ?: "A friend"}'s activity · synced ${detail.synced.orEmpty()}")
            Text("You see the activity as they recorded it. They make changes there, and the next sync brings them here.",
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        detail.with?.takeIf { it.isNotEmpty() }?.let { people ->      // who it was done with, under the title on the web; a row opens theirs
            CardContent("Done together") {
                people.forEach { w ->
                    Column(Modifier.fillMaxWidth().clickable { onOpenWith(w) }.padding(vertical = 4.dp)) {
                        Row(verticalAlignment = Alignment.CenterVertically) {
                            Box(Modifier.size(10.dp).clip(androidx.compose.foundation.shape.CircleShape)
                                .background(PersonColour.of(w.colour, MaterialTheme.colorScheme.primary)))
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
        // The map (or, with none, the charts) goes to the top of the screen when a finding's place is picked out
        var here by remember { mutableStateOf(0) }
        LaunchedEffect(picked) { if (picked != null) scroll.animateScrollTo(here) }
        Box(Modifier.fillMaxWidth().onPlaced { here = it.positionInParent().y.toInt() })
        picked?.let { place ->
            TextButton(onClick = { onPick(null) }, Modifier.testTag("picked-clear")) { Text("Showing ${place.label} · Clear") }
        }
        if (detail.zwiftWorld != null && detail.track.orEmpty().size > 1) {
            ZwiftActivityMap(detail, session, picked?.line.orEmpty())
        } else if (detail.track.orEmpty().size > 1) {
            // A new map for a new track (a crop, or its undo): it's drawn once, when it's made
            androidx.compose.runtime.key(detail.track) {
                ActivityMap(detail.track.orEmpty(), PersonColour.of(detail.trackColour, MaterialTheme.colorScheme.primary),
                    detail.with.orEmpty().map { it.track.orEmpty() to PersonColour.of(it.colour, MaterialTheme.colorScheme.primary) }, picked?.line.orEmpty())
            }
        } else {
            EmptyPanel("No map available", "This activity has no recorded route.")
        }
        CardContent(detail.label ?: detail.sport ?: "Activity") {
            Text(listOfNotNull(detail.date, detail.city).joinToString(" · "), color = MaterialTheme.colorScheme.onSurfaceVariant)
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
            }
            stats.chunked(2).forEach { row ->
                Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                    row.forEach { (label, value) ->
                        Column(Modifier.weight(1f)) {
                            Text(value, style = MaterialTheme.typography.titleSmall)
                            Text(label, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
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
            ).forEach { (title, points) ->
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
                CardContent(title + suffix) { ActivitySeriesChart(points.map { it.copy(v = it.v * factor) }, picked) }
            }
        }
        val changes = detail.changes
        if (changes == null) {          // a server before api 17: the answered findings, to undo
            detail.findings.orEmpty().filter { !it.waiting }.forEach { FindingCard(it, units, busy, picked, onPick, onAnswer) }
        } else if (changes.isNotEmpty()) ChangesCard(changes, busy, onUndo)
        detail.segments?.takeIf { it.isNotEmpty() }?.let { segments ->
            CardContent("Segments") {
                segments.forEach { segment ->
                    Text(segment.name + (segment.lap?.let { " · lap $it" } ?: "") + if (segment.pr == true) " · PR" else "",
                        style = MaterialTheme.typography.titleSmall)
                    Text("${if (segment.approx == true) "≈ " else ""}${Units.clock(segment.elapsedS)}" +
                        (segment.avgSpeedMps?.let {
                            val rate = when (detail.segmentRate) {
                                "pace" -> units.pace(it)
                                "swim" -> units.swimPace(it)
                                else -> units.speed(it)
                            }
                            " · $rate"
                        } ?: "") +
                        (segment.trend?.let { " · ${if (it.dir == "up") "↑" else if (it.dir == "down") "↓" else "—"} ${Units.clock(it.deltaS)}" } ?: ""),
                        color = MaterialTheme.colorScheme.onSurfaceVariant)
                    segment.rivals.orEmpty().forEach { rival -> Text("${rival.name} · ${Units.clock(rival.elapsedS)}", style = MaterialTheme.typography.bodySmall) }
                }
            }
        }
        if (own || photos.isNotEmpty()) {
            CardContent(if (photos.any { it.isVideo }) "Photos and videos" else "Photos") {
                if (busy) Text("Saving…", color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (own) OutlinedButton(onClick = onAddPhoto, enabled = !busy) {
                    Icon(Icons.Filled.Add, contentDescription = null); Text("Add photo")
                }
                if (photos.isEmpty()) Text("No photos yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                photos.forEachIndexed { index, photo ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        val tile = Modifier.size(72.dp).clip(RoundedCornerShape(8.dp)).clickable { onOpenPhoto(photo) }.testTag("${photo.noun}-tile")
                        val thumb = photo.thumbUrl
                        if (thumb == null) VideoTile(photo.url, session, tile) else AuthenticatedPhoto(thumb, session, tile, friend = photo.friend == true, loads = loads)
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
            }
        }
        listOfNotNull(detail.description, detail.notes).firstOrNull { it.isNotBlank() }?.let { CardContent("Notes") { Text(it) } }
        if (own && session.isOn(Feature.Coach)) AnalysisCard(path, detail, session, onAnalysis)
        OutlinedButton(onClick = onRefresh, Modifier.fillMaxWidth()) { Text("Refresh activity") }
    }
}

/** An activity's track in its athlete's colour, with those it was done with as beads in theirs over it (api 11). */
@Composable
internal fun ActivityMap(
    track: List<List<Double>>, colour: Color = Color(0xFF2373D2), others: List<Pair<List<List<Double>>, Color>> = emptyList(),
    picked: List<List<Double>> = emptyList(),
) {
    val shown = remember { ShownPart() }
    androidx.compose.runtime.DisposableEffect(Unit) {
        Configuration.getInstance().userAgentValue = "Headwind Android (https://github.com/AtomBrake/headwind)"
        onDispose { }
    }
    AndroidView(
        modifier = Modifier.fillMaxWidth().height(260.dp).clip(RoundedCornerShape(16.dp)).testTag("activity-map"),
        factory = { ctx ->
            val points = track.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null }
            MapView(ctx).apply {
                setTileSource(XYTileSource(
                    "Headwind CyclOSM", 0, 20, 256, ".png",
                    arrayOf("https://a.tile-cyclosm.openstreetmap.fr/cyclosm/"),
                    "CyclOSM · © OpenStreetMap contributors",
                ))
                setMultiTouchControls(true)
                overlays.add(Polyline().apply {
                    setPoints(points)
                    outlinePaint.color = colour.toArgb()
                    outlinePaint.strokeWidth = 7f
                })
                others.forEach { (line, c) ->
                    overlays.add(Polyline().apply {
                        setPoints(line.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null })
                        outlinePaint.color = c.toArgb()
                        outlinePaint.strokeWidth = 9f
                        outlinePaint.strokeCap = android.graphics.Paint.Cap.ROUND
                        outlinePaint.strokeJoin = android.graphics.Paint.Join.ROUND
                        outlinePaint.pathEffect = android.graphics.DashPathEffect(floatArrayOf(1f, 20f), 0f)
                    })
                }
                if (points.size > 1) {
                    val north = points.maxOf { it.latitude }
                    val south = points.minOf { it.latitude }
                    val east = points.maxOf { it.longitude }
                    val west = points.minOf { it.longitude }
                    // Once it has a size: osmdroid's zoomToBoundingBox never returns on a map that hasn't been laid out
                    val box = BoundingBox(north, east, south, west)
                    addOnFirstLayoutListener { _, _, _, _, _ -> zoomToBoundingBox(box, false, 48) }
                } else points.firstOrNull()?.let { controller.setCenter(it); controller.setZoom(13.0) }
            }
        },
        update = { map -> shown.show(map, picked, track) },
    )
    Text("CyclOSM · © OpenStreetMap contributors · map tiles need a connection", style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun ZwiftActivityMap(detail: ActivityDetail, session: io.github.atombrake.headwind.core.Session, picked: List<List<Double>> = emptyList()) {
    val world = detail.zwiftWorld ?: return
    val bitmap by produceState<Bitmap?>(null, world.url) {
        value = runCatching {
            val path = world.url.removePrefix("/api/v1/")
            val bytes = session.call { it.data(path) }
            withContext(Dispatchers.IO) { decodeAtMost(bytes, 2048) }    // the track is placed by the world's bounds, so any size does
        }.getOrNull()
    }
    CardContent("Map · ${world.name}") {
        if (bitmap == null) Text("Map image unavailable.", color = MaterialTheme.colorScheme.onSurfaceVariant)
        else Box(Modifier.fillMaxWidth().height(260.dp).clip(RoundedCornerShape(12.dp))) {
            Image(bitmap!!.asImageBitmap(), null, Modifier.fillMaxSize(), contentScale = ContentScale.FillBounds)
            Canvas(Modifier.fillMaxSize()) {
                val bounds = world.bounds
                if (bounds.size == 2 && bounds.all { it.size == 2 }) {
                    val minX = bounds[0][1]
                    val maxX = bounds[1][1]
                    fun projectY(lat: Double): Double = -ln(tan(Math.PI / 4 + lat * Math.PI / 360)) * 180 / Math.PI
                    val top = projectY(bounds[1][0])
                    val bottom = projectY(bounds[0][0])
                    fun onMap(line: List<List<Double>>) = line.mapNotNull { point ->
                        if (point.size < 2) null else Offset(
                            ((point[1] - minX) / (maxX - minX) * size.width).toFloat(),
                            ((projectY(point[0]) - top) / (bottom - top) * size.height).toFloat(),
                        )
                    }
                    val points = onMap(detail.track.orEmpty())
                    if (points.size > 1) {
                        val path = Path().apply { moveTo(points.first().x, points.first().y); points.drop(1).forEach { lineTo(it.x, it.y) } }
                        drawPath(path, Color(0xFF1976D2), style = Stroke(width = 5.dp.toPx()))
                    }
                    val part = onMap(picked)
                    part.firstOrNull()?.let { first ->
                        val path = Path().apply { moveTo(first.x, first.y); part.drop(1).forEach { lineTo(it.x, it.y) } }
                        drawPath(path, PICKED, style = Stroke(width = 6.dp.toPx()))
                        drawCircle(PICKED, 6.dp.toPx(), first)
                    }
                }
            }
        }
        world.credit?.let { Text(it, style = MaterialTheme.typography.labelSmall) }
    }
}

@Composable
private fun ActivitySeriesChart(points: List<ActivityDetail.Point>, picked: Finding.Place? = null) {
    val min = points.minOfOrNull { it.v } ?: 0.0
    val max = points.maxOfOrNull { it.v } ?: 1.0
    val span = (max - min).coerceAtLeast(1.0)
    Canvas(Modifier.fillMaxWidth().height(140.dp)) {
        picked?.let { ChartSpan.of(it, points) }?.let { (from, to) ->
            drawRect(PICKED.copy(alpha = 0.22f), Offset(from * size.width, 0f), androidx.compose.ui.geometry.Size((to - from) * size.width, size.height))
        }
        val line = Path()
        points.forEachIndexed { index, point ->
            val x = if (points.size <= 1) size.width / 2 else size.width * index / (points.size - 1)
            val y = size.height - ((point.v - min) / span * size.height).toFloat()
            if (index == 0) line.moveTo(x, y) else line.lineTo(x, y)
        }
        drawPath(line, Color(0xFF1976D2), style = Stroke(3.dp.toPx()))
    }
}

/** A photo, fetched with the token. A [friend]'s comes from their Headwind each time, which can take a while or not answer: it says so, as the
 * web and the iPhone do. [loads]: fetch it again when this changes. */
@Composable
private fun AuthenticatedPhoto(
    path: String,
    session: io.github.atombrake.headwind.core.Session,
    modifier: Modifier = Modifier,
    contentScale: ContentScale = ContentScale.Crop,
    friend: Boolean = false,
    loads: Int = 0,
) {
    var loading by remember(path) { mutableStateOf(true) }
    val bitmap by produceState<Bitmap?>(null, path, if (friend) loads else 0) {
        value = runCatching {
            val apiPath = path.removePrefix("/api/v1/")
            val bytes = session.call { it.data(apiPath) }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        }.getOrNull()
        loading = false
    }
    if (bitmap != null) Image(bitmap!!.asImageBitmap(), contentDescription = "Activity photo", modifier, contentScale = contentScale)
    else Box(modifier, contentAlignment = Alignment.Center) {
        if (friend && loading) CircularProgressIndicator(Modifier.size(24.dp))
        else Text(if (friend) "Not available now" else "Photo\nunavailable", textAlign = androidx.compose.ui.text.style.TextAlign.Center, style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** A video's address on the server and the token its player sends with every request (Range requests, so it streams). */
private fun videoSource(path: String, session: io.github.atombrake.headwind.core.Session): Pair<String, Map<String, String>>? =
    session.pairing?.let { "${it.server}$path" to mapOf("Authorization" to "Bearer ${it.token}") }

/** A video's tile: a frame half a second in, as on the web and the iPhone (the server keeps no thumbnail of one), with a ▶ over it. */
@Composable
private fun VideoTile(path: String, session: io.github.atombrake.headwind.core.Session, modifier: Modifier) {
    val frame by produceState<Bitmap?>(null, path) {
        value = withContext(Dispatchers.IO) {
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
        }
    }
    Box(modifier.background(MaterialTheme.colorScheme.surfaceVariant), contentAlignment = Alignment.Center) {
        frame?.let { Image(it.asImageBitmap(), contentDescription = null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        Icon(Icons.Filled.PlayArrow, contentDescription = "Play video", tint = Color.White,
            modifier = Modifier.background(Color.Black.copy(alpha = 0.5f), androidx.compose.foundation.shape.CircleShape).padding(4.dp))
    }
}

/** A video playing, from when it opens to when it closes, with a button to pause it or play it again. */
@Composable
private fun AuthenticatedVideo(path: String, session: io.github.atombrake.headwind.core.Session) {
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
        Box(Modifier.fillMaxWidth().height(360.dp), contentAlignment = Alignment.Center) {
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
        text = { OutlinedTextField(caption, { caption = it }, label = { Text("Caption") }, singleLine = false) },
        confirmButton = { TextButton(onClick = { onSave(caption) }) { Text("Save") } },
        dismissButton = { TextButton(onClick = onDismiss) { Text("Cancel") } },
    )
}

private suspend fun compressPhoto(context: Context, uri: android.net.Uri): ByteArray = withContext(Dispatchers.IO) {
    try {
        val resolver = context.contentResolver
        val bounds = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        resolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, bounds) }
        val maxSide = maxOf(bounds.outWidth, bounds.outHeight).coerceAtLeast(1)
        val sample = Integer.highestOneBit((maxSide / 1800).coerceAtLeast(1))
        val options = BitmapFactory.Options().apply { inSampleSize = sample }
        val bitmap = resolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, options) }
            ?: throw AppError.Validation("The app could not read the selected photo.")
        val resized = if (maxOf(bitmap.width, bitmap.height) > 1800) {
            val scale = 1800f / maxOf(bitmap.width, bitmap.height)
            bitmap.scale((bitmap.width * scale).toInt(), (bitmap.height * scale).toInt())
        } else bitmap
        try {
            ByteArrayOutputStream().use { output ->
                if (!resized.compress(Bitmap.CompressFormat.JPEG, 84, output)) {
                    throw AppError.Validation("The app could not prepare the selected photo for upload.")
                }
                output.toByteArray()
            }
        } finally {
            if (resized !== bitmap) resized.recycle()
            bitmap.recycle()
        }
    } catch (e: IOException) {
        throw AppError.Validation("The app could not read the selected photo: ${e.message ?: "file access failed"}")
    }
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
                        Text(place.label, color = if (place == picked) PICKED else MaterialTheme.colorScheme.primary)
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
            outlinePaint.strokeWidth = 16f
            outlinePaint.strokeCap = android.graphics.Paint.Cap.ROUND
            outlinePaint.strokeJoin = android.graphics.Paint.Join.ROUND
        })
        map.overlays.addAll(overlays)
        val fit = part.ifEmpty { points(track) }
        if (fit.isNotEmpty()) {
            val box = BoundingBox(fit.maxOf { it.latitude } + 0.001, fit.maxOf { it.longitude } + 0.001,
                fit.minOf { it.latitude } - 0.001, fit.minOf { it.longitude } - 0.001)
            // A map scrolled away and back is a new one, with no size yet (see ActivityMap)
            if (map.isLayoutOccurred) map.zoomToBoundingBox(box, true, 48)
            else map.addOnFirstLayoutListener { _, _, _, _, _ -> map.zoomToBoundingBox(box, false, 48) }
        }
        map.invalidate()
    }
}
