package io.github.atombrake.headwind.ui

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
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
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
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
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.graphics.scale
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.ActivityPath
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Finding
import io.github.atombrake.headwind.core.FindingReply
import io.github.atombrake.headwind.core.FindingWords
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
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
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var detail by remember(item.id) { mutableStateOf<ActivityDetail?>(null) }
    var error by remember(item.id) { mutableStateOf<AppError?>(null) }
    var actionError by remember { mutableStateOf<AppError?>(null) }
    var confirmDelete by remember { mutableStateOf(false) }
    var captionPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var selectedPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var deletingPhoto by remember { mutableStateOf<ActivityDetail.Photo?>(null) }
    var busy by remember { mutableStateOf(false) }
    var asking by remember { mutableStateOf<Pair<Finding, Finding.Answer>?>(null) }
    val context = LocalContext.current
    val path = ActivityPath.of(item.id)

    suspend fun load() {
        try {
            detail = session.load(path)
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
                client.upload<PhotosReply>("$path/photos", jpeg, "photo.jpg", mapOf("client_id" to UUID.randomUUID().toString()))
            }
            detail = detail?.copy(photos = reply.photos)
        }
    }

    /** Answer a finding (POST .../findings/<kind>/<answer>), then load the activity again so the stats and charts show the heights now in use. */
    fun sendAnswer(finding: Finding, answer: Finding.Answer) = performAction {
        session.call { it.post<FindingReply>("$path/findings/${finding.kind}/${answer.id}", buildJsonObject {}) }
        load()
    }

    LaunchedEffect(item.id) { load() }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text(detail?.name?.takeIf { it.isNotBlank() } ?: item.title) },
            navigationIcon = { TextButton(onClick = onBack) { Text("Back") } },
            actions = {
                if (detail?.own ?: item.isOwn) IconButton(onClick = { confirmDelete = true }) {
                    Icon(Icons.Filled.Delete, contentDescription = "Delete activity", tint = MaterialTheme.colorScheme.error)
                }
            },
        )
        when {
            detail == null && error == null -> CenterMessage { CircularProgressIndicator() }
            detail == null && error != null -> CenterMessage {
                Column(horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.spacedBy(12.dp)) {
                    Text("Couldn't load activity")
                    Text(error?.message.orEmpty(), color = MaterialTheme.colorScheme.onSurfaceVariant)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            detail != null -> ActivityBody(
                item, detail!!, session.units, session, path, busy,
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
                            val reply = session.call { it.post<PhotosReply>("$path/photos/order", buildJsonObject { put("ids", ids) }) }
                            detail = detail?.copy(photos = reply.photos)
                        }
                    }
                },
                onRefresh = { scope.launch { load() } },
                onOpenWith = { w ->
                    opened = ActivityItem(id = w.activityId, sport = detail?.sport, date = detail?.date ?: item.date, rider = w.rider, own = w.own)
                },
                onCompare = { comparing = it },
                onAnswer = { finding, answer -> if (answer.confirm == null) sendAnswer(finding, answer) else asking = finding to answer },
            )
        }
    }

    actionError?.let { failure ->
        AlertDialog(
            onDismissRequest = { actionError = null },
            title = { Text("Couldn't update activity") },
            text = { Text(failure.message) },
            confirmButton = { TextButton(onClick = { actionError = null }) { Text("OK") } },
        )
    }
    asking?.let { (finding, answer) ->
        AlertDialog(
            onDismissRequest = { asking = null },
            title = { Text(answer.confirm.orEmpty()) },
            confirmButton = { TextButton(onClick = { asking = null; sendAnswer(finding, answer) }) { Text(answer.label) } },
            dismissButton = { TextButton(onClick = { asking = null }) { Text("Cancel") } },
        )
    }
    if (confirmDelete) AlertDialog(
        onDismissRequest = { confirmDelete = false },
        title = { Text("Delete this activity?") },
        text = { Text("It's removed from the server for good, and a Garmin sync won't bring it back.") },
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
            title = { Text("Delete photo?") },
            confirmButton = {
                TextButton(onClick = {
                    deletingPhoto = null
                    performAction {
                        val reply = session.call { it.delete<PhotosReply>("$path/photos/${photo.id}") }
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
                    it.patch<PhotosReply>("$path/photos/${photo.id}", buildJsonObject { put("caption", text) })
                }
                detail = detail?.copy(photos = reply.photos)
            }
        }
        selectedPhoto?.let { photo ->
            AlertDialog(
                onDismissRequest = { selectedPhoto = null },
                title = { Text(photo.caption?.takeIf { it.isNotBlank() } ?: "Activity photo") },
                text = { AuthenticatedPhoto(photo.url, session, Modifier.fillMaxWidth().height(360.dp), ContentScale.Fit) },
                confirmButton = { TextButton(onClick = { selectedPhoto = null }) { Text("Close") } },
            )
        }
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
    onAddPhoto: () -> Unit,
    onEditCaption: (ActivityDetail.Photo) -> Unit,
    onOpenPhoto: (ActivityDetail.Photo) -> Unit,
    onDeletePhoto: (ActivityDetail.Photo) -> Unit,
    onMovePhoto: (Int, Int) -> Unit,
    onRefresh: () -> Unit,
    onOpenWith: (ActivityDetail.DoneWith) -> Unit,
    onCompare: (ActivityDetail.DoneWith) -> Unit,
    onAnswer: (Finding, Finding.Answer) -> Unit,
) {
    val own = detail.own ?: item.isOwn
    val photos = detail.photos.orEmpty()
    val group = io.github.atombrake.headwind.core.ActivitySport.group(detail.sport)
    Column(Modifier.fillMaxSize().verticalScroll(androidx.compose.foundation.rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp)) {
        if (!own) CardContent("Friend activity") {
            Text("${detail.rider ?: item.rider ?: "A friend"}'s activity · synced ${detail.synced.orEmpty()}")
            Text("It's shown as recorded. Changes are made on their Headwind and arrive with the next sync.",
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
        detail.findings.orEmpty().filter { it.waiting }.forEach { FindingCard(it, units, busy, onAnswer) }   // a question, at the top as on the web
        if (detail.zwiftWorld != null && detail.track.orEmpty().size > 1) {
            ZwiftActivityMap(detail, session)
        } else if (detail.track.orEmpty().size > 1) {
            ActivityMap(detail.track.orEmpty(), PersonColour.of(detail.trackColour, MaterialTheme.colorScheme.primary),
                detail.with.orEmpty().map { it.track.orEmpty() to PersonColour.of(it.colour, MaterialTheme.colorScheme.primary) })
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
        detail.series?.let { series ->
            listOfNotNull(
                series.elevation?.takeIf { it.isNotEmpty() }?.let { "Elevation" to it },
                series.speed?.takeIf { it.isNotEmpty() }?.takeIf { group == "ride" }?.let { "Speed" to it },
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
                CardContent(title + suffix) { ActivitySeriesChart(points.map { it.copy(v = it.v * factor) }) }
            }
        }
        detail.findings.orEmpty().filter { !it.waiting }.forEach { FindingCard(it, units, busy, onAnswer) }  // answered, to undo: under the charts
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
            CardContent("Photos") {
                if (busy) Text("Saving…", color = MaterialTheme.colorScheme.onSurfaceVariant)
                if (own) OutlinedButton(onClick = onAddPhoto, enabled = !busy) {
                    Icon(Icons.Filled.Add, contentDescription = null); Text("Add photo")
                }
                if (photos.isEmpty()) Text("No photos yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                photos.forEachIndexed { index, photo ->
                    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        AuthenticatedPhoto(
                            photo.thumbUrl, session,
                            Modifier.size(72.dp).clip(RoundedCornerShape(8.dp)).clickable { onOpenPhoto(photo) },
                        )
                        Column(Modifier.weight(1f)) {
                            Text(photo.caption?.takeIf { it.isNotBlank() } ?: "Photo", maxLines = 2)
                            if (own) TextButton(onClick = { onEditCaption(photo) }, enabled = !busy) { Text("Caption") }
                        }
                        if (own) {
                            IconButton(onClick = { onMovePhoto(index, index - 1) }, enabled = index > 0 && !busy) {
                                Icon(Icons.Filled.KeyboardArrowUp, contentDescription = "Move photo up")
                            }
                            IconButton(onClick = { onMovePhoto(index, index + 1) }, enabled = index < photos.lastIndex && !busy) {
                                Icon(Icons.Filled.KeyboardArrowDown, contentDescription = "Move photo down")
                            }
                            IconButton(onClick = { onDeletePhoto(photo) }, enabled = !busy) {
                                Icon(Icons.Filled.Delete, contentDescription = "Delete photo")
                            }
                        }
                    }
                }
            }
        }
        listOfNotNull(detail.description, detail.notes).firstOrNull { it.isNotBlank() }?.let { CardContent("Notes") { Text(it) } }
        OutlinedButton(onClick = onRefresh, Modifier.fillMaxWidth()) { Text("Refresh activity") }
    }
}

/** An activity's track in its athlete's colour, with those it was done with as beads in theirs over it (api 11). */
@Composable
internal fun ActivityMap(track: List<List<Double>>, colour: Color = Color(0xFF2373D2), others: List<Pair<List<List<Double>>, Color>> = emptyList()) {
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
                    zoomToBoundingBox(BoundingBox(north, east, south, west), true, 48)
                } else points.firstOrNull()?.let { controller.setCenter(it); controller.setZoom(13.0) }
            }
        },
        update = {},
    )
    Text("CyclOSM · © OpenStreetMap contributors · map tiles need a connection", style = MaterialTheme.typography.labelSmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
private fun ZwiftActivityMap(detail: ActivityDetail, session: io.github.atombrake.headwind.core.Session) {
    val world = detail.zwiftWorld ?: return
    val bitmap by produceState<Bitmap?>(null, world.url) {
        value = runCatching {
            val path = world.url.removePrefix("/api/v1/")
            val bytes = session.call { it.data(path) }
            withContext(Dispatchers.IO) { BitmapFactory.decodeByteArray(bytes, 0, bytes.size) }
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
                    val points = detail.track.orEmpty().mapNotNull { point ->
                        if (point.size < 2) null else Offset(
                            ((point[1] - minX) / (maxX - minX) * size.width).toFloat(),
                            ((projectY(point[0]) - top) / (bottom - top) * size.height).toFloat(),
                        )
                    }
                    if (points.size > 1) {
                        val path = Path().apply { moveTo(points.first().x, points.first().y); points.drop(1).forEach { lineTo(it.x, it.y) } }
                        drawPath(path, Color(0xFF1976D2), style = Stroke(width = 5.dp.toPx()))
                    }
                }
            }
        }
        world.credit?.let { Text(it, style = MaterialTheme.typography.labelSmall) }
    }
}

@Composable
private fun ActivitySeriesChart(points: List<ActivityDetail.Point>) {
    val min = points.minOfOrNull { it.v } ?: 0.0
    val max = points.maxOfOrNull { it.v } ?: 1.0
    val span = (max - min).coerceAtLeast(1.0)
    Canvas(Modifier.fillMaxWidth().height(140.dp)) {
        val line = Path()
        points.forEachIndexed { index, point ->
            val x = if (points.size <= 1) size.width / 2 else size.width * index / (points.size - 1)
            val y = size.height - ((point.v - min) / span * size.height).toFloat()
            if (index == 0) line.moveTo(x, y) else line.lineTo(x, y)
        }
        drawPath(line, Color(0xFF1976D2), style = Stroke(3.dp.toPx()))
    }
}

@Composable
private fun AuthenticatedPhoto(
    path: String,
    session: io.github.atombrake.headwind.core.Session,
    modifier: Modifier = Modifier,
    contentScale: ContentScale = ContentScale.Crop,
) {
    val bitmap by produceState<Bitmap?>(null, path) {
        value = runCatching {
            val apiPath = path.removePrefix("/api/v1/")
            val bytes = session.call { it.data(apiPath) }
            BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
        }.getOrNull()
    }
    if (bitmap != null) Image(bitmap!!.asImageBitmap(), contentDescription = "Activity photo", modifier, contentScale = contentScale)
    else Box(modifier, contentAlignment = Alignment.Center) {
        Text("Photo\nunavailable", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

@Composable
private fun CaptionDialog(initial: String, onDismiss: () -> Unit, onSave: (String) -> Unit) {
    var caption by remember(initial) { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = onDismiss,
        title = { Text("Photo caption") },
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
            ?: throw AppError.Validation("Couldn't read the selected photo.")
        val resized = if (maxOf(bitmap.width, bitmap.height) > 1800) {
            val scale = 1800f / maxOf(bitmap.width, bitmap.height)
            bitmap.scale((bitmap.width * scale).toInt(), (bitmap.height * scale).toInt())
        } else bitmap
        try {
            ByteArrayOutputStream().use { output ->
                if (!resized.compress(Bitmap.CompressFormat.JPEG, 84, output)) {
                    throw AppError.Validation("Couldn't prepare the selected photo for upload.")
                }
                output.toByteArray()
            }
        } finally {
            if (resized !== bitmap) resized.recycle()
            bitmap.recycle()
        }
    } catch (e: IOException) {
        throw AppError.Validation("Couldn't read the selected photo: ${e.message ?: "file access failed"}")
    }
}

/**
 * One of an activity's findings as the web activity page shows it (templates/_elevation.html) and the iPhone app's FindingCard: a question in
 * the warning colours while it waits, else a card to undo the answer. The title, text and buttons come from the server, so a kind this app
 * doesn't know yet still shows and can be answered; a climb adds the recorded and the map's climbs and the stretches where the recording left
 * the ground.
 */
@Composable
private fun FindingCard(finding: Finding, units: Units, busy: Boolean, onAnswer: (Finding, Finding.Answer) -> Unit) {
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
                if (finding.waiting) FindingWords.stretches(climb, units)?.let {
                    Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                }
            }
            finding.text?.takeIf { it.isNotBlank() }?.let {
                Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            finding.answers.forEachIndexed { i, answer ->
                val tag = Modifier.testTag("finding-answer-${answer.id}")
                if (i == 0 && finding.waiting) Button(onClick = { onAnswer(finding, answer) }, enabled = !busy, modifier = tag) { Text(answer.label) }
                else OutlinedButton(onClick = { onAnswer(finding, answer) }, enabled = !busy, modifier = tag) { Text(answer.label) }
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
