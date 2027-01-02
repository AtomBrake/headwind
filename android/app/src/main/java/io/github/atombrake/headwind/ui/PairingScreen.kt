package io.github.atombrake.headwind.ui

import android.content.Context
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.safeDrawingPadding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ExpandLess
import androidx.compose.material.icons.filled.ExpandMore
import androidx.compose.material.icons.filled.QrCodeScanner
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.withStyle
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import io.github.atombrake.headwind.R
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.PairLink

/** Google's code scanner, which runs in Play services with its own camera screen, so the app needs no camera permission (as the iPhone's
 * VisionKit scanner needs none of its own). Closing it without a scan calls neither. */
internal fun scanQr(context: Context, onText: (String) -> Unit, onFailure: (String?) -> Unit) {
    val options = GmsBarcodeScannerOptions.Builder().setBarcodeFormats(Barcode.FORMAT_QR_CODE).build()
    GmsBarcodeScanning.getClient(context, options).startScan()
        .addOnSuccessListener { code -> code.rawValue?.let(onText) }
        .addOnFailureListener { e -> onFailure(e.message) }
}

/** Pairing with a server, by the QR code under Settings → Phones or its details typed in (ios/Headwind/Pairing/PairingView.swift). */
@Composable
fun PairingScreen() {
    val session = LocalSession.current
    val context = LocalContext.current
    val app = headwindApp()
    val serverField = rememberTextFieldState()
    val tokenField = rememberTextFieldState()
    val server = serverField.text.toString()
    val token = tokenField.text.toString()
    var manual by rememberSaveable { mutableStateOf(false) }
    var busy by remember { mutableStateOf(false) }
    var error by remember { mutableStateOf<String?>(null) }

    // By the app and not this screen: it goes on while the phone is turned
    fun run(action: suspend () -> Unit) {
        app.run {
            busy = true
            error = null
            try { action() } catch (e: AppError) { error = e.message } finally { busy = false }
        }
    }

    fun pair(link: String) = run { session.pair(link) }

    fun pairManually() {
        // The token field also takes the whole headwind://pair link, shown as text under the QR code in Settings → Phones.
        if (token.trim().lowercase().startsWith("headwind://")) return pair(token)
        run { session.pair(PairLink.make(server, token)) }
    }

    fun scan() {
        scanQr(context, ::pair) { error = "The app could not open the scanner: $it. Enter the details manually." }
    }

    // A headwind://pair link opened from outside while unpaired: one that can't be read says why here; one that can waits for the
    // dialog below, so a link from a web page or a message can't pair the phone with its server unseen.
    val pending = session.pendingLink
    val offeredHost = pending?.let { runCatching { PairLink.offer(it).host }.getOrNull() }
    LaunchedEffect(pending) {
        if (pending != null && offeredHost == null) {
            error = runCatching { PairLink.offer(pending) }.exceptionOrNull()?.message
            session.pendingLink = null
        }
    }

    Column(
        Modifier.fillMaxSize().safeDrawingPadding().imePadding().verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Image(painterResource(R.drawable.logo), contentDescription = null, Modifier.size(96.dp).clip(RoundedCornerShape(22.dp)))
        Text("Pair with your Headwind", style = MaterialTheme.typography.headlineSmall, fontWeight = FontWeight.Bold)
        Text(
            buildAnnotatedString {
                append("On your Headwind server, open ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("Settings → Phones") }
                append(" and select ")
                withStyle(SpanStyle(fontWeight = FontWeight.Bold)) { append("Show pairing code") }
                append(". Then scan the QR code that it shows, and allow this phone there.")
            },
            style = MaterialTheme.typography.bodyMedium,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
            textAlign = TextAlign.Center,
        )

        if (session.wasRevoked) {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Icon(Icons.Filled.Warning, contentDescription = null, tint = MaterialTheme.colorScheme.tertiary)
                Text(
                    "The server does not accept the token of this phone now, thus the phone is not paired. To continue, create a new pairing.",
                    color = MaterialTheme.colorScheme.tertiary,
                )
            }
        }

        Button(onClick = ::scan, enabled = !busy, modifier = Modifier.fillMaxWidth().testTag("scan")) {
            Icon(Icons.Filled.QrCodeScanner, contentDescription = null)
            Text("  Scan QR code")
        }
        Text(
            "You can also point the camera of the phone at the code. It then shows a link that opens Headwind.",
            style = MaterialTheme.typography.bodySmall,
            color = MaterialTheme.colorScheme.onSurfaceVariant,
        )

        OutlinedButton(onClick = { manual = !manual }, modifier = Modifier.fillMaxWidth()) {
            Text("Enter details manually")
            Icon(if (manual) Icons.Filled.ExpandLess else Icons.Filled.ExpandMore, contentDescription = null)
        }
        AnimatedVisibility(manual) {
            Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedTextField(
                    state = serverField, lineLimits = TextFieldLineLimits.SingleLine,
                    placeholder = { Text("https://bike.example.com") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Uri, autoCorrectEnabled = false),
                    modifier = Modifier.fillMaxWidth().testTag("server"),
                )
                OutlinedTextField(
                    state = tokenField, lineLimits = TextFieldLineLimits.SingleLine,
                    placeholder = { Text("Token (hw_…) or pairing link") },
                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Password, autoCorrectEnabled = false),
                    modifier = Modifier.fillMaxWidth().testTag("token"),
                )
                Button(onClick = ::pairManually, enabled = !busy && token.isNotBlank(), modifier = Modifier.fillMaxWidth().testTag("pair")) {
                    Text("Pair")
                }
            }
        }

        if (busy) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                Text("Checking the server…")
            }
        }
        error?.let { Text(it, color = MaterialTheme.colorScheme.error) }
    }

    if (pending != null && offeredHost != null) {
        AlertDialog(
            onDismissRequest = { session.pendingLink = null },
            title = { Text("Pair with $offeredHost?") },
            text = {
                Text("Recordings from this phone will go to $offeredHost. Pair only with a Headwind server that you know.")
            },
            confirmButton = {
                TextButton(onClick = { session.pendingLink = null; pair(pending) }) { Text("Pair") }
            },
            dismissButton = { TextButton(onClick = { session.pendingLink = null }) { Text("Cancel") } },
        )
    }
}

/** While the owner has not answered yet, over whatever screen started the pairing. */
@Composable
fun WaitingToBeAllowed() {
    val session = LocalSession.current
    val number = session.pairingNumber ?: return
    AlertDialog(
        onDismissRequest = {},
        title = { Text("Allow this phone") },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text("On your Headwind server, Settings → Phones now asks about this phone. Select Allow there if it shows this number:")
                Text(number, style = MaterialTheme.typography.displayMedium, fontWeight = FontWeight.Bold, modifier = Modifier.testTag("pairing-number"))
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
            }
        },
        confirmButton = { TextButton(onClick = session::stopPairing) { Text("Cancel") } },
    )
}
