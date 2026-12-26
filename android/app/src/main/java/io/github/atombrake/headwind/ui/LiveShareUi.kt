package io.github.atombrake.headwind.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.heightIn
import androidx.compose.foundation.selection.toggleable
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Route
import androidx.compose.material.icons.filled.Sensors
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.LiveRecipients
import io.github.atombrake.headwind.core.LiveShareController
import io.github.atombrake.headwind.core.NoticeDestination
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.Sport
import java.text.DateFormat
import java.util.Date

/**
 * The live tracking link on the Record screen (ios/Headwind/Record/LiveShareViews.swift): the one that runs, or that of a finished recording until
 * it ends, else the switch for one. With Live tracking off on the server there is no switch, and a link that ran already ends on its own.
 */
@Composable
internal fun LiveShare(recorder: RideRecorder) {
    val app = headwindApp()
    val live = app.live
    val link = everySecond { live.current }
    val id = recorder.recordingId?.toString()
    if (link != null && (!recorder.isRecording || link.recording == id)) LiveLinkCard(link, recorder)
    val session = LocalSession.current
    if (!recorder.sport.usesGps || !session.isOn(Feature.Live) || live.isSharing(recorder.recordingId) || (recorder.recovered != null && !recorder.isRecording)) return
    val paired = session.pairing != null
    val on = if (recorder.isRecording) live.busy else live.wanted
    PanelCard {
        SwitchRow("Share live location", Icons.Filled.Sensors, on, paired && !live.busy, "share-live") { want ->
            if (!recorder.isRecording) live.wanted = want else if (want) app.run { live.start(recorder) }
        }
        when {
            !paired -> Small("First pair the phone with a server.")
            live.busy -> Small("Making the link…")
            on -> Small("You get a link to send. Each person with the link can see where you are.")
        }
        if (on && paired) ShowRouteSwitch(recorder)
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun LiveLinkCard(link: LiveShareController.Link, recorder: RideRecorder) {
    val context = LocalContext.current
    val app = headwindApp()
    val live = app.live
    var copied by remember(link.url) { mutableStateOf(false) }
    PanelCard(Modifier.testTag("live-link")) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
            Icon(Icons.Filled.Sensors, contentDescription = null, tint = if (link.ended) MaterialTheme.colorScheme.onSurface else LocalStatus.current.good)
            Text(if (link.ended) "Live link" else "Sharing live location", fontWeight = FontWeight.SemiBold)
        }
        Small(if (link.ended) "Your recording has ended. Each person with the link can see it until ${DateFormat.getTimeInstance(DateFormat.SHORT).format(Date(link.expiresAt))}."
            else "Each person with the link can see where you are, until one hour after you finish.")
        if (!link.ended && recorder.isRecording) ShowRouteSwitch(recorder)
        if (link.routeMissing && !link.ended) Small("The link does not show your route, because the route is not on your server now.", "live-link-route-missing", bad = true)
        link.recipients?.let { all -> LiveRecipients.summary(all)?.let { Small(it, "live-link-recipients", bad = all.all { r -> r.isFailed }) } }
        FlowRow(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { sendLiveLink(context, link) }) { Text("Send") }
            OutlinedButton(onClick = {
                context.getSystemService(ClipboardManager::class.java)?.setPrimaryClip(ClipData.newPlainText("Live link", link.url))
                copied = true
            }) { Text(if (copied) "Copied" else "Copy") }
            TextButton(onClick = { app.run { live.stop(recorder) } }, Modifier.testTag("stop-sharing"), enabled = !live.busy) {
                Text("Stop sharing", color = MaterialTheme.colorScheme.error)
            }
        }
    }
}

/** "Show my route": off at the start, so that a link shows where the athlete is and not where they go. */
@Composable
private fun ShowRouteSwitch(recorder: RideRecorder) {
    val app = headwindApp()
    if ((if (recorder.isRecording) app.guide.route else app.routes.chosen) == null) return
    SwitchRow("Show my route", Icons.Filled.Route, app.live.showRoute, !app.live.busy, "show-route") { on -> app.run { app.live.setShowRoute(on, recorder) } }
}

/** A new link that no contact gets goes to the share sheet, and what went wrong is said. */
@Composable
internal fun LiveShareDialogs() {
    val context = LocalContext.current
    val session = LocalSession.current
    val app = headwindApp()
    val live = app.live
    live.outgoing?.let { link ->
        LaunchedEffect(link.url) {
            live.outgoing = null
            sendLiveLink(context, link)
        }
    }
    live.problem?.let { problem ->
        val page = session.pairing?.server?.let { server -> problem.settings?.let { NoticeDestination.page(it, external = false, server) } }
        AlertDialog(
            onDismissRequest = { live.problem = null },
            title = { Text("Live link") },
            text = { Text(problem.message + if (app.recorder.isRecording && page != null) "\n\nThe recording continues without the link." else "") },
            confirmButton = { TextButton(onClick = { live.problem = null }) { Text("OK") } },
            dismissButton = page?.let { { TextButton(onClick = { live.problem = null; openWeb(context, it) }) { Text("Open Settings on the server") } } },
        )
    }
}

private fun sendLiveLink(context: Context, link: LiveShareController.Link) {
    val what = Sport.stored(link.sport).title.lowercase()
    sendText(context, "Follow my $what live: ${link.url}", "Follow my $what live")
}

@Composable
internal fun SwitchRow(label: String, icon: ImageVector?, on: Boolean, enabled: Boolean = true, tag: String, modifier: Modifier = Modifier, onChange: (Boolean) -> Unit) = Row(
    modifier.fillMaxWidth().heightIn(min = 44.dp).toggleable(on, enabled = enabled, role = Role.Switch, onValueChange = onChange).testTag(tag),
    horizontalArrangement = Arrangement.spacedBy(10.dp), verticalAlignment = Alignment.CenterVertically,
) {
    icon?.let { Icon(it, contentDescription = null) }
    Text(label, Modifier.weight(1f))
    Switch(checked = on, onCheckedChange = null, enabled = enabled)
}

@Composable
internal fun Small(text: String, tag: String? = null, bad: Boolean = false, modifier: Modifier = Modifier) = Text(
    text, if (tag == null) modifier else modifier.testTag(tag), style = MaterialTheme.typography.bodySmall,
    color = if (bad) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurfaceVariant,
)
