package io.github.atombrake.headwind.ui

import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Context
import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Card
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.NoticeDestination
import io.github.atombrake.headwind.core.ShareInfo
import io.github.atombrake.headwind.core.ShareWords
import io.github.atombrake.headwind.core.SharedLink
import io.github.atombrake.headwind.core.SharedLinkMade
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import kotlinx.serialization.Serializable
import java.io.File
import java.io.IOException

@Serializable private class SwitchedOff

/**
 * Share, for one of your own activities (kind "activity") or saved routes ("route"), as the web's dialog and the iPhone's sheet: make a link anyone can open to the way it went, send or
 * switch off the ones there are, or send the GPX file itself. Opening it makes nothing: a link is only made by Make a link, below the words
 * that say who can open it and what they'll see.
 */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
fun ShareTrackScreen(kind: String, activityId: String, onBack: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val path = ShareWords.path(kind, activityId)
    var info by remember(activityId) { mutableStateOf<ShareInfo?>(null) }
    var error by remember(activityId) { mutableStateOf<AppError?>(null) }
    var name by rememberSaveable(activityId) { mutableStateOf("") }
    var days by rememberSaveable(activityId) { mutableStateOf<Int?>(null) }
    var busy by remember { mutableStateOf(false) }
    var problem by remember { mutableStateOf<String?>(null) }
    var ending by remember { mutableStateOf<SharedLink?>(null) }

    suspend fun load() {
        try {
            val first = info == null
            info = session.load<ShareInfo>(path).also { if (first && name.isEmpty()) name = it.name.orEmpty() }
            error = null
        } catch (e: AppError) {
            error = e
        }
    }

    /** One thing at a time; on a failure, what went wrong, and the list again: the reply may have been lost with the work done. */
    fun attempt(failed: (AppError) -> String = { it.message }, work: suspend () -> Unit) {
        if (busy) return
        busy = true
        problem = null
        scope.launch {
            try {
                work()
            } catch (e: AppError) {
                problem = failed(e)
                load()
            } finally {
                busy = false
            }
        }
    }

    fun make() = attempt {
        val made = session.call { it.post<SharedLinkMade>(path, ShareWords.request(name, days)) }
        info = info?.copy(links = made.links)
        made.link.url?.let { sendText(context, it, made.link.name) }
    }

    fun switchOff(link: SharedLink) = attempt({ "“${link.name}” possibly still works: ${it.message}" }) {
        session.call { it.delete<SwitchedOff>("shares/${link.id}") }
        info = info?.let { i -> i.copy(links = i.links.filter { it.id != link.id }) }
    }

    fun sendFile() = attempt {
        val gpx = session.call { it.data("$path/route.gpx", mapOf("name" to name)) }
        val file = withContext(Dispatchers.IO) { keep(context, gpx, ShareWords.filename(name)) }
        sendDocument(context, file, "application/gpx+xml")
    }

    fun web(page: String?) {
        val server = session.pairing?.server ?: return
        page?.let { NoticeDestination.page(it, external = false, server) }?.let { openWeb(context, it) }
    }

    // As it opens, and on coming back from the browser with an outside address or a privacy zone set there
    LifecycleResumeEffect(activityId) {
        val job = scope.launch { load() }
        onPauseOrDispose { job.cancel() }
    }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(if (kind == "route") "Share this route" else "Share the way this went") }, navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
        val i = info
        val failure = error
        if (i == null) {
            CenterMessage {
                if (failure == null) CircularProgressIndicator() else {
                    Text(failure.message)
                    Button(onClick = { scope.launch { load() } }) { Text("Try again") }
                }
            }
            return@Column
        }
        Column(
            Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp),
        ) {
            problem?.let { Text(it, Modifier.testTag("share-problem"), color = MaterialTheme.colorScheme.error) }
            if (i.hidden) {
                Text("All of it is in your privacy zones, thus there is nothing to share.", Modifier.testTag("share-hidden"))
            } else {
                Text("Each person with the link can open it.", Modifier.testTag("share-anyone"), style = MaterialTheme.typography.titleMedium)
                Text("They see the line on a map, the distance, climb and heights, and can download it as GPX. They do not need Headwind." +
                    if (kind == "activity") " The link shares nothing more about the activity: no date, times, heart rate or photos, and not your name." else "")
                if (i.cut) {
                    Text("The link and the GPX file do not include the parts in your privacy zones.")
                } else {
                    Text("The link includes the full line. Make sure that it does not start or end at your home. Privacy zones remove such places.")
                    if (i.zonesUrl != null) TextButton(onClick = { web(i.zonesUrl) }) { Text("Privacy zones") }
                }
                OutlinedTextField(
                    name, { name = it.take(100) }, Modifier.fillMaxWidth().testTag("share-name"), singleLine = true,
                    label = { Text("Name") }, placeholder = { Text("Shared route") },
                    supportingText = { Text("Each person who opens the link sees this.") },
                )
                if (i.why != null) {
                    Text(i.why, Modifier.testTag("share-why"), color = MaterialTheme.colorScheme.error)
                    if (i.settingsUrl != null) OutlinedButton(onClick = { web(i.settingsUrl) }) { Text("Set the outside address") }
                } else {
                    Text("Link works", style = MaterialTheme.typography.labelLarge)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                        (listOf<Int?>(null) + i.days).forEach { d ->
                            FilterChip(selected = days == d, onClick = { days = d }, label = { Text(ShareWords.lasts(d)) })
                        }
                    }
                    Button(onClick = ::make, enabled = !busy, modifier = Modifier.testTag("share-make")) { Text("Make a link") }
                }
            }
            if (i.links.isNotEmpty()) Text("Links that work now", style = MaterialTheme.typography.titleMedium)
            i.links.forEach { link ->
                Card(Modifier.fillMaxWidth().testTag("share-link-${link.id}")) {
                    Column(Modifier.padding(16.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                        Text(link.name, style = MaterialTheme.typography.titleSmall)
                        Text(link.terms(), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                        FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp), itemVerticalAlignment = Alignment.CenterVertically) {
                            link.url?.let { url ->          // Copy is in the system's share sheet
                                OutlinedButton(onClick = { sendText(context, url, link.name) }, enabled = !busy) { Text("Send") }
                            }
                            TextButton(onClick = { ending = link }, enabled = !busy, modifier = Modifier.testTag("share-off-${link.id}")) {
                                Text("Switch off", color = MaterialTheme.colorScheme.error)
                            }
                        }
                    }
                }
            }
            if (!i.hidden) {
                OutlinedButton(onClick = ::sendFile, enabled = !busy, modifier = Modifier.testTag("share-file")) { Text("Share the GPX file") }
                Text("Only the people to whom you send the file get it. It needs no link. After you send it, you cannot switch it off.",
                    style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
        }
    }
    ending?.let { link ->
        AlertDialog(
            onDismissRequest = { ending = null },
            title = { Text("Switch off the link?") },
            text = { Text("A person who opens “${link.name}” will see that it has ended. You cannot undo this.") },
            confirmButton = {
                TextButton(onClick = { ending = null; switchOff(link) }) { Text("Switch off", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { ending = null }) { Text("Cancel") } },
        )
    }
}

internal fun sendText(context: Context, text: String, subject: String) = chooser(
    context, Intent(Intent.ACTION_SEND).setType("text/plain").putExtra(Intent.EXTRA_TEXT, text).putExtra(Intent.EXTRA_SUBJECT, subject),
)

internal fun sendDocument(context: Context, file: File, type: String) {
    val uri = FileProvider.getUriForFile(context, "${context.packageName}.files", file)
    chooser(context, Intent(Intent.ACTION_SEND).setType(type).putExtra(Intent.EXTRA_STREAM, uri)
        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION).apply { clipData = ClipData.newRawUri(file.name, uri) })
}

private fun chooser(context: Context, send: Intent) {
    try {
        context.startActivity(Intent.createChooser(send, null))
    } catch (_: ActivityNotFoundException) {
        // Nothing on the phone to send it with.
    }
}

/** In a cache folder of its own, emptied each time (res/xml/shared_files.xml lets the chosen app read it, and nothing else of ours). */
private fun keep(context: Context, gpx: ByteArray, filename: String): File = try {
    val folder = File(context.cacheDir, "shared-gpx")
    folder.deleteRecursively()
    folder.mkdirs()
    File(folder, filename).apply { writeBytes(gpx) }
} catch (e: IOException) {
    throw AppError.Validation("The app could not save the file on this phone: ${e.message}")
}
