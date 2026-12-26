package io.github.atombrake.headwind.ui

import android.graphics.Bitmap
import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.filled.AddAPhoto
import androidx.compose.material.icons.filled.Block
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.Delete
import androidx.compose.material.icons.filled.KeyboardArrowDown
import androidx.compose.material.icons.filled.KeyboardArrowUp
import androidx.compose.material.icons.filled.MoreVert
import androidx.compose.material.icons.filled.PhotoCamera
import androidx.compose.material.icons.filled.Schedule
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.RideStore
import io.github.atombrake.headwind.core.SavedRide
import io.github.atombrake.headwind.core.Session
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.File
import java.io.IOException
import java.util.UUID

/**
 * All that was recorded on this phone, with how its upload goes (ios/Headwind/Record/RecordingsView.swift). A menu on each has its bike or kit,
 * photos, GPX file and Delete. One made under another server waits for it, unless the user sends it to this one.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun RecordingsScreen(onBack: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val app = headwindApp()
    val store = app.rides
    val scope = rememberCoroutineScope()
    var error by remember { mutableStateOf<AppError?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    var photosFor by rememberSaveable { mutableStateOf<String?>(null) }
    var deleting by remember { mutableStateOf<SavedRide?>(null) }
    var gearFor by remember { mutableStateOf<SavedRide?>(null) }

    photosFor?.let { id ->
        val ride = store.find(UUID.fromString(id))
        if (ride != null) {
            BackHandler { photosFor = null }
            return WaitingPhotosScreen(ride, onBack = { photosFor = null })
        }
    }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text("Recordings") },
            navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back") } },
            actions = { if (session.pairing?.let { store.waitingCount(it.server) > 0 } == true) TextButton(onClick = app::upload) { Text("Upload") } },
        )
        PullToRefreshBox(refreshing, onRefresh = {
            scope.launch {
                refreshing = true
                try { store.uploadPending() } finally { refreshing = false }
            }
        }, Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize().testTag("recordings-list")) {
                if (store.rides.isEmpty()) item {
                    Column(Modifier.fillParentMaxSize().padding(28.dp), horizontalAlignment = Alignment.CenterHorizontally, verticalArrangement = Arrangement.Center) {
                        Text("No recordings yet", style = MaterialTheme.typography.titleMedium)
                        Text("This page shows the rides, runs and sessions that you record on this phone.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
                items(store.rides, key = { it.id.toString() }) { ride ->
                    RideRow(ride, session, onGear = { gearFor = ride }, onPhotos = { photosFor = ride.id.toString() }, onDelete = { deleting = ride },
                        onSend = { app.uploadWith { store.sendToPaired(ride) } }, onRetry = { app.uploadWith { store.retry(ride) } },
                        onShare = { store.gpxFile(ride).takeIf { it.exists() }?.let { file ->
                            try { sendDocument(context, named(context.cacheDir, file, "${ride.name}.gpx"), "application/gpx+xml") } catch (e: IOException) { error = AppError.Storage(e) }
                        } })
                    HorizontalDivider()
                }
            }
        }
    }

    gearFor?.let { ride ->
        val isRide = ride.summary.sport.isRide
        val choices = if (isRide) session.info?.bikes.orEmpty().map { it.id to it.name } else session.info?.kit.orEmpty().map { it.id to it.name }
        val chosen = if (isRide) ride.summary.bikeId else ride.summary.kitId
        AlertDialog(
            onDismissRequest = { gearFor = null },
            title = { Text(if (isRide) "Bike" else "Kit") },
            text = {
                LazyColumn {
                    items(choices, key = { it.first }) { (id, name) ->
                        DropdownMenuItem(text = { Text(name) }, trailingIcon = { if (id == chosen) Icon(Icons.Filled.Check, contentDescription = "Chosen") }, onClick = {
                            gearFor = null
                            scope.launch { try { if (isRide) store.setBike(id, ride) else store.setKit(id, ride) } catch (e: AppError) { error = e } }
                        })
                    }
                }
            },
            confirmButton = { TextButton(onClick = { gearFor = null }) { Text("Cancel") } },
        )
    }
    deleting?.let { ride ->
        AlertDialog(
            onDismissRequest = { deleting = null },
            title = { Text("Delete “${ride.name}” from this phone?") },
            text = { Text(if (ride.status == SavedRide.Status.Uploaded && ride.photos.isEmpty()) "The activity stays on the server."
                else if (ride.status == SavedRide.Status.Uploaded) "The activity stays on the server, but the photos that wait here are not on it."
                else "It is not on the server. You cannot undo this.") },
            confirmButton = { TextButton(onClick = { deleting = null; store.delete(ride) }) { Text("Delete", color = MaterialTheme.colorScheme.error) } },
            dismissButton = { TextButton(onClick = { deleting = null }) { Text("Cancel") } },
        )
    }
    error?.let {
        AlertDialog(onDismissRequest = { error = null }, title = { Text("There was an error") }, text = { Text(it.message) },
            confirmButton = { TextButton(onClick = { error = null }) { Text("OK") } })
    }
}

/** The file with a name that says what it is, for the app that gets it. */
private fun named(cache: File, file: File, name: String): File {
    val folder = File(cache, "shared-gpx")
    folder.deleteRecursively()
    folder.mkdirs()
    return file.copyTo(File(folder, name))
}

@Composable
private fun RideRow(
    ride: SavedRide, session: Session, onGear: () -> Unit, onPhotos: () -> Unit, onDelete: () -> Unit, onSend: () -> Unit, onRetry: () -> Unit, onShare: () -> Unit,
) {
    var menu by remember { mutableStateOf(false) }
    val sport = ride.summary.sport
    val here = ride.belongsTo(session.pairing?.server)
    Row(Modifier.fillMaxWidth().padding(start = 16.dp, top = 10.dp, bottom = 10.dp, end = 4.dp).testTag("recording-${ride.id}")) {
        Icon(sportIcon(sport.raw), contentDescription = sport.title, Modifier.padding(end = 12.dp, top = 2.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Column(Modifier.weight(1f).semantics(mergeDescendants = true) {}, verticalArrangement = Arrangement.spacedBy(3.dp)) {
            Text(ride.name, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(recordedAt(ride.summary.start), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            Text(details(ride, session).joinToString(" · "), style = MaterialTheme.typography.bodyMedium)
            UploadStatus(ride)
            if (ride.photos.isNotEmpty()) Text("${waitingMedia(ride.photos)} to upload", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
        Box {
            IconButton(onClick = { menu = true }, Modifier.testTag("menu-${ride.id}")) { Icon(Icons.Filled.MoreVert, contentDescription = "More for ${ride.name}") }
            DropdownMenu(expanded = menu, onDismissRequest = { menu = false }) {
                @Composable fun choice(label: String, enabled: Boolean = true, act: () -> Unit) =
                    DropdownMenuItem(text = { Text(label) }, enabled = enabled, onClick = { menu = false; act() })
                val gear = if (sport.isRide) session.info?.bikes.orEmpty().isNotEmpty() else session.info?.kit.orEmpty().isNotEmpty()
                val up = ride.status == SavedRide.Status.Uploaded
                val going = ride.status == SavedRide.Status.Uploading
                if (gear) choice(if (sport.isRide) "Bike" else "Kit", !going && (here || !up), onGear)
                val host = session.pairing?.host
                if (!here && !up && !going && host != null) choice("Upload to $host", act = onSend)
                if (here && ride.status == SavedRide.Status.Rejected) choice("Try the upload again", act = onRetry)
                choice(if (ride.photos.isEmpty()) "Add photos" else "Photos (${ride.photos.size} waiting)",
                    ride.photos.isNotEmpty() || !(ride.status == SavedRide.Status.Rejected || (up && !here)), onPhotos)
                if (ride.hasTrack) choice("Share GPX", act = onShare)
                choice("Delete", !going, onDelete)
            }
        }
    }
}

/** Distance, time and climbing (only the time of a timed session), and the bike or the kit when one was chosen. */
private fun details(ride: SavedRide, session: Session): List<String> = buildList {
    val s = ride.summary
    if (s.sport.hasDistance && s.distance > 0) add(session.units.distance(s.distance))
    add(Units.duration(s.movingS))
    if (s.sport.usesGps) add(session.units.elevation(s.elevationGain))
    s.bikeId?.let { id -> session.info?.bikes?.firstOrNull { it.id == id }?.let { add(it.name) } }
    s.kitId?.let { id -> session.info?.kit?.firstOrNull { it.id == id }?.let { add(it.name) } }
}

/** How the upload goes, or which server it waits for when that isn't the paired one. */
@Composable
internal fun UploadStatus(ride: SavedRide) {
    val session = LocalSession.current
    val muted = MaterialTheme.colorScheme.onSurfaceVariant
    val other = ride.host.takeIf { ride.status != SavedRide.Status.Uploading && !ride.belongsTo(session.pairing?.server) }
    @Composable fun line(icon: ImageVector, text: String, colour: Color) =
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, contentDescription = null, Modifier.size(16.dp), tint = colour)
            Text(text, style = MaterialTheme.typography.bodySmall, color = colour)
        }
    when {
        other != null && ride.status == SavedRide.Status.Uploaded -> line(Icons.Filled.CheckCircle, "Uploaded to $other", LocalStatus.current.good)
        other != null -> line(Icons.Filled.Schedule, "Waiting for $other, the server that it belongs to", muted)
        ride.status == SavedRide.Status.Pending -> line(Icons.Filled.Schedule, "Waiting to upload", muted)
        ride.status == SavedRide.Status.Uploading -> Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(Modifier.size(14.dp), strokeWidth = 2.dp)
            Text("Uploading to Headwind…", style = MaterialTheme.typography.bodySmall, color = muted)
        }
        ride.status == SavedRide.Status.Uploaded -> line(Icons.Filled.CheckCircle, ride.message ?: "Uploaded to Headwind", LocalStatus.current.good)
        ride.status == SavedRide.Status.Failed -> line(Icons.Filled.Warning, ride.message ?: "Upload failed", LocalStatus.current.caution)
        else -> line(Icons.Filled.Block, "Headwind did not accept this recording: ${ride.message?.trimEnd('.') ?: "it could not read the file"}.", MaterialTheme.colorScheme.error)
    }
}

/** The photos of a recording that are still on the phone: add, remove and put in sequence, which is their sequence on the server too. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun WaitingPhotosScreen(ride: SavedRide, onBack: () -> Unit) {
    val context = LocalContext.current
    val app = headwindApp()
    val store = app.rides
    val scope = rememberCoroutineScope()
    var error by remember { mutableStateOf<AppError?>(null) }
    var reading by remember { mutableStateOf(false) }

    fun add(pictures: List<Uri>) {
        if (pictures.isEmpty()) return
        scope.launch {
            reading = true
            for (picture in pictures) try {
                if (VideoPrep.isVideo(context, picture)) {
                    store.addVideo(ride, VideoPrep.copy(context, picture))
                    continue
                }
                val jpeg = PhotoPrep.jpeg(context, picture, keepPlace = true)
                app.uploadWith { try { store.addPhoto(jpeg, ride) } catch (e: AppError) { error = e } }
            } catch (e: AppError) {
                error = e                                       // the others are added all the same
            }
            reading = false
        }
    }
    val picker = rememberLauncherForActivityResult(ActivityResultContracts.PickMultipleVisualMedia(10), ::add)
    val camera = rememberCamera { add(listOf(it)) }
    val canAdd = ride.status != SavedRide.Status.Rejected
    val canAddVideos = LocalSession.current.info?.canAddVideos == true

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Photos") }, navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back") } })
        LazyColumn(Modifier.fillMaxSize().testTag("waiting-photos")) {
            if (ride.photos.isEmpty()) item { Text("There are no photos to upload.", Modifier.padding(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant) }
            itemsIndexed(ride.photos, key = { _, name -> name }) { i, name ->
                val sending = store.sendingPhoto[ride.id] == name
                Row(Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 6.dp).animateItem(), verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                    LocalThumb(store.photoFile(ride, name), RideStore.isVideo(name))
                    Column(Modifier.weight(1f)) {
                        Text("${if (RideStore.isVideo(name)) "Video" else "Photo"} ${i + 1}${if (i == 0) " · cover" else ""}")
                        if (sending) Text("Uploading…", style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    if (ride.photos.size > 1) {
                        IconButton(onClick = { store.movePhoto(ride, i, i - 1) }, enabled = i > 0) { Icon(Icons.Filled.KeyboardArrowUp, contentDescription = "Move ${noun(name)} ${i + 1} up") }
                        IconButton(onClick = { store.movePhoto(ride, i, i + 1) }, enabled = i < ride.photos.lastIndex) {
                            Icon(Icons.Filled.KeyboardArrowDown, contentDescription = "Move ${noun(name)} ${i + 1} down")
                        }
                    }
                    IconButton(onClick = { store.removePhoto(ride, name) }, enabled = !sending) { Icon(Icons.Filled.Delete, contentDescription = "Remove ${noun(name)} ${i + 1}") }
                }
            }
            item {
                Note(if (ride.status == SavedRide.Status.Uploaded) "The app uploads them one at a time, in this order. The page of the activity shows the photos that are already uploaded."
                    else "The app uploads them in this order after the recording is on the server.", Modifier.padding(16.dp))
                HorizontalDivider()
                PhotoButton(Icons.Filled.AddAPhoto, if (canAddVideos) "Add photos or videos" else "Add photos", canAdd && !reading) {
                    picker.launch(PickVisualMediaRequest(if (canAddVideos) ActivityResultContracts.PickVisualMedia.ImageAndVideo else ActivityResultContracts.PickVisualMedia.ImageOnly))
                }
                camera?.let { PhotoButton(Icons.Filled.PhotoCamera, "Take a photo", canAdd && !reading, it) }
            }
        }
    }
    error?.let {
        AlertDialog(onDismissRequest = { error = null }, title = { Text("There was an error") }, text = { Text(it.message) },
            confirmButton = { TextButton(onClick = { error = null }) { Text("OK") } })
    }
}

@Composable
private fun PhotoButton(icon: ImageVector, label: String, enabled: Boolean, onClick: () -> Unit) =
    TextButton(onClick, Modifier.padding(horizontal = 8.dp), enabled) {
        Icon(icon, contentDescription = null, Modifier.padding(end = 8.dp))
        Text(label)
    }

private fun noun(name: String) = if (RideStore.isVideo(name)) "video" else "photo"

/** "2 photos and 1 video". */
internal fun waitingMedia(names: List<String>): String {
    val videos = names.count(RideStore::isVideo)
    fun some(n: Int, what: String) = if (n == 0) null else "$n $what${if (n == 1) "" else "s"}"
    return listOfNotNull(some(names.size - videos, "photo"), some(videos, "video")).joinToString(" and ")
}

/** A photo file on the phone, small, or a frame of a video. */
@Composable
internal fun LocalThumb(file: File, isVideo: Boolean = false, side: Dp = 56.dp) {
    var image by remember(file) { mutableStateOf<Bitmap?>(null) }
    LaunchedEffect(file) {
        image = withContext(Dispatchers.IO) { if (isVideo) VideoPrep.frame(file, 200) else try { decodeAtMost(file.readBytes(), 200) } catch (_: IOException) { null } }
    }
    Surface(Modifier.size(side).clip(RoundedCornerShape(6.dp)), color = MaterialTheme.colorScheme.surfaceVariant) {
        image?.let { Image(it.asImageBitmap(), contentDescription = null, contentScale = ContentScale.Crop) }
    }
}
