package io.github.atombrake.headwind.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.pm.PackageManager
import android.net.Uri
import android.util.LruCache
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.ColumnScope
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.TextFieldState
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.text.input.selectAll
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Restaurant
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.content.FileProvider
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.codescanner.GmsBarcodeScannerOptions
import com.google.mlkit.vision.codescanner.GmsBarcodeScanning
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.FoodCall
import io.github.atombrake.headwind.core.FoodDiary
import io.github.atombrake.headwind.core.FoodLogBody
import io.github.atombrake.headwind.core.FoodNumber
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.File

/** The food diary, for any screen to read. */
val LocalDiary = staticCompositionLocalOf<FoodDiary> { error("No FoodDiary provided") }

/** Google's code scanner for the barcode of a product. It has its own camera screen, so the app needs no camera permission. */
internal fun scanBarcode(context: Context, onText: (String) -> Unit, onFailure: (String?) -> Unit) {
    val options = GmsBarcodeScannerOptions.Builder()
        .setBarcodeFormats(Barcode.FORMAT_EAN_13, Barcode.FORMAT_EAN_8, Barcode.FORMAT_UPC_A, Barcode.FORMAT_UPC_E, Barcode.FORMAT_CODE_128).build()
    GmsBarcodeScanning.getClient(context, options).startScan()
        .addOnSuccessListener { code -> code.rawValue?.let(onText) }
        .addOnFailureListener { e -> onFailure(e.message) }
}

/** A page of the food screens: a title, what goes back, and one button for what the page is for. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun FoodPage(
    title: String, back: String, onBack: () -> Unit, action: String? = null, actionTag: String = "save-food", actionOn: Boolean = true,
    onAction: () -> Unit = {}, content: @Composable ColumnScope.() -> Unit,
) {
    Column(Modifier.fillMaxSize().imePadding()) {
        TopAppBar(
            title = { Text(title, maxLines = 1, overflow = TextOverflow.Ellipsis) },
            navigationIcon = { TextButton(onClick = onBack) { Text(back) } },
            actions = { if (action != null) TextButton(onClick = onAction, enabled = actionOn, modifier = Modifier.testTag(actionTag)) { Text(action) } },
        )
        content()
    }
}

/** What's in a form: it scrolls, and the keyboard doesn't cover its end. */
@Composable
internal fun FormColumn(content: @Composable ColumnScope.() -> Unit) {
    Column(Modifier.fillMaxSize().verticalScroll(rememberScrollState()).padding(16.dp), verticalArrangement = Arrangement.spacedBy(12.dp), content = content)
}

@Composable
internal fun Note(text: String, modifier: Modifier = Modifier) {
    Text(text, modifier, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
}

@Composable
internal fun Problem(text: String, modifier: Modifier = Modifier) {
    Text(text, modifier, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.error)
}

/**
 * A labelled box for a number, as text so that an empty box means unknown. A tap selects what's there: the cursor can land in front of it, and a 2
 * typed over a quantity of 1 mustn't make 21.
 */
@Composable
internal fun NumberRow(
    label: String, state: TextFieldState, tag: String, prompt: String = "", unit: String? = null, enabled: Boolean = true, onLeave: () -> Unit = {},
) {
    var focused by remember { mutableStateOf(false) }
    LaunchedEffect(focused) { if (focused) state.edit { selectAll() } }              // once the tap has placed its cursor
    Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Text(label, Modifier.weight(1f).clearAndSetSemantics {}, style = MaterialTheme.typography.bodyLarge)
        OutlinedTextField(
            state = state, enabled = enabled, lineLimits = TextFieldLineLimits.SingleLine,
            textStyle = TextStyle(textAlign = TextAlign.End, color = MaterialTheme.colorScheme.onSurface),
            placeholder = { Text(prompt, Modifier.fillMaxWidth(), textAlign = TextAlign.End, maxLines = 1) },
            suffix = unit?.let { { Text(" $it") } },
            keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
            modifier = Modifier.width(if (unit != null && unit.length > 4) 190.dp else 150.dp).testTag(tag).semantics { contentDescription = label }
                .onFocusChanged {
                    if (focused && !it.isFocused) onLeave()
                    focused = it.isFocused
                },
        )
    }
}

/** A box for words, the width of the page. */
@Composable
internal fun WordRow(label: String, state: TextFieldState, tag: String, prompt: String = "", modifier: Modifier = Modifier) {
    OutlinedTextField(
        state = state, lineLimits = TextFieldLineLimits.SingleLine, label = { Text(label) }, placeholder = { Text(prompt) },
        modifier = modifier.fillMaxWidth().testTag(tag),
    )
}

@Composable
internal fun numberState(value: Double?, places: Int = 1) =
    rememberTextFieldState(value?.let { FoodNumber.text(it, places) }.orEmpty())

internal val TextFieldState.number: Double? get() = FoodNumber.parse(text.toString())
internal val TextFieldState.words: String get() = text.toString().trim()

/** Which meal, from the server's own list, with Uncategorised last as on the web. */
@Composable
internal fun MealPicker(meal: String, title: String = "Meal", onPick: (String) -> Unit) {
    val meals = LocalDiary.current.shown?.meals.orEmpty().map { it.key to it.label } + (FoodLogBody.UNCATEGORISED to "Uncategorised")
    var open by remember { mutableStateOf(false) }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(title, Modifier.padding(end = 4.dp), style = MaterialTheme.typography.bodyLarge)
        Box {
            TextButton(onClick = { open = true }, modifier = Modifier.testTag("meal-picker")) {
                Text(meals.firstOrNull { it.first == meal }?.second ?: "Uncategorised")
                Icon(Icons.Filled.ArrowDropDown, contentDescription = "Change the meal")
            }
            DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                meals.forEach { (key, label) -> DropdownMenuItem(text = { Text(label) }, onClick = { onPick(key); open = false }) }
            }
        }
    }
}

/** A food's picture, which the server fetches and keeps, or a plate. */
@Composable
internal fun FoodThumb(url: String?, size: Dp = 40.dp) {
    Surface(Modifier.size(size).clearAndSetSemantics {}, shape = RoundedCornerShape(size / 5), color = MaterialTheme.colorScheme.surfaceVariant) {
        if (url == null) FoodIcon(size) else FoodImage(url, 400, Modifier.fillMaxSize()) { FoodIcon(size) }
    }
}

@Composable
private fun FoodIcon(size: Dp) = Box(contentAlignment = Alignment.Center) {
    Icon(Icons.Filled.Restaurant, contentDescription = null, Modifier.size(size / 2), tint = MaterialTheme.colorScheme.onSurfaceVariant)
}

private object FoodImages {
    val kept = object : LruCache<String, ImageBitmap>(12 * 1024 * 1024) {
        override fun sizeOf(key: String, value: ImageBitmap) = value.width * value.height * 4
    }
}

/** A picture through the server (GET /nutrition/api/image). [none] shows until it has loaded, and when it can't. */
@Composable
internal fun FoodImage(url: String, maxPixels: Int, modifier: Modifier = Modifier, onLoaded: (Boolean) -> Unit = {}, none: @Composable () -> Unit = {}) {
    val diary = LocalDiary.current
    var image by remember(url) { mutableStateOf(FoodImages.kept[url]) }
    LaunchedEffect(url) {
        if (image != null) return@LaunchedEffect
        val bytes = try { diary.transport(FoodCall("${FoodDiary.API}/image", query = mapOf("url" to url))) } catch (_: AppError) { null }
        image = withContext(Dispatchers.Default) { bytes?.let { decodeAtMost(it, maxPixels) }?.asImageBitmap() }?.also { FoodImages.kept.put(url, it) }
        onLoaded(image != null)
    }
    image?.let { Image(it, contentDescription = null, modifier, contentScale = ContentScale.Crop) } ?: none()
}

/** Takes a photo with the phone's camera app, which needs no permission of ours. null on a phone without a camera. */
@Composable
internal fun rememberCamera(onPhoto: (Uri) -> Unit): (() -> Unit)? {
    val context = LocalContext.current
    var file by rememberSaveable { mutableStateOf<String?>(null) }
    val launcher = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { taken ->
        if (taken) file?.let { onPhoto(Uri.fromFile(File(it))) }
    }
    if (!remember { context.packageManager.hasSystemFeature(PackageManager.FEATURE_CAMERA_ANY) }) return null
    return {
        try {
            val folder = File(context.cacheDir, "camera")
            folder.deleteRecursively()                      // the one before: it has been read
            folder.mkdirs()
            val photo = File(folder, "photo-${System.currentTimeMillis()}.jpg")
            file = photo.path
            launcher.launch(FileProvider.getUriForFile(context, "${context.packageName}.files", photo))
        } catch (_: ActivityNotFoundException) {
            // no camera app on the phone
        }
    }
}
