package io.github.atombrake.headwind.ui

import android.content.Intent
import android.os.Bundle
import android.graphics.Color.TRANSPARENT
import androidx.activity.ComponentActivity
import androidx.activity.SystemBarStyle
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.compose.foundation.background
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.statusBarsPadding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.ListAlt
import androidx.compose.material.icons.filled.FiberManualRecord
import androidx.compose.material.icons.filled.Settings
import androidx.compose.material.icons.filled.Today
import androidx.compose.material.icons.filled.BarChart
import androidx.compose.material.icons.filled.CalendarMonth
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.BadgedBox
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.LocalContentColor
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.saveable.rememberSaveableStateHolder
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.semantics.stateDescription
import androidx.compose.ui.unit.dp
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import androidx.lifecycle.compose.LifecycleResumeEffect
import androidx.lifecycle.viewmodel.compose.viewModel
import io.github.atombrake.headwind.HeadwindApplication
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.NoticeStore
import io.github.atombrake.headwind.core.PairLink
import io.github.atombrake.headwind.core.RecordingStarter
import io.github.atombrake.headwind.core.Session
import io.github.atombrake.headwind.core.Sport
import kotlinx.coroutines.launch

class MainActivity : ComponentActivity() {
    private val session: Session get() = (application as HeadwindApplication).session

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        enableEdgeToEdge()
        if (savedInstanceState == null) handle(intent)
        StartRecordingActivity.offer(this, (application as HeadwindApplication).recorder.sport)
        setContent {
            val appearance = (application as HeadwindApplication).appearance.chosen
            val dark = appearance.isDark(isSystemInDarkTheme())
            // The icons of the status bar and of the navigation bar, which else follow the phone and not the choice
            LaunchedEffect(dark) { enableEdgeToEdge(SystemBarStyle.auto(TRANSPARENT, TRANSPARENT) { dark }, SystemBarStyle.auto(LIGHT_SCRIM, DARK_SCRIM) { dark }) }
            HeadwindTheme(appearance) {
                CompositionLocalProvider(LocalSession provides session, LocalDiary provides (application as HeadwindApplication).diary) {
                    Surface(modifier = Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) { Root() }
                }
            }
        }
    }

    override fun onStart() {
        super.onStart()
        inFront = true
        if (!turning) AppLog.sync.info("The app is in front")
        turning = false
    }

    override fun onStop() {
        super.onStop()
        inFront = false
        turning = isChangingConfigurations
        if (!turning) AppLog.sync.info("The app is in the background")
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handle(intent)
    }

    /** A headwind://pair or headwind://friend link opened from outside the app waits for the user, since any web page or message can open one. */
    private fun handle(intent: Intent?) {
        intent?.getStringExtra(TAB)?.let { tab -> openTab = Tab.entries.firstOrNull { it.name == tab }; if (openTab == Tab.Overview) section = TrainingSection.Overview }
        val data = intent?.data ?: return
        // Reopened from Recents, or recreated after the process was stopped, the activity gets the link it was first opened with again.
        if (intent.flags and Intent.FLAG_ACTIVITY_LAUNCHED_FROM_HISTORY != 0) return
        if (data.scheme.equals("headwind", ignoreCase = true)) session.offer(data.toString())
    }

    companion object {
        /** Behind the buttons of the navigation bar: the colours that enableEdgeToEdge has by itself. */
        private val LIGHT_SCRIM = android.graphics.Color.argb(0xE6, 0xFF, 0xFF, 0xFF)
        private val DARK_SCRIM = android.graphics.Color.argb(0x80, 0x1B, 0x1B, 0x1B)

        /** The extra of a widget's tap: the name of the tab to show. */
        const val TAB = "tab"

        /** The tab that a widget asked for, until MainTabs has it. */
        internal var openTab by mutableStateOf<Tab?>(null)

        /** The Training tab also has the Overview: which of the two shows. */
        internal var section by mutableStateOf(TrainingSection.Training)

        /** The sport that a shortcut or the Quick Settings tile asked for, until the app is on the screen. */
        internal var startSport by mutableStateOf<Sport?>(null)

        /** That start needs the location: the Record screen asks for it. */
        internal var askToStart by mutableStateOf(false)

        /** Route alerts vibrate then, and are notifications if not. */
        internal var inFront = false
            private set

        /** The screen turned, or another setting changed: Android makes the activity again, and the app never left the front. */
        private var turning = false
    }
}

@Composable
private fun Root() {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var switching by remember { mutableStateOf(false) }
    var switchError by remember { mutableStateOf<AppError?>(null) }
    var moveError by remember { mutableStateOf<AppError?>(null) }
    /** An address that didn't answer: asked about again when the app is next opened. */
    var moveFailed by rememberSaveable { mutableStateOf<String?>(null) }

    val app = LocalContext.current.applicationContext as HeadwindApplication
    // The diary of the paired server; what waits for another one stays until the phone is paired with it again
    val diary = LocalDiary.current
    LaunchedEffect(session.pairing?.server) {
        diary.use(session.pairing?.server)
        app.routes.use(session.pairing?.server)
        if (app.training.use(session.pairing?.server)) app.workouts.choose(null)
    }
    ForWidgets()

    StartedFromOutside()
    // Unpaired during a recording (the token was revoked): Pause and Finish stay within reach, and the recording waits on the phone
    if (session.pairing != null) MainTabs() else if (app.recorder.isRecording) RecordTab() else PairingScreen()

    WaitingToBeAllowed()

    // Paired already: a pairing link would replace the server, so ask. Unpaired, PairingScreen asks instead.
    val link = session.pendingLink
    if (session.pairing != null && link != null) {
        val current = session.pairing?.host ?: "a server"
        val new = runCatching { PairLink.offer(link).host }.getOrNull()
        val foods = session.pairing?.let { diary.waitingCount(it.server) } ?: 0
        val recordings = session.pairing?.let { app.rides.waitingCount(it.server) } ?: 0
        val stay = (if (recordings == 0) "" else " $recordings recording${if (recordings == 1) "" else "s"} not yet uploaded will wait for $current.") + if (foods == 0) "" else " $foods food diary change${if (foods == 1) "" else "s"} not yet sent will wait for $current."
        AlertDialog(
            onDismissRequest = { session.pendingLink = null },
            title = { Text("Pair with a different server?") },
            text = {
                Text(
                    if (new == null) "This phone is paired with $current. If you open this code, it replaces that pairing.$stay"
                    else "This phone is paired with $current. If you open this code, the phone changes to $new.$stay"
                )
            },
            confirmButton = {
                TextButton(onClick = {
                    session.pendingLink = null
                    app.run {
                        switching = true
                        // The new server is checked first, so a stale or mistyped link leaves the working pairing alone.
                        try { session.pair(link) } catch (e: AppError) { switchError = e } finally { switching = false }
                    }
                }) { Text("Pair", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { session.pendingLink = null }) { Text("Cancel") } },
        )
    }
    switchError?.let { error ->
        AlertDialog(
            onDismissRequest = { switchError = null },
            title = { Text("Could not pair with the new server") },
            text = { Text("${error.message}\n\nThis phone is still paired with ${session.pairing?.host ?: "its server"}.") },
            confirmButton = { TextButton(onClick = { switchError = null }) { Text("OK") } },
        )
    }
    val moved = session.movedServer
    if (moved != null && moved.server != moveFailed && link == null && !switching && moveError == null) AlertDialog(
        onDismissRequest = {},                              // a tap beside it is no answer
        title = { Text("Your Headwind has a new address") },
        text = { Text("Your Headwind now uses the address ${moved.host}, but this phone uses ${session.pairing?.host}. If you move, this phone keeps its pairing and its recordings.") },
        confirmButton = {
            TextButton(onClick = {
                val old = session.pairing?.server
                scope.launch {
                    switching = true
                    // The pairing moves only once the new address answers with this phone's token; what waits follows it there.
                    try {
                        session.pair(moved)
                        if (old != null) {
                            diary.serverMoved(old, moved.server)
                            app.rides.serverMoved(old, moved.server)
                            app.videos.serverMoved(old, moved.server)
                            app.routes.moved(moved.server)
                            app.training.moved(moved.server)
                        }
                    } catch (e: AppError) {
                        moveError = e
                        moveFailed = moved.server
                    } finally {
                        switching = false
                    }
                }
            }) { Text("Move") }
        },
        dismissButton = { TextButton(onClick = { session.declineMove() }) { Text("Not now") } },
    )
    moveError?.let { error ->
        AlertDialog(
            onDismissRequest = { moveError = null },
            title = { Text("Could not connect to the new address") },
            text = { Text("${error.message}\n\nThis phone still uses ${session.pairing?.host ?: "the old address"}. It asks you again when you next open the app.") },
            confirmButton = { TextButton(onClick = { moveError = null }) { Text("OK") } },
        )
    }
    if (switching) {
        Box(Modifier.fillMaxSize(), contentAlignment = Alignment.Center) {
            Surface(shape = RoundedCornerShape(16.dp), tonalElevation = 6.dp) {
                Row(Modifier.padding(20.dp), horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
                    CircularProgressIndicator()
                    Text("Checking the new server…")
                }
            }
        }
    }
}

/** A shortcut or the Quick Settings tile: once the app is on the screen, because Android gives the position to a recording only then. */
@Composable
private fun StartedFromOutside() {
    val app = LocalContext.current.applicationContext as HeadwindApplication
    val sport = MainActivity.startSport ?: return
    LifecycleResumeEffect(sport) {
        MainActivity.startSport = null
        val outcome = app.starter.start(sport)
        MainActivity.askToStart = outcome == RecordingStarter.Outcome.NeedsLocation
        if (outcome != RecordingStarter.Outcome.NotPaired) MainActivity.openTab = Tab.Record
        onPauseOrDispose {}
    }
}

/** What the app loads goes to the Home Screen widgets too, with the food that still waits to be sent. */
@Composable
private fun ForWidgets() {
    val session = LocalSession.current
    val diary = LocalDiary.current
    val context = LocalContext.current.applicationContext
    val widgets = (context as HeadwindApplication).widgets
    LaunchedEffect(session.pairing, session.info) {
        if (session.pairing == null) widgets.clear()
        WidgetWork.redraw(context)
    }
    LaunchedEffect(diary) {
        snapshotFlow { Triple(diary.today, diary.todayAt, diary.waitingCount > 0) }.collect { (today, at, waiting) ->
            if (widgets.fromDiary(today, at, waiting)) WidgetWork.redraw(context)
        }
    }
}

internal enum class Tab(val label: String) { Today("Today"), Record("Record"), Activities("Activities"), Overview("Overview"), Settings("Settings") }

@Composable
private fun MainTabs() {
    val session = LocalSession.current
    var tab by rememberSaveable { mutableStateOf(Tab.Activities) }
    MainActivity.openTab?.let { asked -> LaunchedEffect(asked) { tab = asked; MainActivity.openTab = null } }
    val scope = rememberCoroutineScope()
    val app = LocalContext.current.applicationContext as HeadwindApplication
    val diary = LocalDiary.current
    val notices = remember { NoticeStore(session) }
    LaunchedEffect(session.pairing) {                       // and another server's notices aren't this one's
        notices.forget()
        notices.load()
    }
    LifecycleResumeEffect(Unit) {
        // Each time the app comes to the front, so a change in the server's Settings shows without restarting the app.
        val job = scope.launch {
            launch { notices.load() }
            session.refreshInfo()
            app.upload()                                    // what did not get to the server
            launch { app.training.load() }
            diary.refresh()                                 // after /ping, which says if food can be sent
        }
        onPauseOrDispose { job.cancel() }
    }

    OfferedFriend()
    Scaffold(
        bottomBar = {
            NavigationBar {
                NavigationBarItem(
                    selected = tab == Tab.Today, onClick = { tab = Tab.Today },
                    // Said here, as the bar hides an icon's own words from TalkBack when it has a label.
                    modifier = Modifier.semantics { if (notices.count > 0) stateDescription = "${notices.count} waiting" },
                    icon = {
                        BadgedBox(badge = { if (notices.count > 0) Badge(Modifier.testTag("notices-badge")) { Text("${notices.count}") } }) {
                            Icon(Icons.Filled.Today, contentDescription = null)
                        }
                    },
                    label = { Text(Tab.Today.label) },
                )
                NavigationBarItem(
                    selected = tab == Tab.Record, onClick = { tab = Tab.Record },
                    // Red while it records, on any tab
                    icon = { Icon(Icons.Filled.FiberManualRecord, contentDescription = null, tint = if (app.recorder.isRecording) BAD else LocalContentColor.current) },
                    label = { Text(Tab.Record.label) },
                )
                NavigationBarItem(
                    selected = tab == Tab.Activities, onClick = { tab = Tab.Activities },
                    icon = { Icon(Icons.AutoMirrored.Filled.ListAlt, contentDescription = null) }, label = { Text(Tab.Activities.label) },
                )
                NavigationBarItem(
                    selected = tab == Tab.Overview, onClick = { tab = Tab.Overview },
                    // With Training on the server, the tab has both (TrainingTab)
                    icon = { Icon(if (session.info?.hasTraining == true) Icons.Filled.CalendarMonth else Icons.Filled.BarChart, contentDescription = null) },
                    label = { Text(if (session.info?.hasTraining == true) TrainingSection.Training.label else Tab.Overview.label) },
                )
                NavigationBarItem(
                    selected = tab == Tab.Settings, onClick = { tab = Tab.Settings },
                    icon = { Icon(Icons.Filled.Settings, contentDescription = null) }, label = { Text(Tab.Settings.label) },
                )
            }
        },
        contentWindowInsets = androidx.compose.foundation.layout.WindowInsets(0),
    ) { padding ->
        Column(Modifier.padding(padding)) {
            if (session.serverTooOld) {
                // A server from before every activity was at /api/v1/activities/<id>: the lists can't work with it.
                Row(
                    Modifier.statusBarsPadding().padding(horizontal = 16.dp, vertical = 8.dp).fillMaxWidth()
                        .background(Color(0x40FFC107), RoundedCornerShape(10.dp)).padding(12.dp).testTag("server-too-old"),
                    horizontalArrangement = Arrangement.spacedBy(8.dp),
                ) {
                    Icon(Icons.Filled.Warning, contentDescription = null)
                    Text(AppError.serverTooOld.message, style = MaterialTheme.typography.bodySmall)
                }
            }
            // Paired with another server, the tab starts afresh: nothing the old one sent stays, nor a filter or an activity opened from it.
            // Not Record, which can have a recording under way
            if (tab == Tab.Record) RecordTab()
            else key(session.pairing) {
                when (tab) {
                    Tab.Record -> {}
                    Tab.Today -> TodayTab(notices)
                    Tab.Activities -> ActivitiesScreen()
                    Tab.Overview -> TrainingTab()
                    Tab.Settings -> SettingsScreen(notices)
                }
            }
        }
    }
}

/** A friend's code opened from the camera or a message, over whatever is on the screen. With Friends switched off on the server there's
 * nothing to add them to, so it isn't shown. */
@Composable
private fun OfferedFriend() {
    val session = LocalSession.current
    val code = session.pendingFriendCode ?: return
    if (!session.isOn(Feature.Friends)) return
    val close = { session.pendingFriendCode = null }
    Dialog(onDismissRequest = close, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize(), color = MaterialTheme.colorScheme.background) {
            key(code) { AddFriendScreen(initialCode = code, onBack = close) }
        }
    }
}

@Composable
private fun TodayTab(notices: NoticeStore) {
    var showingWeight by rememberSaveable { mutableStateOf(false) }
    var showingNotices by rememberSaveable { mutableStateOf(false) }
    val food = viewModel<FoodNav>()
    val holder = rememberSaveableStateHolder()              // Back finds Today at the same place
    if (showingWeight) WeightTrendScreen(onBack = { showingWeight = false })
    else if (showingNotices) NoticesScreen(notices, onBack = { showingNotices = false })
    else if (food.steps.isNotEmpty()) FoodScreens(food)
    else holder.SaveableStateProvider("today") { TodayScreen(notices, food, onWeight = { showingWeight = true }, onNotices = { showingNotices = true }) }
}
