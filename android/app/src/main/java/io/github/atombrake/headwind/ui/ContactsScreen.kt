package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.MaterialTheme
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
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.atombrake.headwind.core.ApiClient
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.ContactList
import io.github.atombrake.headwind.core.NoticeDestination
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * The people that the server emails each live tracking link to, and a safety alert after a long stop (ios/Headwind/Settings/ContactsView.swift).
 * The list is on the server, the same as on the web.
 */
@OptIn(ExperimentalMaterial3Api::class, ExperimentalLayoutApi::class)
@Composable
internal fun ContactsScreen(onBack: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var list by remember { mutableStateOf<ContactList?>(null) }
    var error by remember { mutableStateOf<String?>(null) }
    var adding by rememberSaveable { mutableStateOf(false) }
    var removing by remember { mutableStateOf<ContactList.Contact?>(null) }

    suspend fun load() {
        try {
            list = session.call { it.get("contacts") }
            error = null
        } catch (e: AppError) {
            error = "Headwind could not load your contacts: ${e.message}"
        }
    }

    fun change(what: String, work: suspend (ApiClient) -> ContactList?) {
        scope.launch {
            try {
                session.call { work(it) }?.let { list = it }
                error = null
            } catch (e: AppError) {
                error = "Headwind could not $what: ${e.message}"
            }
        }
    }

    fun set(c: ContactList.Contact, key: String, on: Boolean) = change("change ${c.name}") { client ->
        val saved = client.patch<ContactList.Contact>("contacts/${c.id}", buildJsonObject { put(key, on) })
        list?.let { l -> l.copy(contacts = l.contacts.map { if (it.id == saved.id) saved else it }) }
    }

    // Again on coming back from the browser, where email was possibly set up
    LifecycleResumeEffect(Unit) {
        val job = scope.launch { load() }
        onPauseOrDispose { job.cancel() }
    }
    BackHandler(onBack = onBack)
    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("Contacts") }, navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
        val l = list
        if (l == null) return@Column CenterMessage {
            val e = error
            if (e == null) CircularProgressIndicator() else {
                Text(e)
                Button(onClick = { scope.launch { load() } }) { Text("Try again") }
            }
        }
        Column(Modifier.fillMaxSize().imePadding().verticalScroll(rememberScrollState()).padding(16.dp).testTag("contacts"), verticalArrangement = Arrangement.spacedBy(8.dp)) {
            error?.let { Small(it, "contacts-problem", bad = true) }
            if (!l.email.ready) {
                Text(l.email.error ?: "Your server cannot send email yet.", color = MaterialTheme.colorScheme.error)
                val page = session.pairing?.server?.let { server -> l.email.settingsUrl?.let { NoticeDestination.page(it, external = false, server) } }
                if (page != null) TextButton(onClick = { openWeb(context, page) }) { Text("Set up email on the web") }
            }
            if (l.contacts.isEmpty()) Text("No contacts yet.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            l.contacts.forEach { c ->
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Column(Modifier.weight(1f)) {
                        Text(c.name, style = MaterialTheme.typography.titleSmall)
                        Small(c.email)
                    }
                    TextButton(onClick = { removing = c }, Modifier.testTag("contact-remove-${c.id}")) { Text("Remove", color = MaterialTheme.colorScheme.error) }
                }
                SwitchRow("Live links", null, c.liveLinks, tag = "contact-${c.id}") { set(c, "live_links", it) }
                c.safetyAlerts?.let { on -> SwitchRow("Safety alerts", null, on, tag = "contact-safety-${c.id}") { set(c, "safety_alerts", it) } }
                HorizontalDivider()
            }
            Button(onClick = { adding = true }, Modifier.testTag("contact-add")) { Text("Add a contact") }
            Small("When Live links is on for a contact, your server emails each live tracking link to them when it starts. You do not have to tap anything. The email says that it is from you, and that the link stops one hour after you finish.")
            l.safety?.let { safety ->
                HorizontalDivider(Modifier.padding(vertical = 8.dp))
                Text("Safety alerts", style = MaterialTheme.typography.titleSmall)
                Text("Alert after stopping for")
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    safety.choices.forEach { m ->
                        FilterChip(selected = m == safety.afterMin, onClick = {
                            change("change the time of the safety alert") { client ->
                                val saved = client.sendJson<ContactList.Safety>("PUT", "contacts/safety", buildJsonObject { put("after_min", m) })
                                list?.copy(safety = saved)
                            }
                        }, label = { Text("$m min") }, modifier = Modifier.testTag("safety-$m"))
                    }
                }
                Small("Headwind sends a safety alert by email to the contacts with Safety alerts on. It does this if you stop for this time while a live link runs, and you are away from home. “Away from home” means not in a privacy zone and not near your start. The email has the link. When you move again or finish, they get a second email. If you pause the recording or lose the signal, Headwind sends no alert.")
            }
        }
    }

    removing?.let { c ->
        AlertDialog(
            onDismissRequest = { removing = null },
            title = { Text("Remove ${c.name}?") },
            text = { Text("They get no more live links or safety alerts from you.") },
            confirmButton = {
                TextButton(onClick = {
                    removing = null
                    change("remove ${c.name}") { client ->
                        client.delete<JsonElement>("contacts/${c.id}")
                        list?.let { l -> l.copy(contacts = l.contacts.filter { it.id != c.id }) }
                    }
                }, Modifier.testTag("contact-remove-yes")) { Text("Remove", color = MaterialTheme.colorScheme.error) }
            },
            dismissButton = { TextButton(onClick = { removing = null }) { Text("Cancel") } },
        )
    }
    if (adding) AddContact(onClose = { adding = false }) { name, email ->
        try {
            val made = session.call { it.post<ContactList.Contact>("contacts", buildJsonObject { put("name", name); put("email", email); put("live_links", true) }) }
            list = list?.let { l -> l.copy(contacts = (l.contacts + made).sortedBy { it.name.lowercase() }) }
            null
        } catch (e: AppError) {
            e.message
        }
    }
}

/** [add] gives null when it worked, else what to show. */
@Composable
private fun AddContact(onClose: () -> Unit, add: suspend (String, String) -> String?) {
    val scope = rememberCoroutineScope()
    var name by rememberSaveable { mutableStateOf("") }
    var email by rememberSaveable { mutableStateOf("") }
    var problem by remember { mutableStateOf<String?>(null) }
    var saving by remember { mutableStateOf(false) }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("Add a contact") },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(name, { name = it }, Modifier.fillMaxWidth().testTag("contact-name"), label = { Text("Name") }, singleLine = true)
                OutlinedTextField(email, { email = it }, Modifier.fillMaxWidth().testTag("contact-email"), label = { Text("Email address") }, singleLine = true,
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Email))
                problem?.let { Small(it, "contact-problem", bad = true) }
                Small("Headwind emails each live tracking link to them when it starts. You can set that to off in the list. You can also set Safety alerts to on there.")
            }
        },
        confirmButton = {
            TextButton(onClick = {
                saving = true
                scope.launch {
                    problem = add(name.trim(), email.trim())
                    saving = false
                    if (problem == null) onClose()
                }
            }, Modifier.testTag("contact-save"), enabled = !saving && name.isNotBlank() && "@" in email) { Text("Add") }
        },
        dismissButton = { TextButton(onClick = onClose) { Text("Cancel") } },
    )
}
