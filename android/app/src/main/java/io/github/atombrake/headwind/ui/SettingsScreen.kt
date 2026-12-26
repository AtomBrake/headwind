package io.github.atombrake.headwind.ui

import android.content.Intent
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.ListItem
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import io.github.atombrake.headwind.BuildConfig
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.Appearance
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.LogExport
import io.github.atombrake.headwind.core.NoticeStore
import io.github.atombrake.headwind.core.OffRouteAlarm

/** The iPhone's Settings (ios/Headwind/Settings/SettingsView.swift), so far its Server, Friends and About parts. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(notices: NoticeStore) {
    val session = LocalSession.current
    val context = LocalContext.current
    var confirmUnpair by remember { mutableStateOf(false) }
    var friendPage by rememberSaveable { mutableStateOf<String?>(null) }

    var contacts by rememberSaveable { mutableStateOf(false) }
    if (contacts) return ContactsScreen(onBack = { contacts = false })
    if (session.isOn(Feature.Friends)) when (friendPage) {
        "share" -> return ShareWithFriendScreen(onBack = { friendPage = null })
        "add" -> return AddFriendScreen(onBack = { friendPage = null })
    }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Settings") })
        Column(Modifier.verticalScroll(rememberScrollState())) {
            SectionTitle("Server")
            ListItem(headlineContent = { Text("Address") }, supportingContent = { Text(session.pairing?.server ?: "–") })
            ListItem(headlineContent = { Text("Athlete") }, supportingContent = { Text(session.info?.rider ?: "–") })
            ListItem(headlineContent = { Text("Units") }, supportingContent = { Text(if (session.units.metric) "Metric" else "Imperial") })
            session.pairing?.server?.let { server ->
                TextButton(onClick = { context.startActivity(Intent(Intent.ACTION_VIEW, server.toUri())) }, Modifier.padding(horizontal = 8.dp)) {
                    Text("Open Headwind in the browser")
                }
            }
            notices.list?.update?.let { UpdateRow(it, notices) }
            HorizontalDivider(Modifier.padding(vertical = 8.dp))
            AppearanceSection()
            if (session.isOn(Feature.Live)) {
                HorizontalDivider(Modifier.padding(vertical = 8.dp))
                LiveSection(onContacts = { contacts = true })
            }
            if (session.info?.canFollowRoutes == true) {
                HorizontalDivider(Modifier.padding(vertical = 8.dp))
                RoutesSection()
            }
            if (session.info?.canSuggestPhotos == true) {
                HorizontalDivider(Modifier.padding(vertical = 8.dp))
                PhotoSuggestionsSection()
            }
            if (session.isOn(Feature.Friends)) {
                HorizontalDivider(Modifier.padding(vertical = 8.dp))
                SectionTitle("Friends")
                TextButton(onClick = { friendPage = "share" }, Modifier.padding(horizontal = 8.dp)) { Text("Share with a friend") }
                TextButton(onClick = { friendPage = "add" }, Modifier.padding(horizontal = 8.dp)) { Text("Add a friend") }
                Text(
                    "Friends who have their own Headwind can see the activities of each other. Make a code for each friend and select what they see. To follow a friend, scan their code.",
                    style = MaterialTheme.typography.bodySmall,
                    color = MaterialTheme.colorScheme.onSurfaceVariant,
                    modifier = Modifier.padding(horizontal = 16.dp),
                )
            }
            HorizontalDivider(Modifier.padding(vertical = 8.dp))
            TextButton(onClick = { confirmUnpair = true }, Modifier.padding(horizontal = 8.dp)) {
                Text("Unpair this phone", color = MaterialTheme.colorScheme.error)
            }
            Text(
                "If you unpair, the phone deletes its token. To make sure that no person can use the token, also revoke it on your server, in Settings → Phones.",
                style = MaterialTheme.typography.bodySmall,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                modifier = Modifier.padding(horizontal = 16.dp),
            )
            HorizontalDivider(Modifier.padding(vertical = 8.dp))
            LogsSection()
            HorizontalDivider(Modifier.padding(vertical = 8.dp))
            ListItem(
                headlineContent = { Text("App version") },
                supportingContent = { Text("${BuildConfig.VERSION_NAME} (${BuildConfig.VERSION_CODE})") },
            )
        }
    }

    if (confirmUnpair) {
        AlertDialog(
            onDismissRequest = { confirmUnpair = false },
            title = { Text("Unpair this phone?") },
            confirmButton = {
                TextButton(onClick = { confirmUnpair = false; session.unpair() }) {
                    Text("Unpair", color = MaterialTheme.colorScheme.error)
                }
            },
            dismissButton = { TextButton(onClick = { confirmUnpair = false }) { Text("Cancel") } },
        )
    }
}

@Composable
private fun AppearanceSection() {
    val appearance = headwindApp().appearance
    SectionTitle("Appearance")
    Column(Modifier.padding(horizontal = 16.dp).testTag("settings-appearance"), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Segmented(Appearance.entries.map { it.key to it.label }, appearance.chosen.key) { appearance.choose(Appearance.of(it)) }
        Small("Auto uses the light or dark setting of your phone.")
    }
}

@Composable
private fun LiveSection(onContacts: () -> Unit) {
    val live = headwindApp().live
    SectionTitle("Live tracking link")
    SwitchRow("Share live location", null, live.byDefault, tag = "settings-share-live", modifier = Modifier.padding(horizontal = 16.dp), onChange = live::setDefault)
    TextButton(onClick = onContacts, Modifier.padding(horizontal = 8.dp).testTag("settings-live-contacts")) { Text("Contacts to email it to") }
    Small("Each recording with GPS starts with a link. Your server emails it to the contacts that you select here. You can also send it to other people. It opens in any browser, with no account. " +
        "It shows where you are, your track and your figures, but not the first 300 m. Each person with the link can see where you are, until one hour after you finish. " +
        "You can set it to on or off for one recording on the Record screen. Your server needs an https outside address (Settings → Address and login on the web).",
        modifier = Modifier.padding(horizontal = 16.dp))
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun RoutesSection() {
    val routes = headwindApp().routes
    val units = LocalSession.current.units
    SectionTitle("Following a route")
    val padding = Modifier.padding(horizontal = 16.dp)
    SwitchRow("Turn alerts", null, routes.turnAlerts, tag = "settings-turn-alerts", modifier = padding, onChange = routes::switchTurnAlerts)
    SwitchRow("Off-route alerts", null, routes.alerts, tag = "settings-route-alerts", modifier = padding, onChange = routes::switchAlerts)
    Text("Off route at", padding)
    FlowRow(padding, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OffRouteAlarm.CHOICES.forEach { m ->
            FilterChip(selected = m == routes.offMetres, onClick = { routes.alertAt(m) }, enabled = routes.alerts, label = { Text(units.elevation(m.toDouble())) }, modifier = Modifier.testTag("settings-route-off-$m"))
        }
    }
    Small("On the Record screen, select one of the routes saved on your server. The map then shows the route, the next turn, the distance to go and the estimated finish time. " +
        "You get an alert before each turn. Headwind finds the turns from the bends of the route, thus it does not know the names of the roads. " +
        "If you are farther than this distance from the route for some seconds, you get an alert. The phone sends a notification, or vibrates if the app is open. You get a second alert when you are back on the route.",
        modifier = padding)
}

/** Settings → Export logs: the app's log as a text file for the share sheet (core/AppLog.kt). */
@Composable
private fun LogsSection() {
    val context = LocalContext.current
    var problem by remember { mutableStateOf<String?>(null) }
    SectionTitle("Logs")
    TextButton(
        onClick = {
            problem = null
            try {
                AppLog.file?.let { sendDocument(context, LogExport.write(it, context.cacheDir.resolve("shared-logs")), "text/plain") }
            } catch (e: AppError) {
                problem = e.message
            }
        },
        modifier = Modifier.padding(horizontal = 8.dp).testTag("settings-export-logs"),
    ) { Text("Export logs") }
    problem?.let { Text(it, Modifier.padding(horizontal = 16.dp), color = MaterialTheme.colorScheme.error, style = MaterialTheme.typography.bodySmall) }
    Text(
        "The log shows what the app did and the cause of each failure. Use it to find a problem. It contains no tokens, links, friend codes, positions, health figures or server address.",
        style = MaterialTheme.typography.bodySmall,
        color = MaterialTheme.colorScheme.onSurfaceVariant,
        modifier = Modifier.padding(horizontal = 16.dp),
    )
}

@Composable
fun SectionTitle(text: String) {
    Text(
        text,
        style = MaterialTheme.typography.labelLarge,
        color = MaterialTheme.colorScheme.primary,
        modifier = Modifier.padding(start = 16.dp, top = 16.dp, bottom = 4.dp),
    )
}
