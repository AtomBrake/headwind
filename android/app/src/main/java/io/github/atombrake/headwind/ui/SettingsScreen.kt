package io.github.atombrake.headwind.ui

import android.content.Intent
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.ExperimentalMaterial3Api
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
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.LogExport
import io.github.atombrake.headwind.core.NoticeStore

/** The iPhone's Settings (ios/Headwind/Settings/SettingsView.swift), so far its Server, Friends and About parts. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SettingsScreen(notices: NoticeStore) {
    val session = LocalSession.current
    val context = LocalContext.current
    var confirmUnpair by remember { mutableStateOf(false) }
    var friendPage by rememberSaveable { mutableStateOf<String?>(null) }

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
