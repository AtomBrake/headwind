package io.github.atombrake.headwind.ui

import android.content.res.Resources
import android.graphics.Bitmap
import android.graphics.BitmapShader
import android.graphics.Canvas
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.Shader
import android.graphics.drawable.BitmapDrawable
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxScope
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.offset
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.dp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.compose.ui.window.Dialog
import androidx.compose.ui.window.DialogProperties
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Session
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import org.osmdroid.events.MapEventsReceiver
import org.osmdroid.util.GeoPoint
import org.osmdroid.views.MapView
import org.osmdroid.views.overlay.MapEventsOverlay
import org.osmdroid.views.overlay.Marker
import org.osmdroid.views.overlay.Polyline
import kotlin.math.roundToInt

// An activity's photos and videos on its map (PhotoPin and PlacePhotoSheet in ios/Headwind/Activities/ActivityPhotos.swift).

private const val PIN_DP = 34

/** Those with a place, each with its thumbnail once that's here: null for a video until then, or if it has none. A friend's photo that isn't available now is
 * left out until a refresh ([loads]) finds it. */
@Composable
internal fun rememberPins(photos: List<ActivityDetail.Photo>, session: Session, loads: Int = 0): List<Pair<ActivityDetail.Photo, Bitmap?>> {
    var pins by remember { mutableStateOf(emptyList<Pair<ActivityDetail.Photo, Bitmap?>>()) }
    val thumbs = remember { mutableMapOf<String, Bitmap>() }
    LaunchedEffect(photos, loads) {
        val placed = photos.filter { it.lat != null && it.lng != null }
        fun known() = withThumbs(placed, thumbs)
        pins = known()
        for (photo in placed) {
            val url = photo.thumbUrl?.takeIf { it !in thumbs } ?: continue
            val bytes = try { session.call { it.data(url.removePrefix("/api/v1/")) } } catch (_: AppError) { continue }
            withContext(Dispatchers.Default) { decodeAtMost(bytes, 256) }?.let { thumbs[url] = it }
            pins = known()
        }
    }
    return pins
}

/** Those that a map can show now: a photo waits for its thumbnail, and a video is a ▶ until then. */
internal fun <T> withThumbs(placed: List<ActivityDetail.Photo>, thumbs: Map<String, T>): List<Pair<ActivityDetail.Photo, T?>> =
    placed.mapNotNull { p -> thumbs[p.thumbUrl.orEmpty()].let { if (it != null || p.isVideo || p.thumbUrl == null) p to it else null } }

/** The thumbnail in a white ring, as on the web, with a ▶ over a video's; the ▶ alone for one without. */
private fun pinPicture(thumb: Bitmap?, video: Boolean, accent: Int, resources: Resources, dp: Int = PIN_DP): BitmapDrawable {
    val side = (dp * resources.displayMetrics.density).roundToInt()
    val ring = side / 17f
    val out = Bitmap.createBitmap(side, side, Bitmap.Config.ARGB_8888)
    val middle = side / 2f
    val paint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    Canvas(out).apply {
        drawCircle(middle, middle, middle, paint.apply { color = android.graphics.Color.WHITE })
        if (thumb == null) {
            drawCircle(middle, middle, middle - ring, paint.apply { color = accent })
        } else {
            val scale = side / minOf(thumb.width, thumb.height).toFloat()
            paint.shader = BitmapShader(thumb, Shader.TileMode.CLAMP, Shader.TileMode.CLAMP).apply {
                setLocalMatrix(Matrix().apply { setScale(scale, scale); postTranslate((side - thumb.width * scale) / 2, (side - thumb.height * scale) / 2) })
            }
            drawCircle(middle, middle, middle - ring, paint)
            paint.shader = null
            if (video) drawCircle(middle, middle, side * 0.32f, paint.apply { color = 0x80000000.toInt() })
        }
        if (video) {
            val r = side * 0.2f
            drawPath(Path().apply { moveTo(middle - r * 0.7f, middle - r); lineTo(middle + r, middle); lineTo(middle - r * 0.7f, middle + r); close() },
                paint.apply { color = android.graphics.Color.WHITE })
        }
    }
    return BitmapDrawable(resources, out)
}

private val ActivityDetail.Photo.spoken get() = caption?.takeIf { it.isNotBlank() } ?: if (isVideo) "Video" else "Photo"

/** The pins of a map with tiles, over its lines. */
internal class PhotoPins {
    private var markers = emptyList<Marker>()
    private var shown: Any? = null

    fun show(map: MapView, pins: List<Pair<ActivityDetail.Photo, Bitmap?>>, accent: Color, dp: Int = PIN_DP, alpha: Float = 1f, onOpen: (ActivityDetail.Photo) -> Unit) {
        if (shown == pins) return
        shown = pins
        map.overlays.removeAll(markers)
        markers = pins.map { (photo, thumb) ->
            Marker(map).apply {
                position = GeoPoint(photo.lat!!, photo.lng!!)
                setAnchor(Marker.ANCHOR_CENTER, Marker.ANCHOR_CENTER)
                icon = pinPicture(thumb, photo.isVideo, accent.toArgb(), map.resources, dp)
                title = photo.spoken
                this.alpha = alpha
                setOnMarkerClickListener { _, _ -> onOpen(photo); true }
            }
        }
        map.overlays.addAll(markers)
        map.invalidate()
    }
}

/** The pins of a Zwift world's map, placed by its own scale. */
@Composable
internal fun BoxScope.ZwiftPins(view: ZwiftView, pins: List<Pair<ActivityDetail.Photo, Bitmap?>>, onOpen: (ActivityDetail.Photo) -> Unit) {
    val half = with(LocalDensity.current) { (PIN_DP / 2).dp.toPx() }
    pins.forEach { (photo, thumb) ->
        val at = view.screen(Mercator.of(photo.lat!!, photo.lng!!))
        val pin = Modifier.offset { IntOffset((at.x - half).roundToInt(), (at.y - half).roundToInt()) }.size(PIN_DP.dp).clip(CircleShape)
            .background(Accent).border(2.dp, Color.White, CircleShape).clickable { onOpen(photo) }
            .semantics { contentDescription = photo.spoken }.testTag("photo-pin")
        Box(pin, androidx.compose.ui.Alignment.Center) {
            if (thumb != null) Image(thumb.asImageBitmap(), contentDescription = null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop)
            if (photo.isVideo) Text("▶", if (thumb == null) Modifier else Modifier.background(Color.Black.copy(alpha = 0.5f), CircleShape).padding(horizontal = 4.dp), color = Color.White)
        }
    }
}

/**
 * Put a photo on the activity's map by hand, as 📍 on the web's activity page does: the track, the other photos' pins, and a tap where it was taken.
 * Save sends it ([save] with its latitude and longitude); Remove it from the map clears it (null).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
internal fun PlacePhotoDialog(
    track: List<List<Double>>, photo: ActivityDetail.Photo, others: List<ActivityDetail.Photo>, session: Session, onClose: () -> Unit,
    save: (Pair<Double, Double>?) -> Unit,
) {
    val accent = Accent
    val placed = photo.lat != null && photo.lng != null
    var chosen by remember { mutableStateOf<Pair<Double, Double>?>(null) }
    val otherPins = rememberPins(others, session)
    val at = chosen ?: if (placed) photo.lat!! to photo.lng!! else null
    val own = rememberPins(listOf(photo.copy(lat = 0.0, lng = 0.0)), session)           // its picture, wherever it goes
    val beside = remember { PhotoPins() }
    val here = remember { PhotoPins() }
    Dialog(onDismissRequest = onClose, properties = DialogProperties(usePlatformDefaultWidth = false)) {
        Surface(Modifier.fillMaxSize().testTag("place-photo")) {
            Column {
                TopAppBar(
                    title = { Text(if (placed) "Move on the map" else "Place on the map") },
                    navigationIcon = { TextButton(onClick = onClose) { Text("Cancel") } },
                    actions = { TextButton(onClick = { save(chosen); onClose() }, enabled = chosen != null, modifier = Modifier.testTag("save-place")) { Text("Save") } },
                )
                Text("Tap the map where ${photo.caption?.takeIf { it.isNotBlank() }?.let { "“$it”" } ?: "this ${photo.noun}"} was taken.",
                    Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 8.dp), style = MaterialTheme.typography.bodyMedium)
                Box(Modifier.weight(1f)) {
                    AndroidView(
                        modifier = Modifier.fillMaxSize().clipToBounds().testTag("place-map"),     // osmdroid draws over what is around it
                        factory = { ctx ->
                            val points = track.mapNotNull { if (it.size >= 2) GeoPoint(it[0], it[1]) else null }
                            MapView(ctx).apply {
                                useHeadwindTiles()
                                overlays.add(MapEventsOverlay(object : MapEventsReceiver {
                                    override fun singleTapConfirmedHelper(p: GeoPoint): Boolean { chosen = p.latitude to p.longitude; return true }
                                    override fun longPressHelper(p: GeoPoint) = false
                                }))
                                overlays.add(Polyline().apply {
                                    setPoints(points)
                                    outlinePaint.color = accent.toArgb()
                                    outlinePaint.strokeWidth = 4 * ctx.resources.displayMetrics.density
                                    setOnClickListener { _, _, _ -> false }             // a tap on the line places it there
                                })
                                if (points.isNotEmpty()) fitTo(points)
                            }
                        },
                        update = { map ->
                            // A tap on another photo's pin is a place too
                            beside.show(map, otherPins, accent, 26, 0.6f) { chosen = it.lat!! to it.lng!! }
                            here.show(map, at?.let { (lat, lng) -> listOf(photo.copy(lat = lat, lng = lng) to own.firstOrNull()?.second) }.orEmpty(), accent) {}
                        },
                        onRelease = { it.onDetach() },
                    )
                }
                MapCredit()
                if (placed) TextButton(onClick = { save(null); onClose() }, Modifier.padding(8.dp).testTag("remove-place")) { Text("Remove it from the map", color = MaterialTheme.colorScheme.error) }
            }
        }
    }
}
