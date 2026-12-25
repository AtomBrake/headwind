package io.github.atombrake.headwind.ui

import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ArrowBack
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Check
import androidx.compose.material.icons.filled.Close
import androidx.compose.material.icons.filled.Directions
import androidx.compose.material.icons.filled.Route
import androidx.compose.material.icons.filled.Share
import androidx.compose.material.icons.filled.TurnLeft
import androidx.compose.material.icons.filled.TurnRight
import androidx.compose.material.icons.filled.TurnSharpLeft
import androidx.compose.material.icons.filled.TurnSharpRight
import androidx.compose.material.icons.filled.UTurnLeft
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.app.NotificationCompat
import io.github.atombrake.headwind.R
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.FollowRoute
import io.github.atombrake.headwind.core.OffRouteAlarm
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.RouteFollower
import io.github.atombrake.headwind.core.RouteGuide
import io.github.atombrake.headwind.core.RouteSummary
import io.github.atombrake.headwind.core.RouteTurn
import io.github.atombrake.headwind.core.TurnAlarm
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.route
import io.github.atombrake.headwind.core.routes
import kotlinx.coroutines.launch
import java.text.DateFormat
import java.util.Date
import kotlin.math.cos

/** A route, against the accent colour of the track. */
internal val ROUTE = Color(0xFF9C4DCC)

/** A card in the panel of the Record screen. */
@Composable
internal fun PanelCard(modifier: Modifier = Modifier, content: @Composable ColumnScope.() -> Unit) =
    Surface(modifier.fillMaxWidth(), shape = RoundedCornerShape(14.dp), tonalElevation = 3.dp, shadowElevation = 1.dp) {
        Column(Modifier.padding(horizontal = 14.dp, vertical = 8.dp), verticalArrangement = Arrangement.spacedBy(4.dp), content = content)
    }

/** Before Start: the route that the recording will follow. Only for a sport with GPS. */
@Composable
internal fun RoutePickerRow(recorder: RideRecorder, onPick: () -> Unit) {
    val session = LocalSession.current
    val routes = headwindApp().routes
    val chosen = routes.chosen
    val canFollow = session.info?.canFollowRoutes == true
    if (!recorder.sport.usesGps || !canFollow && chosen == null) return

    // Another sport with a route chosen: the athlete's pace for that sport, for the finish time. Without a signal it stays as it was.
    LaunchedEffect(recorder.sport) {
        val r = routes.chosen ?: return@LaunchedEffect
        if (!canFollow || r.fetchedAt?.let { System.currentTimeMillis() - it < 5000 } == true) return@LaunchedEffect
        try {
            val fresh = session.call { it.route(r.id, recorder.sport) }
            if (routes.chosen?.id == r.id) routes.choose(fresh)
        } catch (_: AppError) {
        }
    }
    PanelCard {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Row(
                Modifier.weight(1f).heightIn(min = 44.dp).clickable(enabled = canFollow, onClick = onPick).testTag("route-picker"),
                horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically,
            ) {
                if (chosen != null) {
                    RouteOutline(chosen.summary.outline, Modifier.size(28.dp))
                    Column(Modifier.weight(1f)) {
                        Text(chosen.name, fontWeight = FontWeight.SemiBold, maxLines = 1, overflow = TextOverflow.Ellipsis)
                        Text(chosen.summary.figures(session.units, chosen.predictedS), style = MaterialTheme.typography.bodySmall,
                            color = MaterialTheme.colorScheme.onSurfaceVariant, maxLines = 1, overflow = TextOverflow.Ellipsis)
                    }
                } else {
                    Icon(Icons.Filled.Route, contentDescription = null)
                    Text("Follow a route", Modifier.weight(1f))
                }
                if (chosen == null) Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null, tint = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            if (chosen != null) IconButton(onClick = { routes.choose(null) }, Modifier.testTag("route-clear")) {
                Icon(Icons.Filled.Close, contentDescription = "Do not follow a route")
            }
        }
    }
}

/** The athlete's routes for the sport: the nearest first when the phone knows where it is. The last list shows while a new one loads. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun RoutePickerScreen(recorder: RideRecorder, onShare: (Int) -> Unit, onBack: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val routes = headwindApp().routes
    val scope = rememberCoroutineScope()
    val sport = recorder.sport
    var loading by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<String?>(null) }
    var opening by remember { mutableStateOf<Int?>(null) }
    var search by rememberSaveable { mutableStateOf("") }
    val here = remember { recorder.lastFix?.let { it.lat to it.lon } ?: PhoneGps.lastKnown(context) }
    val list = routes.lists[sport.raw].orEmpty()
    fun away(r: RouteSummary): Double? = here?.let { h -> r.start?.let { RouteFollower.metres(h.first, h.second, it.first, it.second) } }
    val shown = remember(list, search, here) {
        val found = list.filter { it.name.contains(search.trim(), ignoreCase = true) }
        if (here == null) found else found.sortedBy { away(it) ?: Double.POSITIVE_INFINITY }
    }

    suspend fun load() {
        loading = true
        try {
            routes.remember(session.call { it.routes(sport) }, sport)
            problem = null
        } catch (e: AppError) {
            problem = when {
                routes.lists[sport.raw].isNullOrEmpty() -> "Headwind could not load your routes: ${e.message}"
                e is AppError.Network -> "No signal. These are the last routes that the app loaded."
                else -> "${e.message} These are the last routes that the app loaded."
            }
        } finally {
            loading = false
        }
    }

    /** With no signal, the copy that the phone kept, if there is one. */
    fun open(summary: RouteSummary) {
        if (opening != null) return
        opening = summary.id
        scope.launch {
            try {
                routes.choose(session.call { it.route(summary.id, sport) })
                onBack()
            } catch (e: AppError) {
                val kept = routes.stored(summary.id)
                if (kept != null) {
                    routes.choose(kept)
                    onBack()
                } else problem = "Headwind could not load ${summary.name}: ${e.message}"
            } finally {
                opening = null
            }
        }
    }

    LaunchedEffect(sport) { load() }
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text("Follow a route") },
            navigationIcon = { IconButton(onClick = onBack) { Icon(Icons.AutoMirrored.Filled.ArrowBack, contentDescription = "Back") } },
        )
        OutlinedTextField(search, { search = it }, Modifier.fillMaxWidth().padding(horizontal = 16.dp).testTag("route-search"), label = { Text("Search your routes") }, singleLine = true)
        problem?.let { Text(it, Modifier.padding(16.dp, 8.dp).testTag("route-problem"), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
        PullToRefreshBox(loading, onRefresh = { scope.launch { load() } }, Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize().testTag("route-list")) {
                item {
                    Row(Modifier.fillMaxWidth().clickable { routes.choose(null); onBack() }.heightIn(min = 52.dp).padding(horizontal = 16.dp), verticalAlignment = Alignment.CenterVertically) {
                        Text("No route", Modifier.weight(1f))
                        if (routes.chosen == null) Icon(Icons.Filled.Check, contentDescription = "Selected", tint = MaterialTheme.colorScheme.primary)
                    }
                    HorizontalDivider()
                }
                items(shown, key = { it.id }) { route ->
                    Row(verticalAlignment = Alignment.CenterVertically) {
                        Row(
                            Modifier.weight(1f).clickable(enabled = opening == null) { open(route) }.testTag("route-${route.id}").padding(16.dp, 10.dp),
                            horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Surface(shape = RoundedCornerShape(8.dp), color = MaterialTheme.colorScheme.surfaceContainerHigh) { RouteOutline(route.outline, Modifier.padding(4.dp).size(44.dp)) }
                            Column(Modifier.weight(1f)) {
                                Text(route.name, maxLines = 2, overflow = TextOverflow.Ellipsis)
                                Text(route.figures(session.units), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                away(route)?.let {
                                    Text(if (it < 100) "Starts here" else "Starts ${session.units.distance(it)} away", style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                                }
                            }
                            if (opening == route.id) CircularProgressIndicator(Modifier.size(24.dp))
                            else if (routes.chosen?.id == route.id) Icon(Icons.Filled.Check, contentDescription = "Selected", tint = MaterialTheme.colorScheme.primary)
                        }
                        if (session.info?.canShareRoutes == true) IconButton(onClick = { onShare(route.id) }, Modifier.testTag("share-route-${route.id}")) {
                            Icon(Icons.Filled.Share, contentDescription = "Share ${route.name}")
                        }
                    }
                }
                if (shown.isEmpty() && !loading && (problem == null || list.isNotEmpty())) item {
                    Text(
                        if (search.isBlank()) "No routes for a ${sport.title.lowercase()}. To save one, use the Routes page on the web. A route can come from a GPX file, an activity, Strava or Garmin."
                        else "No route has “${search.trim()}” in its name.",
                        Modifier.padding(16.dp), color = MaterialTheme.colorScheme.onSurfaceVariant,
                    )
                }
            }
        }
    }
}

/** While it follows a route: the next turn, the distance done and to go, and the finish time. Before it joins the route, how far away it is. */
@Composable
internal fun RouteProgress(p: RouteGuide.Progress, units: Units) = PanelCard(Modifier.testTag("route-progress")) {
    Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Filled.Route, contentDescription = null, Modifier.size(16.dp), tint = ROUTE)
        Text(p.route.name, style = MaterialTheme.typography.labelLarge, maxLines = 1, overflow = TextOverflow.Ellipsis)
    }
    if (p.isOff) Row(Modifier.testTag("route-off"), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(Icons.Filled.Warning, contentDescription = null, tint = MaterialTheme.colorScheme.error)
        Text("Off route" + (p.offBy?.takeIf { it.isFinite() }?.let { ": ${units.nearby(it)} away" } ?: ""), color = MaterialTheme.colorScheme.error, fontWeight = FontWeight.SemiBold)
    }
    val (done, left) = p.done to p.left
    if (done == null || left == null) {
        Text(p.toJoin?.takeIf { it.isFinite() }?.let { "The route is ${units.distance(it)} away" } ?: "Waiting for GPS…", color = MaterialTheme.colorScheme.onSurfaceVariant)
        return@PanelCard
    }
    val (turn, to) = p.nextTurn to p.toTurn
    if (turn != null && to != null) Row(Modifier.testTag("route-turn"), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
        Icon(turn.arrow, contentDescription = null)
        Text("${turn.text} in ${units.nearby(to)}", fontWeight = FontWeight.SemiBold)
    }
    StatGrid(listOf(
        Figure(units.distance(left), "To go"), Figure(units.distance(done), "Done"),
        Figure(p.finishAt?.let { DateFormat.getTimeInstance(DateFormat.SHORT).format(Date(it)) } ?: "–", "Finish"),
    ), columns = 3)
}

/** Its words are the server's; `way` chooses only the arrow. */
private val RouteTurn.arrow: ImageVector get() = when (way) {
    "left" -> Icons.Filled.TurnLeft
    "right" -> Icons.Filled.TurnRight
    "sharp_left" -> Icons.Filled.TurnSharpLeft
    "sharp_right" -> Icons.Filled.TurnSharpRight
    "around" -> Icons.Filled.UTurnLeft
    else -> Icons.Filled.Directions
}

/** The shape of a route in a square, with north at the top. */
@Composable
internal fun RouteOutline(points: List<List<Double>>, modifier: Modifier) = Canvas(modifier) {
    val pts = points.filter { it.size >= 2 }
    if (pts.size < 2) return@Canvas
    val (south, north) = pts.minOf { it[0] } to pts.maxOf { it[0] }
    val (west, east) = pts.minOf { it[1] } to pts.maxOf { it[1] }
    val k = cos(Math.toRadians((south + north) / 2))
    val (w, h) = maxOf((east - west) * k, 1e-9) to maxOf(north - south, 1e-9)
    val scale = minOf(size.width / w, size.height / h)
    val (dx, dy) = (size.width - w * scale) / 2 to (size.height - h * scale) / 2
    val path = Path()
    pts.forEachIndexed { i, p ->
        val x = (dx + (p[1] - west) * k * scale).toFloat()
        val y = (dy + (north - p[0]) * scale).toFloat()
        if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
    }
    drawPath(path, ROUTE, style = Stroke(2.dp.toPx(), cap = StrokeCap.Round, join = StrokeJoin.Round))
}

/** Off the route, back on it, and before a turn: the phone vibrates with the app open, else a notification, which the next one replaces. */
internal object RouteAlerts {
    private const val CHANNEL = "route"
    private const val TURN = 2
    private const val OFF = 3

    fun turn(context: Context, event: TurnAlarm.Event, units: Units) =
        say(context, TURN, event.words, "In ${units.nearby(event.metres)}.")

    fun alarm(context: Context, event: OffRouteAlarm.Event, route: FollowRoute, units: Units, offBy: Double?) = when (event) {
        OffRouteAlarm.Event.Off -> say(context, OFF, "Off route", "You are ${offBy?.let { units.nearby(it) + " " }.orEmpty()}off ${route.name}.")
        OffRouteAlarm.Event.Back -> say(context, OFF, "Back on route", "You are back on ${route.name}.")
    }

    /** The recording ended: they mean nothing now. */
    fun clear(context: Context) {
        context.getSystemService(NotificationManager::class.java)?.apply { cancel(TURN); cancel(OFF) }
    }

    private fun say(context: Context, id: Int, title: String, text: String) {
        if (MainActivity.inFront) {
            @Suppress("DEPRECATION") val vibrator = context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
            vibrator?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 200, 120, 200), -1))
            return
        }
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        manager.createNotificationChannel(NotificationChannel(CHANNEL, "Route alerts", NotificationManager.IMPORTANCE_HIGH).apply {
            description = "The next turn of the route that you follow, and when you leave the route"
            enableVibration(true)
        })
        @SuppressLint("NotificationPermission")                         // without it nothing shows, and the recording continues
        fun show() = manager.notify(id, NotificationCompat.Builder(context, CHANNEL)
            .setSmallIcon(R.drawable.ic_recording).setContentTitle(title).setContentText(text)
            .setCategory(NotificationCompat.CATEGORY_NAVIGATION).setPriority(NotificationCompat.PRIORITY_HIGH).setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(context, 0, Intent(context, MainActivity::class.java).putExtra(MainActivity.TAB, Tab.Record.name).setAction("tab.Record"),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            .build())
        show()
    }
}
