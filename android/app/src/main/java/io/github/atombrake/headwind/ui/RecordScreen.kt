package io.github.atombrake.headwind.ui

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Paint
import android.os.Build
import android.provider.Settings
import android.view.MotionEvent
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.List
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.LinkOff
import androidx.compose.material.icons.filled.LocationOff
import androidx.compose.material.icons.filled.LocationOn
import androidx.compose.material.icons.filled.LocationSearching
import androidx.compose.material.icons.filled.MyLocation
import androidx.compose.material.icons.filled.Pause
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.Stop
import androidx.compose.material.icons.filled.Timer
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilledTonalButton
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.SmallFloatingActionButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableDoubleStateOf
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.layout.onSizeChanged
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.core.content.ContextCompat
import androidx.core.content.edit
import androidx.core.net.toUri
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.atombrake.headwind.HeadwindApplication
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Bike
import io.github.atombrake.headwind.core.FollowRoute
import io.github.atombrake.headwind.core.Kit
import io.github.atombrake.headwind.core.RidePoint
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.RideSummary
import io.github.atombrake.headwind.core.SavedRide
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units
import java.time.Instant
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle
import java.util.UUID
import kotlinx.coroutines.delay
import org.osmdroid.util.BoundingBox
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.Projection
import org.osmdroid.views.overlay.Overlay
import org.osmdroid.views.overlay.Polyline

@Composable
internal fun headwindApp(): HeadwindApplication = LocalContext.current.applicationContext as HeadwindApplication

/** "24 Dec 2026, 08:15", in the phone's own way of writing dates. */
internal fun recordedAt(ms: Long): String =
    DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT).format(Instant.ofEpochMilli(ms).atZone(ZoneId.systemDefault()))

/** The Record tab (ios/Headwind/Record/RecordView.swift). The recording is in [RideRecorder] and not here: turning the phone loses nothing. */
@Composable
fun RecordTab() {
    var recordings by rememberSaveable { mutableStateOf(false) }
    var picking by rememberSaveable { mutableStateOf(false) }
    var sharing by rememberSaveable { mutableStateOf<Int?>(null) }
    val app = headwindApp()
    // A start from outside the app shows the recording, whatever page was open here
    LaunchedEffect(app.recorder.isRecording) { if (app.recorder.isRecording) picking = false }
    val shared = sharing
    if (shared != null) ShareTrackScreen("route", "$shared", onBack = { sharing = null })
    else if (picking) RoutePickerScreen(app.recorder, onShare = { sharing = it }, onBack = { picking = false })
    else if (recordings) {
        BackHandler { recordings = false }
        RecordingsScreen(onBack = { recordings = false })
    } else RecordScreen(onRecordings = { recordings = true }, onRoutes = { picking = true })
    LiveShareDialogs()
}

/** What the app must ask Android for before the first recording, and what the answer was. */
private class Permissions(context: Context) {
    private val prefs = context.getSharedPreferences("record", Context.MODE_PRIVATE)

    /** Asked for one time only: a recording runs without notifications too. */
    private var askedForNotifications: Boolean
        get() = prefs.getBoolean("asked-notifications", false)
        set(value) = prefs.edit { putBoolean("asked-notifications", value) }

    fun toAsk(context: Context, sport: Sport): Array<String> = buildList {
        if (sport.usesGps && !PhoneGps.hasPermission(context)) {
            add(Manifest.permission.ACCESS_FINE_LOCATION)
            add(Manifest.permission.ACCESS_COARSE_LOCATION)         // Android 12 asks for both together, with the choice between them
        }
        if (Build.VERSION.SDK_INT >= 33 && !askedForNotifications &&
            ContextCompat.checkSelfPermission(context, Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED) {
            add(Manifest.permission.POST_NOTIFICATIONS)
        }
    }.toTypedArray()

    fun asked(permissions: Set<String>) {
        if (Manifest.permission.POST_NOTIFICATIONS in permissions) askedForNotifications = true
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun RecordScreen(onRecordings: () -> Unit, onRoutes: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val app = headwindApp()
    val recorder = app.recorder
    val permissions = remember { Permissions(context) }
    var confirmFinish by rememberSaveable { mutableStateOf(false) }
    var justSaved by rememberSaveable { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    /** Why Start did nothing: "off" or "approximate". Until the user allows the location. */
    var refused by rememberSaveable { mutableStateOf<String?>(null) }

    fun save(recovered: Boolean) {
        try {
            val ride = if (recovered) recorder.saveRecovered(app.rides::add) else recorder.finish(app.rides::add)
            justSaved = ride.id.toString()
            app.upload()
        } catch (e: AppError) {
            error = e
        }
    }

    fun start() {
        try {
            app.starter.start()
        } catch (e: AppError) {
            error = e
        }
    }

    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { answer ->
        permissions.asked(answer.keys)
        refused = when {
            !recorder.sport.usesGps || PhoneGps.hasPermission(context) -> null
            answer[Manifest.permission.ACCESS_COARSE_LOCATION] == true -> "approximate"
            else -> "off"
        }
        if (refused == null) start()
    }

    fun press() {
        val needed = permissions.toAsk(context, recorder.sport)
        if (needed.isEmpty()) start() else ask.launch(needed)
    }
    // From a shortcut or the tile, without the location: the same question as Start
    if (MainActivity.askToStart) LaunchedEffect(Unit) { MainActivity.askToStart = false; press() }

    LifecycleResumeEffect(recorder) {
        if (PhoneGps.hasPermission(context)) refused = null             // allowed in Settings meanwhile
        recorder.warmUp()
        onPauseOrDispose { recorder.coolDown() }
    }

    val follows = followsWorkout(recorder)
    val controls = @Composable { RunningControls(recorder, onFinish = { confirmFinish = true }) }
    /** pinned: the controls are below the panel, and not in it. */
    val panel: @Composable ColumnScope.(pinned: Boolean) -> Unit = { pinned ->
        recorder.recovered?.takeIf { !recorder.isRecording }?.let {
            RecoveredCard(it.start, it.sport, onSave = { save(recovered = true) }, onDiscard = recorder::discardRecovered)
        }
        if (session.pairing == null) Notice(Icons.Filled.LinkOff, "Not paired with a server. This ride stays on the phone until you pair again.")
        if (recorder.isRecording) {
            WorkoutCard(session.units, large = follows)
            if (follows) {
                if (!pinned) controls()
                LiveShare(recorder)
                if (recorder.state == RideRecorder.State.Recording) KeepScreenOn()
            } else {
                StatsPanel(recorder, session.units)
                app.guide.progress?.let { RouteProgress(it, session.units) }
                LiveShare(recorder)
                if (recorder.sport.usesGps && PhoneGps.isOff) LocationIsOff()
                controls()
            }
        } else {
            ChosenWorkoutRow(recorder.sport)
            RoutePickerRow(recorder, onRoutes)
            LiveShare(recorder)
            IdleControls(recorder, session.info?.bikes.orEmpty(), session.info?.kit.orEmpty(), refused, ::press)
        }
    }

    Column(Modifier.fillMaxSize().testTag("record-page")) {
        TopAppBar(
            title = { Text(when (recorder.state) { RideRecorder.State.Idle -> "Record"; RideRecorder.State.Recording -> "Recording"; RideRecorder.State.Paused -> "Paused" }) },
            actions = {
                val waiting = app.rides.pendingCount
                IconButton(onClick = onRecordings, modifier = Modifier.testTag("recordings").semantics { if (waiting > 0) stateDescription = "$waiting waiting" }) {
                    BadgedBox(badge = { if (waiting > 0) Badge { Text("$waiting") } }) { Icon(Icons.AutoMirrored.Filled.List, contentDescription = "Recordings") }
                }
            },
        )
        // Narrow: the controls over the map. Wide, as a phone on its side: beside it.
        BoxWithConstraints(Modifier.fillMaxSize()) {
            if (maxWidth >= 600.dp) Row(Modifier.fillMaxSize()) {
                Backdrop(recorder, Modifier.weight(1f).fillMaxHeight())
                Column(Modifier.width(360.dp).fillMaxHeight().verticalScroll(rememberScrollState()).padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp), horizontalAlignment = Alignment.CenterHorizontally) { panel(false) }
            } else if (follows) Column(Modifier.fillMaxSize().padding(horizontal = 16.dp)) {
                // Pause stays on the screen, also if the text and the picture of an exercise are long
                Column(Modifier.weight(1f).verticalScroll(rememberScrollState()).padding(vertical = 12.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp), horizontalAlignment = Alignment.CenterHorizontally) { panel(true) }
                controls()
                Spacer(Modifier.height(12.dp))
            } else {
                var covered by remember { mutableIntStateOf(0) }
                Backdrop(recorder, Modifier.fillMaxSize(), covered)
                Column(Modifier.align(Alignment.BottomCenter).onSizeChanged { covered = it.height }.fillMaxWidth().heightIn(max = maxHeight).verticalScroll(rememberScrollState()).padding(16.dp),
                    verticalArrangement = Arrangement.spacedBy(12.dp), horizontalAlignment = Alignment.CenterHorizontally) { panel(false) }
            }
        }
    }

    val what = recorder.sport.title.lowercase()
    if (confirmFinish && recorder.isRecording) AlertDialog(
        onDismissRequest = { confirmFinish = false },
        title = { Text("Finish this $what?") },
        text = {
            Column(Modifier.fillMaxWidth(), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Button(onClick = { confirmFinish = false; save(recovered = false) }, Modifier.fillMaxWidth().testTag("save-ride")) { Text("Save $what") }
                OutlinedButton(onClick = { confirmFinish = false; recorder.discard() }, Modifier.fillMaxWidth().testTag("discard-ride"),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error)) { Text("Discard $what") }
            }
        },
        confirmButton = { TextButton(onClick = { confirmFinish = false }) { Text("Keep going") } },
    )
    error?.let {
        AlertDialog(
            onDismissRequest = { error = null }, title = { Text("Headwind could not save the ride") }, text = { Text(it.message) },
            confirmButton = { TextButton(onClick = { error = null }) { Text("OK") } },
        )
    }
    app.starter.problem?.let {
        AlertDialog(
            onDismissRequest = { app.starter.problem = null }, title = { Text("The recording did not start") }, text = { Text(it.message) },
            confirmButton = { TextButton(onClick = { app.starter.problem = null }) { Text("OK") } },
        )
    }
    justSaved?.let { id -> app.rides.find(UUID.fromString(id)) }?.let { ride -> SavedDialog(ride, session.units, onRetry = app::upload) { justSaved = null } }
}

/** The phone lies on the floor during an exercise, and nobody touches it. */
@Composable
private fun KeepScreenOn() {
    val view = LocalView.current
    DisposableEffect(view) {
        view.keepScreenOn = true
        onDispose { view.keepScreenOn = false }
    }
}

// The map, or the figure of a timed sport

@Composable
private fun Backdrop(recorder: RideRecorder, modifier: Modifier, covered: Int = 0) {
    if (recorder.sport.usesGps) RideMap(recorder, modifier, covered)
    else Surface(modifier, color = MaterialTheme.colorScheme.surfaceContainerLow) {
        Box(contentAlignment = Alignment.TopCenter) {
            Icon(sportIcon(recorder.sport.raw), contentDescription = null, Modifier.padding(top = 32.dp).size(200.dp), tint = Accent.copy(alpha = 0.14f))
        }
    }
}

/**
 * Where the phone is, and the track of the recording. The map stays on the phone until a finger moves it; a button brings it back.
 * The controls are over its lowest [covered] pixels: the phone is in the middle of what is left.
 */
@SuppressLint("ClickableViewAccessibility")                              // it only looks at the touch, and the map handles it
@Composable
private fun RideMap(recorder: RideRecorder, modifier: Modifier, covered: Int) {
    val context = LocalContext.current
    val accent = Accent.toArgb()
    val app = headwindApp()
    val route = if (recorder.isRecording) app.guide.route else app.routes.chosen
    var follow by rememberSaveable { mutableStateOf(route == null || recorder.isRecording) }
    var wasRecording by rememberSaveable { mutableStateOf(recorder.isRecording) }
    LaunchedEffect(recorder.isRecording, route?.id) {
        if (recorder.isRecording && !wasRecording || route == null) follow = true
        wasRecording = recorder.isRecording
    }
    val drawn = remember { RideOverlays() }
    val here = recorder.lastFix
    Box(modifier) {
        AndroidView(
            modifier = Modifier.fillMaxSize().clipToBounds().testTag("record-map"),     // osmdroid draws over what is around it
            factory = { ctx ->
                MapView(ctx).apply {
                    useHeadwindTiles()
                    drawn.addTo(this, accent)
                    minZoomLevel = 3.0
                    val start = PhoneGps.lastKnown(context)
                    controller.setZoom(if (start == null) 5.0 else 16.0)
                    controller.setCenter(start?.let { GeoPoint(it.first, it.second) } ?: GeoPoint(54.0, -2.5))
                    setOnTouchListener { _, event -> if (event.actionMasked == MotionEvent.ACTION_MOVE) follow = false; false }
                }
            },
            update = { map ->
                map.setMapCenterOffset(0, -minOf(covered, map.height * 7 / 10) / 2)
                drawn.show(map, recorder.track(), here, follow, route, whole = !recorder.isRecording && !follow)
            },
            onRelease = { it.onDetach() },
        )
        Column(Modifier.align(Alignment.TopStart).padding(8.dp)) {
            Surface(shape = RoundedCornerShape(6.dp), color = MaterialTheme.colorScheme.surface.copy(alpha = 0.8f)) { Box(Modifier.padding(horizontal = 6.dp)) { MapCredit() } }
        }
        if (!follow) SmallFloatingActionButton(onClick = { follow = true }, Modifier.align(Alignment.TopEnd).padding(top = 32.dp, end = 12.dp)) {
            Icon(Icons.Filled.MyLocation, contentDescription = "Show where I am")
        }
    }
}

/** The track in its stretches between pauses, at most approximately 2,000 points so that a long ride stays smooth. Read with [RideRecorder.fixes]. */
private fun RideRecorder.track(): List<List<RidePoint>> {
    if (fixes == 0 || !isRecording) return emptyList()
    val step = maxOf(1, tracker.pointCount / 2000)
    return tracker.segments.filter { it.size > 1 }.map { s -> if (step == 1) s.toList() else s.filterIndexed { i, _ -> i % step == 0 || i == s.lastIndex } }
}

private class RideOverlays {
    private val lines = mutableListOf<Polyline>()
    private val dot = Dot()
    private var colour = 0
    private var seen: RidePoint? = null
    private var zoomed = false
    private var way: Polyline? = null
    private var wayId: Int? = null

    fun addTo(map: MapView, accent: Int) {
        colour = accent
        dot.colour = accent
        lines.clear()
        zoomed = false
        seen = null
        way = null
        wayId = null
        map.overlays.add(dot)
    }

    fun show(map: MapView, track: List<List<RidePoint>>, here: RidePoint?, follow: Boolean, route: FollowRoute?, whole: Boolean) {
        if (route?.id != wayId) {
            way?.let(map.overlays::remove)
            wayId = route?.id
            way = route?.let { r ->
                Polyline().apply {
                    outlinePaint.color = ROUTE.copy(alpha = 0.65f).toArgb()
                    outlinePaint.strokeWidth = 7 * map.resources.displayMetrics.density
                    outlinePaint.strokeCap = Paint.Cap.ROUND
                    outlinePaint.strokeJoin = Paint.Join.ROUND
                    setOnClickListener { _, _, _ -> false }
                    setPoints(r.line.map { GeoPoint(it[0], it[1]) })
                }
            }
            way?.let { map.overlays.add(0, it) }
            // Chosen before Start: all of it
            if (route != null && whole) fit(map, route)
        }
        while (lines.size > track.size) map.overlays.remove(lines.removeAt(lines.lastIndex))
        while (lines.size < track.size) lines += Polyline().apply {
            outlinePaint.color = colour
            outlinePaint.strokeWidth = 5 * map.resources.displayMetrics.density
            outlinePaint.strokeCap = Paint.Cap.ROUND
            outlinePaint.strokeJoin = Paint.Join.ROUND
            setOnClickListener { _, _, _ -> false }                 // a tap would open osmdroid's bubble
            map.overlays.add(if (way == null) 0 else 1, this)       // over the route
        }
        track.forEachIndexed { i, s -> lines[i].setPoints(s.map { GeoPoint(it.lat, it.lon) }) }
        dot.at = here
        if (here != null && follow && here != seen) {
            if (!zoomed && map.zoomLevelDouble < 14) map.controller.setZoom(16.0)
            zoomed = true
            map.controller.setCenter(GeoPoint(here.lat, here.lon))
        }
        // Only a position that the map followed: after the button, it moves at once and not with the next fix
        seen = if (follow) here else null
        if (!follow) zoomed = false                                 // and near again
        map.invalidate()
    }

    private fun fit(map: MapView, route: FollowRoute) {
        val box = BoundingBox.fromGeoPoints(route.line.map { GeoPoint(it[0], it[1]) })
        // The controls are over the lower half of a tall screen, thus the route gets half the height
        val more = box.latitudeSpan / 2
        fun zoom() = map.zoomToBoundingBox(if (map.height > map.width) BoundingBox(box.latNorth + more, box.lonEast, box.latSouth - more, box.lonWest) else box, false, 60)
        if (map.width > 0) zoom() else map.addOnFirstLayoutListener { _, _, _, _, _ -> zoom() }
    }

    /** A dot with a white edge, in a faint circle as large as the fix is uncertain. */
    private class Dot : Overlay() {
        var at: RidePoint? = null
        var colour = 0
        private val paint = Paint(Paint.ANTI_ALIAS_FLAG)

        override fun draw(canvas: Canvas, projection: Projection) {
            val p = at ?: return
            val place = projection.toPixels(GeoPoint(p.lat, p.lon), null)
            val dp = android.content.res.Resources.getSystem().displayMetrics.density
            val (x, y) = place.x.toFloat() to place.y.toFloat()
            p.accuracy?.let {
                paint.color = colour
                paint.alpha = 40
                canvas.drawCircle(x, y, projection.metersToPixels(it.toFloat()), paint)
            }
            paint.color = android.graphics.Color.WHITE
            canvas.drawCircle(x, y, 9 * dp, paint)
            paint.color = colour
            canvas.drawCircle(x, y, 6.5f * dp, paint)
        }
    }
}

// Before Start

@Composable
private fun IdleControls(recorder: RideRecorder, bikes: List<Bike>, kit: List<Kit>, refused: String?, onStart: () -> Unit) {
    val context = LocalContext.current
    val sport = recorder.sport
    Surface(shape = CircleShape, tonalElevation = 3.dp, shadowElevation = 1.dp) {
        Row(Modifier.padding(horizontal = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Choice("sport-picker", "sport", sport.title, sportIcon(sport.raw), Sport.onPhone.map { Option(it.title, sportIcon(it.raw)) { recorder.choose(it) } })
            // Each sport starts on the bike or the kit last chosen for it, else on the server's default
            if (sport.isRide && bikes.isNotEmpty()) {
                val picked = Bike.pick(recorder.chosenBike, bikes, sport)
                Choice("bike-picker", "bike", bikes.firstOrNull { it.id == picked }?.name ?: "No bike", null, bikes.map { Option(it.name) { recorder.chooseBike(it.id) } })
            } else if (Kit.hasPicker(sport, kit)) {
                val picked = Kit.pick(recorder.chosenKit, kit, sport)
                Choice("kit-picker", "kit", kit.firstOrNull { it.id == picked }?.name ?: "No kit", null, kit.map { Option(it.name) { recorder.chooseKit(it.id) } })
            }
        }
    }
    if (sport.usesGps && refused != null) {
        Notice(Icons.Filled.LocationOff,
            if (refused == "approximate") "Headwind has only your approximate location. Allow the precise location in Settings to record rides."
            else "Location access is off. Allow it in Settings to record rides.")
        TextButton(onClick = {
            context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, "package:${context.packageName}".toUri()))
        }) { Text("Open Settings") }
    }
    Button(onClick = onStart, Modifier.fillMaxWidth().heightIn(min = 56.dp).testTag("start-ride")) {
        Icon(sportIcon(sport.raw), contentDescription = null, Modifier.padding(end = 8.dp))
        Text("Start ${sport.title.lowercase()}", style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
    }
    when {
        !sport.usesGps -> Chip(Icons.Filled.Timer, "Time only, no GPS")
        refused != null -> {}
        !PhoneGps.hasPermission(context) -> Chip(Icons.Filled.LocationSearching, "Headwind asks for your location when you start")
        PhoneGps.isOff -> LocationIsOff()
        else -> {
            val ready = everySecond { recorder.gpsReady }
            Chip(if (ready) Icons.Filled.LocationOn else Icons.Filled.LocationSearching, if (ready) "GPS ready" else "Waiting for GPS…", if (ready) LocalStatus.current.good else Color.Unspecified)
        }
    }
}

private class Option(val label: String, val icon: ImageVector? = null, val pick: () -> Unit)

@Composable
private fun Choice(tag: String, what: String, shown: String, icon: ImageVector?, options: List<Option>) {
    var open by remember { mutableStateOf(false) }
    Box {
        TextButton(onClick = { open = true }, modifier = Modifier.testTag(tag)) {
            icon?.let { Icon(it, contentDescription = null, Modifier.padding(end = 6.dp).size(20.dp)) }
            Text(shown, Modifier.weight(1f, fill = false), maxLines = 1, overflow = TextOverflow.Ellipsis)
            Icon(Icons.Filled.ArrowDropDown, contentDescription = "Change the $what")
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            options.forEach { o ->
                DropdownMenuItem(text = { Text(o.label) }, onClick = { open = false; o.pick() }, leadingIcon = o.icon?.let { { Icon(it, contentDescription = null) } })
            }
        }
    }
}

// During a recording

/** [read] again each second, for what changes with the time and not with the state. */
@Composable
internal fun <T> everySecond(read: () -> T): T {
    var tick by remember { mutableDoubleStateOf(0.0) }
    LaunchedEffect(Unit) {
        while (true) {
            delay(1000L - System.currentTimeMillis() % 1000)
            tick++
        }
    }
    return tick.let { read() }
}

@Composable
private fun StatsPanel(recorder: RideRecorder, units: Units) {
    val elapsed = everySecond { recorder.elapsedS }
    val sport = recorder.sport
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(20.dp), tonalElevation = 3.dp, shadowElevation = 2.dp) {
        Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(10.dp), horizontalAlignment = Alignment.CenterHorizontally) {
            Text(Units.clock(elapsed), Modifier.testTag("ride-elapsed"), fontSize = if (sport.usesGps) 44.sp else 64.sp, fontWeight = FontWeight.SemiBold,
                style = MaterialTheme.typography.displayMedium.copy(fontFeatureSettings = "tnum"))
            if (sport.usesGps) {
                val t = recorder.fixes.let { recorder.tracker }          // read with fixes, which is the state that changes
                StatGrid(listOf(
                    Figure(units.distance(t.distance), "Distance"),
                    Figure(units.rate(if (recorder.state == RideRecorder.State.Recording) t.currentSpeed else 0.0, sport), Units.rateCaption(sport)),
                    Figure(units.rate(t.averageSpeed, sport), Units.rateCaption(sport, average = true)),
                    Figure(units.elevation(t.elevationGain), "Climbing"),
                ))
            } else Text(if (recorder.state == RideRecorder.State.Paused) "Paused" else sport.title, style = MaterialTheme.typography.titleMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
        }
    }
}

@Composable
private fun RunningControls(recorder: RideRecorder, onFinish: () -> Unit) {
    Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        val each = Modifier.weight(1f).heightIn(min = 56.dp)
        if (recorder.state == RideRecorder.State.Recording) FilledTonalButton(onClick = recorder::pause, each.testTag("pause-ride")) {
            Icon(Icons.Filled.Pause, contentDescription = null)
            Text("Pause", Modifier.padding(start = 6.dp))
        } else Button(onClick = recorder::resume, each.testTag("resume-ride")) {
            Icon(Icons.Filled.PlayArrow, contentDescription = null)
            Text("Resume", Modifier.padding(start = 6.dp))
        }
        Button(onClick = onFinish, each.testTag("finish-ride"), colors = ButtonDefaults.buttonColors(containerColor = BAD, contentColor = Color.White)) {
            Icon(Icons.Filled.Stop, contentDescription = null)
            Text("Finish", Modifier.padding(start = 6.dp))
        }
    }
}

// Messages

@Composable
private fun Notice(icon: ImageVector, text: String) {
    Surface(Modifier.fillMaxWidth(), shape = RoundedCornerShape(12.dp), tonalElevation = 3.dp, shadowElevation = 1.dp) {
        Row(Modifier.padding(12.dp), horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, contentDescription = null)
            Text(text, style = MaterialTheme.typography.bodyMedium)
        }
    }
}

@Composable
private fun LocationIsOff() {
    val context = LocalContext.current
    Notice(Icons.Filled.LocationOff, "Location is off on this phone. Headwind needs it to record where you go.")
    TextButton(onClick = { context.startActivity(Intent(Settings.ACTION_LOCATION_SOURCE_SETTINGS)) }) { Text("Switch it on") }
}

@Composable
private fun Chip(icon: ImageVector, text: String, tint: Color = Color.Unspecified) {
    val colour = if (tint == Color.Unspecified) MaterialTheme.colorScheme.onSurfaceVariant else tint
    Surface(shape = CircleShape, tonalElevation = 3.dp, shadowElevation = 1.dp) {
        Row(Modifier.padding(horizontal = 12.dp, vertical = 5.dp), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(icon, contentDescription = null, Modifier.size(16.dp), tint = colour)
            Text(text, style = MaterialTheme.typography.labelMedium, color = colour)
        }
    }
}

@Composable
private fun RecoveredCard(start: Long, sport: Sport, onSave: () -> Unit, onDiscard: () -> Unit) {
    Surface(Modifier.fillMaxWidth().testTag("recovered"), shape = RoundedCornerShape(16.dp), tonalElevation = 3.dp, shadowElevation = 2.dp) {
        Column(Modifier.padding(14.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("Unfinished ${sport.title.lowercase()} from ${recordedAt(start)}", style = MaterialTheme.typography.titleSmall)
            Text("Headwind stopped before it saved this ride. Do you want to save the recorded part?", style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = onSave, Modifier.testTag("save-recovered")) { Text("Save") }
                OutlinedButton(onClick = onDiscard, Modifier.testTag("discard-recovered"),
                    colors = ButtonDefaults.outlinedButtonColors(contentColor = MaterialTheme.colorScheme.error)) { Text("Discard") }
            }
        }
    }
}

/** After Finish: the figures, and how the upload goes. */
@Composable
private fun SavedDialog(ride: SavedRide, units: Units, onRetry: () -> Unit, onDone: () -> Unit) = AlertDialog(
    onDismissRequest = onDone,
    title = { Text(ride.name) },
    text = {
        Column(Modifier.testTag("ride-saved"), verticalArrangement = Arrangement.spacedBy(12.dp)) {
            StatGrid(figures(ride.summary, units))
            UploadStatus(ride)
            if (ride.status == SavedRide.Status.Failed) TextButton(onClick = onRetry) { Text("Try again") }
        }
    },
    confirmButton = { TextButton(onClick = onDone) { Text("Done") } },
)

private fun figures(s: RideSummary, units: Units): List<Figure> =
    if (!s.sport.usesGps) listOf(Figure(Units.duration(s.movingS), "Time"))
    else listOf(
        Figure(units.distance(s.distance), "Distance"),
        Figure(Units.duration(s.movingS), "Moving time"),
        Figure(units.rate(if (s.movingS > 0) s.distance / s.movingS else 0.0, s.sport), Units.rateCaption(s.sport, average = true)),
        Figure(units.elevation(s.elevationGain), "Climbing"),
    )
