package io.github.atombrake.headwind.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import android.graphics.Bitmap
import android.os.PersistableBundle
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.ExperimentalLayoutApi
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.QrCode
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DatePicker
import androidx.compose.material3.DatePickerDialog
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.FilterChip
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.rememberDatePickerState
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.Saver
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.google.zxing.BarcodeFormat
import com.google.zxing.EncodeHintType
import com.google.zxing.qrcode.QRCodeWriter
import com.google.zxing.qrcode.decoder.ErrorCorrectionLevel
import io.github.atombrake.headwind.core.ApiClient
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.FriendAdded
import io.github.atombrake.headwind.core.FriendLink
import io.github.atombrake.headwind.core.FriendProbe
import io.github.atombrake.headwind.core.FriendShare
import io.github.atombrake.headwind.core.FriendShares
import io.github.atombrake.headwind.core.MadeCode
import io.github.atombrake.headwind.core.ShareRange
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.serialization.KSerializer
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import java.net.URI
import java.time.Instant
import java.time.LocalDate
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

/** Keeps a value over a turn of the phone, as JSON: a code is shown only once, so turning the phone mustn't lose it. */
internal fun <T : Any> jsonSaver(of: KSerializer<T>): Saver<T?, String> = Saver(
    save = { it?.let { v -> ApiClient.json.encodeToString(of, v) } },
    restore = { ApiClient.json.decodeFromString(of, it) },
)

private val daySaver: Saver<LocalDate, String> = Saver(save = { it.toString() }, restore = { LocalDate.parse(it) })

/**
 * Make a code for one friend, as Friends → Who Can Read Your Feed on the web and the iPhone's ShareWithFriendView: their name, what they may
 * see, then a QR code for them to scan, or the code itself to send them, until it runs out.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ShareWithFriendScreen(onBack: () -> Unit) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var name by rememberSaveable { mutableStateOf("") }
    var shares by rememberSaveable(stateSaver = Saver(
        save = { ApiClient.json.encodeToString(FriendShares.serializer(), it) },
        restore = { ApiClient.json.decodeFromString(FriendShares.serializer(), it) },
    )) { mutableStateOf(FriendShares()) }
    var range by rememberSaveable { mutableStateOf(ShareRange.All) }
    var since by rememberSaveable(stateSaver = daySaver) { mutableStateOf(LocalDate.now().minusMonths(1)) }
    var hasUntil by rememberSaveable { mutableStateOf(false) }
    var until by rememberSaveable(stateSaver = daySaver) { mutableStateOf(LocalDate.now()) }
    var made by rememberSaveable(stateSaver = jsonSaver(MadeCode.serializer())) { mutableStateOf<MadeCode?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    fun ask(friend: String, path: String, body: JsonObject) {
        if (busy) return
        busy = true
        error = null
        scope.launch {
            val asked = System.currentTimeMillis()
            try {
                made = MadeCode.of(friend, session.call { it.post<FriendShare>(path, body) }, asked)
            } catch (e: AppError) {
                error = e.message
            } finally {
                busy = false
            }
        }
    }

    fun create() {
        val server = session.pairing?.server ?: return
        val (from, to) = range.window(since, until.takeIf { hasUntil })
        ask(name.trim(), "friends/tokens", shares.request(name, from.takeIf { shares.activities }, to.takeIf { shares.activities }, server))
    }

    /** A new code in place of one that ran out, sharing the same. */
    fun renew(old: MadeCode) {
        val server = session.pairing?.server ?: return
        ask(old.name, "friends/tokens/${old.share.id}/code", buildJsonObject { put("server_url", server) })
    }

    BackHandler(onBack = onBack)
    FriendPage("Share with a friend", "Back", onBack, step = made?.share?.code) {
        val code = made
        if (code == null) {
            OutlinedTextField(
                name, { name = it.take(60) }, Modifier.fillMaxWidth().testTag("friend-name"), singleLine = true,
                label = { Text("Friend's name") }, placeholder = { Text("e.g. Sam") },
                supportingText = {
                    Text("Each friend gets their own code. Thus you can change what one friend sees, or stop sharing with them, on the Friends page of your Headwind.")
                },
            )
            Text("Shares", style = MaterialTheme.typography.titleMedium)
            Toggle("Activities", shares.activities) { shares = shares.copy(activities = it) }
            Toggle("Segments", shares.segments) { shares = shares.copy(segments = it) }
            Toggle("Foods", shares.foods) { shares = shares.copy(foods = it) }
            Toggle("Out now", shares.outNow, "While you share a live tracking link, their Friends page shows that you are out, with the link.") {
                shares = shares.copy(outNow = it)
            }
            if (session.info?.hasFriendPhotos == true) {
                Toggle("Photos", shares.photos && shares.activities,
                    "The photos on the activities that they can see. Never videos, and never photos inside your privacy zones.",
                    enabled = shares.activities) { shares = shares.copy(photos = it) }
            }
            if (shares.activities) {
                Dates(range, { range = it }, since, { since = it; if (until < it) until = it }, hasUntil, { hasUntil = it; if (until < since) until = since },
                    until, { until = it })
            }
            Button(onClick = ::create, enabled = !busy && name.isNotBlank() && shares.any, modifier = Modifier.testTag("friend-create")) {
                Icon(Icons.Filled.QrCode, contentDescription = null)
                Text("  Create QR code")
            }
        } else {
            Made(code, busy, renew = if (session.info?.canRenewFriendCode == true) ({ renew(code) }) else null)
        }
        if (busy) CircularProgressIndicator()
        error?.let { Text(it, Modifier.testTag("friend-error"), color = MaterialTheme.colorScheme.error) }
        if (code != null) {
            OutlinedButton(onClick = {
                made = null
                error = null
                name = ""
                shares = shares.copy(outNow = false, photos = false)       // off until they're turned on, for each friend
            }, enabled = !busy) { Text("Done") }
        }
    }
}

@OptIn(ExperimentalLayoutApi::class)
@Composable
private fun Dates(
    range: ShareRange, onRange: (ShareRange) -> Unit, since: LocalDate, onSince: (LocalDate) -> Unit,
    hasUntil: Boolean, onHasUntil: (Boolean) -> Unit, until: LocalDate, onUntil: (LocalDate) -> Unit,
) {
    Text("Which activities", style = MaterialTheme.typography.titleMedium)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        ShareRange.entries.forEach { r -> FilterChip(selected = range == r, onClick = { onRange(r) }, label = { Text(r.title) }) }
    }
    if (range == ShareRange.Custom) {
        DayButton("From", since, null, onSince)
        Toggle("Up to a date", hasUntil, onChange = onHasUntil)
        if (hasUntil) DayButton("To", until, since, onUntil)
    }
    Small("The code shares all sports: rides, runs, walks, swims and the others. With no end date, it also shares your new activities.")
}

/** The code, once: a QR code to scan, the text to send, and when it runs out. Then neither, and a button for a new one ([renew] is null on a
 * server that can't replace a code, before api 23). */
@Composable
private fun Made(made: MadeCode, busy: Boolean, renew: (() -> Unit)?) {
    val context = LocalContext.current
    var now by remember(made) { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(made) {
        while (made.ends != null && !made.hasRunOut(now)) {
            delay(1000)
            now = System.currentTimeMillis()
        }
    }
    if (made.hasRunOut(now)) {
        Text("This code has expired", Modifier.testTag("code-ran-out"), style = MaterialTheme.typography.titleMedium)
        Text(if (renew == null) "If ${made.name} did not use it, make a new one on the Friends page of your Headwind."
            else "If ${made.name} did not use it, make a new one. It shares the same things.")
        if (renew != null) Button(onClick = renew, enabled = !busy) { Text("New code") }
        return
    }
    val qr = remember(made.share.link) { qrImage(made.share.link) }
    Image(
        qr, contentDescription = "QR code for ${made.name}", filterQuality = FilterQuality.None,
        modifier = Modifier.widthIn(max = 300.dp).fillMaxWidth().aspectRatio(1f).background(Color.White, RoundedCornerShape(12.dp)).padding(6.dp),
    )
    Text("Ask ${made.name} to scan this with the Headwind app on their phone (Settings → Add a friend), or with the camera of the phone.")
    made.ends?.let { ends ->
        val at = Instant.ofEpochMilli(ends).atZone(ZoneId.systemDefault()).format(DateTimeFormatter.ofLocalizedTime(FormatStyle.SHORT))
        Text("Works one time, until $at (${made.left(now)})", Modifier.testTag("code-expires"), fontWeight = FontWeight.Bold)
    }
    Small(if (made.ends == null) "The app shows the code only one time. Each person with the code can read what it shares, thus send it privately."
        else "The app shows the code only one time. Send it privately. Until it is used, each person who has it can use it. If ${made.name} sees that the code was already used, but they did not use it, revoke it on the Friends page of your Headwind.")
    Text("Or send the code", style = MaterialTheme.typography.titleMedium)
    SelectionContainer { Text(made.share.code, Modifier.testTag("friend-code"), style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace) }
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { copyCode(context, made.share.code) }) { Text("Copy code") }
        OutlinedButton(onClick = { sendText(context, made.share.code, "Headwind") }) { Text("Send code") }
    }
    Small("They paste it into Friends → Add a Friend on their Headwind. It connects to ${made.share.url}.")
}

/**
 * Add a friend from the code they made for you: scanned, pasted, or opened as a headwind://friend link ([initialCode]). The server checks the
 * code against the friend's Headwind, then this picks whom to follow and what to call them, as the web and the iPhone's AddFriendView do.
 */
@OptIn(ExperimentalLayoutApi::class)
@Composable
fun AddFriendScreen(initialCode: String? = null, onBack: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var text by rememberSaveable { mutableStateOf("") }
    var code by rememberSaveable { mutableStateOf<String?>(null) }
    var probe by rememberSaveable(stateSaver = jsonSaver(FriendProbe.serializer())) { mutableStateOf<FriendProbe?>(null) }
    var rider by rememberSaveable { mutableStateOf("") }
    var name by rememberSaveable { mutableStateOf("") }
    var added by rememberSaveable { mutableStateOf<String?>(null) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    fun run(work: suspend () -> Unit) {
        if (busy) return
        busy = true
        error = null
        scope.launch {
            try { work() } catch (e: AppError) { error = e.message } finally { busy = false }
        }
    }

    fun check(input: String) = run {
        val found = FriendLink.code(input) ?: throw FriendLink.notACode
        val got = session.call { it.post<FriendProbe>("friends/probe", buildJsonObject { put("code", found) }) }
        code = found
        rider = got.first?.name.orEmpty()
        name = got.first?.shownAs.orEmpty()
        probe = got
    }

    fun add() = run {
        val body = buildJsonObject { put("code", code); put("rider", rider); put("name", name.trim()) }
        session.call { it.post<FriendAdded>("friends", body) }
        added = name.trim()
    }

    // A link can come from any page or message: it only fills in the code, and nothing is asked of an address in it before Connect is selected
    LaunchedEffect(initialCode) { if (initialCode != null && code == null && text.isEmpty()) text = initialCode }

    BackHandler(onBack = onBack)
    FriendPage("Add a friend", if (added == null) "Cancel" else "Done", onBack) {
        val found = probe
        val done = added
        if (done != null) {
            Text("$done added. Their activities show here after the first sync.", Modifier.testTag("friend-added"))
        } else if (found != null) {
            Text("Their Headwind: ${runCatching { URI(found.url).host }.getOrNull() ?: found.url}")
            if (found.riders.size > 1) {
                Text("Athlete", style = MaterialTheme.typography.titleMedium)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    found.riders.forEach { r ->
                        FilterChip(selected = rider == r.name, onClick = { rider = r.name; if (r.shownAs.isNotEmpty()) name = r.shownAs },
                            label = { Text(r.name + if (r.isDefault) " (default)" else "") })
                    }
                }
            }
            OutlinedTextField(name, { name = it.take(60) }, Modifier.fillMaxWidth().testTag("friend-shown-as"), singleLine = true,
                label = { Text("Show them here as") })
            Small("The first sync brings their activities, segments and foods. After that, your Headwind gets new ones on its sync schedule.")
            Button(onClick = ::add, enabled = !busy && name.isNotBlank(), modifier = Modifier.testTag("friend-add")) { Text("Add & Sync") }
        } else {
            Button(onClick = { scanQr(context, { text = it; check(it) }) { error = "The app could not open the scanner: $it. Paste the code." } },
                enabled = !busy, modifier = Modifier.fillMaxWidth()) {
                Icon(Icons.Filled.QrCodeScanner, contentDescription = null)
                Text("  Scan QR code")
            }
            Small("Your friend makes a code for you on their Headwind: Friends → Who Can Read Your Feed, or Settings → Share with a friend in their app.")
            OutlinedTextField(text, { text = it }, Modifier.fillMaxWidth().testTag("friend-paste"), maxLines = 5,
                label = { Text("Or paste their code") }, placeholder = { Text("hwfc_…") },
                keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, autoCorrectEnabled = false))
            if (initialCode != null && text == initialCode) {
                Text("This code came from a link. Select Connect only if your friend sent it to you.", Modifier.testTag("friend-from-link"))
            }
            Button(onClick = { check(text) }, enabled = !busy && text.isNotBlank(), modifier = Modifier.testTag("friend-connect")) { Text("Connect") }
        }
        if (busy) Row(horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically) {
            CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
            Text(if (found == null) "Connecting to their Headwind…" else "Adding…")
        }
        error?.let { Text(it, Modifier.testTag("friend-error"), color = MaterialTheme.colorScheme.error) }
    }
}

@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun FriendPage(title: String, back: String, onBack: () -> Unit, step: Any? = null, content: @Composable ColumnScope.() -> Unit) {
    // Each step starts at its top: the QR code comes after a form that was scrolled down to its button.
    val scroll = key(step) { rememberScrollState() }
    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text(title) }, navigationIcon = { TextButton(onClick = onBack) { Text(back) } })
        Column(
            Modifier.fillMaxSize().imePadding().verticalScroll(scroll).padding(16.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp), content = content,
        )
    }
}

/** A switch whose whole row turns it, so TalkBack reads its words with it. */
@Composable
private fun Toggle(label: String, on: Boolean, hint: String? = null, enabled: Boolean = true, onChange: (Boolean) -> Unit) {
    Row(
        Modifier.fillMaxWidth().toggleable(on, enabled = enabled, role = Role.Switch, onValueChange = onChange),
        horizontalArrangement = Arrangement.spacedBy(12.dp), verticalAlignment = Alignment.CenterVertically,
    ) {
        Column(Modifier.weight(1f)) {
            Text(label)
            if (hint != null) Small(hint)
        }
        Switch(on, onCheckedChange = null, enabled = enabled)
    }
}

@Composable
private fun Small(text: String) = Text(text, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)

/** A day, which opens a calendar; none before [least]. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
private fun DayButton(label: String, day: LocalDate, least: LocalDate?, onPick: (LocalDate) -> Unit) {
    var open by remember { mutableStateOf(false) }
    OutlinedButton(onClick = { open = true }) { Text("$label ${day.format(DateTimeFormatter.ofLocalizedDate(FormatStyle.MEDIUM))}") }
    if (!open) return
    // The picker's days are midnights in UTC
    val state = rememberDatePickerState(initialSelectedDateMillis = day.atStartOfDay(ZoneOffset.UTC).toInstant().toEpochMilli())
    val picked = state.selectedDateMillis?.let { Instant.ofEpochMilli(it).atZone(ZoneOffset.UTC).toLocalDate() }
    DatePickerDialog(
        onDismissRequest = { open = false },
        confirmButton = {
            TextButton(enabled = picked != null && (least == null || picked >= least), onClick = { picked?.let(onPick); open = false }) { Text("OK") }
        },
        dismissButton = { TextButton(onClick = { open = false }) { Text("Cancel") } },
    ) { DatePicker(state) }
}

/** A QR code of [text], a pixel a module: drawn larger with no smoothing, it stays crisp. */
private fun qrImage(text: String): ImageBitmap {
    val m = QRCodeWriter().encode(text, BarcodeFormat.QR_CODE, 0, 0, mapOf(EncodeHintType.ERROR_CORRECTION to ErrorCorrectionLevel.M, EncodeHintType.MARGIN to 2))
    val pixels = IntArray(m.width * m.height) { if (m[it % m.width, it / m.width]) android.graphics.Color.BLACK else android.graphics.Color.WHITE }
    return Bitmap.createBitmap(pixels, m.width, m.height, Bitmap.Config.ARGB_8888).asImageBitmap()
}

/** On the clipboard, marked so that Android doesn't show it in its preview. */
private fun copyCode(context: Context, code: String) {
    val clip = ClipData.newPlainText("Friend code", code)
    clip.description.extras = PersistableBundle().apply { putBoolean("android.content.extra.IS_SENSITIVE", true) }
    context.getSystemService(ClipboardManager::class.java)?.setPrimaryClip(clip)
}
