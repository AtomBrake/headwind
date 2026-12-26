package io.github.atombrake.headwind.ui

import android.Manifest
import android.content.ContentUris
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.net.Uri
import android.os.Build
import android.provider.MediaStore
import android.provider.Settings
import android.util.Size
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyRow
import androidx.compose.foundation.lazy.itemsIndexed
import androidx.compose.foundation.selection.toggleable
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.CheckCircle
import androidx.compose.material.icons.filled.PlayArrow
import androidx.compose.material.icons.filled.RadioButtonUnchecked
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import androidx.core.content.ContextCompat
import androidx.core.net.toUri
import androidx.lifecycle.compose.LifecycleResumeEffect
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.LogValue.Companion.why
import io.github.atombrake.headwind.core.PhotoSuggestions
import io.github.atombrake.headwind.core.SuggestedPhoto
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.io.IOException

/** The photos and videos on the phone (MediaStore), for [PhotoSuggestions]. */
internal object PhotoLibrary {
    /** What to ask for. From Android 14, the athlete can let the app see only some photos. */
    val permissions: Array<String> = when {
        Build.VERSION.SDK_INT >= 34 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO, Manifest.permission.READ_MEDIA_VISUAL_USER_SELECTED)
        Build.VERSION.SDK_INT >= 33 -> arrayOf(Manifest.permission.READ_MEDIA_IMAGES, Manifest.permission.READ_MEDIA_VIDEO)
        else -> arrayOf(Manifest.permission.READ_EXTERNAL_STORAGE)
    }

    fun access(context: Context): PhotoSuggestions.Access {
        fun has(permission: String) = ContextCompat.checkSelfPermission(context, permission) == PackageManager.PERMISSION_GRANTED
        return when {
            has(permissions.first()) -> PhotoSuggestions.Access.All
            permissions.any(::has) -> PhotoSuggestions.Access.Some
            else -> PhotoSuggestions.Access.None
        }
    }

    /** What the camera took in that time, the oldest first: not screenshots, and not pictures that other apps saved. */
    suspend fun taken(context: Context, span: ActivityDetail.PhotoSpan): List<SuggestedPhoto> = withContext(Dispatchers.IO) {
        (read(context, MediaStore.Images.Media.EXTERNAL_CONTENT_URI, false, span) + read(context, MediaStore.Video.Media.EXTERNAL_CONTENT_URI, true, span)).sortedBy { it.takenMs }
    }

    @Suppress("DEPRECATION")                                // DATA, for Android 9, which has no RELATIVE_PATH
    private fun read(context: Context, from: Uri, isVideo: Boolean, span: ActivityDetail.PhotoSpan): List<SuggestedPhoto> {
        val folder = if (Build.VERSION.SDK_INT >= 29) MediaStore.MediaColumns.RELATIVE_PATH else MediaStore.MediaColumns.DATA
        val taken = "datetaken"                             // MediaColumns.DATE_TAKEN, which has a name from Android 10
        return try {
            context.contentResolver.query(
                from, arrayOf(MediaStore.MediaColumns._ID, taken),
                "$taken >= ? AND $taken <= ? AND $folder LIKE ? AND $folder NOT LIKE ?", arrayOf("${span.fromMs}", "${span.toMs}", "%DCIM/%", "%Screenshots%"), null,
            )?.use { rows ->
                buildList { while (rows.moveToNext()) add(SuggestedPhoto(ContentUris.withAppendedId(from, rows.getLong(0)).toString(), rows.getLong(1), isVideo)) }
            }.orEmpty()
        } catch (e: RuntimeException) {                     // the access was taken away, or a phone's own MediaStore
            AppLog.upload.error("Looking for photos to suggest: {}", why(e))
            emptyList()
        }
    }

    suspend fun thumbnail(context: Context, photo: SuggestedPhoto, side: Int): Bitmap? = withContext(Dispatchers.IO) {
        try {
            if (Build.VERSION.SDK_INT >= 29) context.contentResolver.loadThumbnail(photo.uri.toUri(), Size(side, side), null)
            else {
                val id = ContentUris.parseId(photo.uri.toUri())
                @Suppress("DEPRECATION")
                if (photo.isVideo) MediaStore.Video.Thumbnails.getThumbnail(context.contentResolver, id, MediaStore.Video.Thumbnails.MINI_KIND, BitmapFactory.Options())
                else MediaStore.Images.Thumbnails.getThumbnail(context.contentResolver, id, MediaStore.Images.Thumbnails.MINI_KIND, BitmapFactory.Options())
            }
        } catch (_: IOException) {
            null
        } catch (_: SecurityException) {
            null
        }
    }
}

/** In the Photos card of an activity: what the phone has from its time, to select and add. */
@Composable
internal fun SuggestedPhotosCard(photos: List<SuggestedPhoto>, enabled: Boolean, onDismiss: () -> Unit, onAdd: (List<SuggestedPhoto>) -> Unit) {
    var selected by remember { mutableStateOf(emptySet<String>()) }
    val chosen = photos.filter { it.uri in selected }
    Column(Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(MaterialTheme.colorScheme.surfaceVariant.copy(alpha = 0.5f)).padding(10.dp).testTag("suggested-photos"),
        verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Text("On this phone from this activity", style = MaterialTheme.typography.titleSmall)
        Small("${SuggestedPhoto.count(photos)}. Select the ones to add.")
        LazyRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            itemsIndexed(photos, key = { _, p -> p.uri }) { i, photo ->
                SuggestedTile(photo, "${if (photo.isVideo) "Video" else "Photo"} ${i + 1} of ${photos.size}", photo.uri in selected) { on ->
                    selected = if (on) selected + photo.uri else selected - photo.uri
                }
            }
        }
        Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
            Button(onClick = { onAdd(chosen); selected = emptySet() }, Modifier.testTag("suggested-add"), enabled = enabled && chosen.isNotEmpty()) {
                Text(if (chosen.isEmpty()) "Add" else "Add (${chosen.size})")
            }
            TextButton(onClick = { selected = if (chosen.size == photos.size) emptySet() else photos.map { it.uri }.toSet() }) {
                Text(if (chosen.size == photos.size) "Select none" else "Select all")
            }
            Spacer(Modifier.weight(1f))
            TextButton(onClick = onDismiss, Modifier.testTag("suggested-dismiss")) { Text("Dismiss") }
        }
    }
}

@Composable
private fun SuggestedTile(photo: SuggestedPhoto, spoken: String, on: Boolean, onChange: (Boolean) -> Unit) {
    val context = LocalContext.current
    val image by produceState<Bitmap?>(null, photo.uri) { value = PhotoLibrary.thumbnail(context, photo, 252) }
    Box(Modifier.size(84.dp).clip(RoundedCornerShape(8.dp)).background(MaterialTheme.colorScheme.surfaceVariant)
        .toggleable(on, role = Role.Checkbox, onValueChange = onChange).semantics { contentDescription = spoken }.testTag("suggested-tile"), contentAlignment = Alignment.Center) {
        image?.let { Image(it.asImageBitmap(), contentDescription = null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
        if (photo.isVideo) Icon(Icons.Filled.PlayArrow, contentDescription = null, Modifier.background(Color.Black.copy(alpha = 0.5f), CircleShape).padding(4.dp), tint = Color.White)
        Icon(if (on) Icons.Filled.CheckCircle else Icons.Filled.RadioButtonUnchecked, contentDescription = null,
            Modifier.align(Alignment.TopEnd).padding(4.dp).background(if (on) Color.White else Color.Black.copy(alpha = 0.3f), CircleShape),
            tint = if (on) MaterialTheme.colorScheme.primary else Color.White)
    }
}

/** Settings → Photos. */
@Composable
internal fun PhotoSuggestionsSection() {
    val context = LocalContext.current
    val suggestions = headwindApp().suggestions
    var refused by remember { mutableStateOf(false) }
    val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) {
        suggestions.turn(true)
        refused = !suggestions.active
    }
    LifecycleResumeEffect(Unit) {                           // the athlete can change it in the settings of Android
        suggestions.refreshAccess()
        onPauseOrDispose {}
    }
    val padding = Modifier.padding(horizontal = 16.dp)
    SectionTitle("Photos")
    SwitchRow("Suggest photos from activities", null, suggestions.active, tag = "settings-suggest-photos", modifier = padding) { on ->
        if (on && PhotoLibrary.access(context) == PhotoSuggestions.Access.None) ask.launch(PhotoLibrary.permissions) else suggestions.turn(on)
    }
    if (suggestions.active && suggestions.access == PhotoSuggestions.Access.Some) {
        TextButton(onClick = { ask.launch(PhotoLibrary.permissions) }, Modifier.padding(horizontal = 8.dp)) { Text("Let Headwind see more photos") }
    }
    Small("The page of an activity then offers the photos and videos on this phone that you took during it. Headwind asks for access to your photos for this. " +
        "A photo stays on your phone until you select it and tap Add. To see suggestions again that you dismissed, set this switch to off and then to on.", modifier = padding)
    if (refused) AlertDialog(
        onDismissRequest = { refused = false },
        title = { Text("Headwind cannot see your photos") },
        text = { Text("To get suggestions, let Headwind see your photos in the settings of your phone. Then set this switch to on again.") },
        confirmButton = {
            TextButton(onClick = {
                refused = false
                context.startActivity(Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", context.packageName, null)))
            }) { Text("Open settings") }
        },
        dismissButton = { TextButton(onClick = { refused = false }) { Text("Cancel") } },
    )
}
