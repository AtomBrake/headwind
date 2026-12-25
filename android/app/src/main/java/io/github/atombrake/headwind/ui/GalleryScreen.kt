package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.GridItemSpan
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.grid.rememberLazyGridState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.DateRange
import androidx.compose.material.icons.filled.FilterList
import androidx.compose.material.icons.filled.PhotoLibrary
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.GalleryPage
import io.github.atombrake.headwind.core.ListChoice
import io.github.atombrake.headwind.core.ListChoiceGroup
import io.github.atombrake.headwind.core.Session
import kotlinx.coroutines.launch

private const val PAGE = 60
/** The server's most in one page. */
private const val MOST = 100

/** The Activities list's way in. */
@Composable
internal fun GalleryRow(onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 14.dp).testTag("gallery-row"),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Icon(Icons.Filled.PhotoLibrary, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
        Text("Gallery", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
    }
}

/**
 * Every photo and video of your activities, the newest activity first, by month, with the filters of the web's Gallery page (GET /api/v1/gallery,
 * api 30). A tile opens the photo or video large, and from there its activity. [onDeleted]: an activity opened here was deleted. As GalleryView in
 * the iPhone app.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun GalleryScreen(onBack: () -> Unit, onDeleted: (String) -> Unit = {}) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var sport by rememberSaveable { mutableStateOf("") }
    var year by rememberSaveable { mutableStateOf("") }
    var show by rememberSaveable { mutableStateOf("") }
    var items by remember { mutableStateOf(emptyList<GalleryPage.Item>()) }
    /** The last first page: its counts and what the filters offer. Null until one came. */
    var first by remember { mutableStateOf<GalleryPage?>(null) }
    var after by remember { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var loading by remember { mutableStateOf(false) }
    var refreshing by remember { mutableStateOf(false) }
    /** The filters that [items] came with. */
    var loadedFor by remember { mutableStateOf<List<String>?>(null) }
    // By id, and with how many are shown, so that all of it is still there after the phone turns: the items themselves are loaded again
    var viewingId by rememberSaveable { mutableStateOf<Int?>(null) }
    var openedId by rememberSaveable { mutableStateOf<String?>(null) }
    var shown by rememberSaveable { mutableIntStateOf(0) }
    val grid = rememberLazyGridState()

    items.firstOrNull { it.activity.id == openedId }?.activity?.let { item ->
        ActivityDetailScreen(item, onBack = { openedId = null }, onDeleted = { id -> openedId = null; onDeleted(id) })
        return
    }

    suspend fun load(more: Boolean) {
        if (loading && more) return
        loading = true
        val asked = listOf(sport, year, show)
        fun current() = asked == listOf(sport, year, show)
        try {
            val filters = buildMap {
                if (sport.isNotEmpty()) put("sport", sport)
                if (year.isNotEmpty()) put("year", year)
                if (show.isNotEmpty()) put("show", show)
            }
            if (more) {
                val from = after ?: return
                val page = session.load<GalleryPage>("gallery", filters + mapOf("after" to from, "limit" to PAGE.toString()))
                if (!current() || after != from) return                        // the filters changed, or it was loaded again
                items = (items + page.items).distinctBy { it.photo.id }
                shown = items.size
                after = page.after
            } else {
                // As many as are shown when the same is loaded again, so that the grid stays where it is
                val want = if (loadedFor == null || loadedFor == asked) maxOf(PAGE, shown) else PAGE
                val top = session.load<GalleryPage>("gallery", filters + ("limit" to want.coerceAtMost(MOST).toString()))
                var all = top.items
                var next = top.after
                while (next != null && all.size < want) {
                    val page = session.load<GalleryPage>("gallery", filters + mapOf("after" to next, "limit" to (want - all.size).coerceAtMost(MOST).toString()))
                    all = all + page.items
                    next = page.after
                }
                if (!current()) return
                if (loadedFor != null && loadedFor != asked) grid.requestScrollToItem(0)
                items = all.distinctBy { it.photo.id }
                shown = items.size
                after = next
                first = top
                // One no longer offered is no filter: set back, so nothing is chosen in a menu that doesn't show it
                sport = top.sport.orEmpty()
                year = top.year.orEmpty()
                show = top.show.orEmpty()
                loadedFor = listOf(sport, year, show)
            }
            error = null
        } catch (e: AppError) {
            if (current()) error = e
        } finally {
            if (current()) loading = false
        }
    }

    LaunchedEffect(sport, year, show) { load(more = false) }           // and again on coming back from an activity: a photo may be gone
    val nearEnd by remember { derivedStateOf { grid.layoutInfo.let { it.totalItemsCount > 0 && (it.visibleItemsInfo.lastOrNull()?.index ?: 0) >= it.totalItemsCount - 12 } } }
    LaunchedEffect(grid) {                                              // not after an error: Try again does that
        snapshotFlow { nearEnd && after != null && !loading && error == null }.collect { if (it) load(more = true) }
    }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize().testTag("gallery-screen")) {
        TopAppBar(
            title = { Text("Gallery") },
            navigationIcon = { TextButton(onClick = onBack) { Text("Back") } },
            actions = {
                first?.takeIf { !it.sportChoices.isNullOrEmpty() }?.let { offered ->
                    ChoiceMenu("Sport", Icons.Filled.FilterList, "All sports", offered.sportChoices.orEmpty(), sport) { sport = it }
                    ChoiceMenu("Year", Icons.Filled.DateRange, "All years", one(offered.years.orEmpty().map { ListChoice(it, it) }), year) { year = it }
                    ChoiceMenu("Show", Icons.Filled.PhotoLibrary, "Photos and videos", one(offered.showChoices.orEmpty()), show) { show = it }
                }
            },
        )
        val failed = error
        val top = first
        when {
            items.isNotEmpty() && top != null -> PullToRefreshBox(refreshing, onRefresh = {
                scope.launch { refreshing = true; load(more = false); refreshing = false }
            }, modifier = Modifier.fillMaxSize()) {
                LazyVerticalGrid(
                    columns = GridCells.Adaptive(100.dp), state = grid, contentPadding = PaddingValues(horizontal = 16.dp, vertical = 8.dp),
                    horizontalArrangement = Arrangement.spacedBy(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp),
                    modifier = Modifier.fillMaxSize().testTag("gallery"),
                ) {
                    item(key = "count", span = { GridItemSpan(maxLineSpan) }) {
                        Text(GalleryPage.counted(top.photos ?: 0, top.videos ?: 0), style = MaterialTheme.typography.bodyMedium,
                            color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    GalleryPage.months(items).forEach { month ->
                        item(key = "month-${month.key}", span = { GridItemSpan(maxLineSpan) }, contentType = "month") {
                            Text(ActivityDates.month(month.key), Modifier.padding(top = 8.dp), style = MaterialTheme.typography.titleMedium)
                        }
                        items(month.items, key = { it.photo.id }, contentType = { "tile" }) { item -> Tile(item, session) { viewingId = item.photo.id } }
                    }
                    if (failed != null) item(key = "error", span = { GridItemSpan(maxLineSpan) }) {
                        Column(Modifier.fillMaxWidth(), horizontalAlignment = Alignment.CenterHorizontally) {
                            Text(failed.message, color = MaterialTheme.colorScheme.error)
                            TextButton(onClick = { scope.launch { load(more = after != null) } }) { Text("Try again") }
                        }
                    } else if (after != null) item(key = "loading", span = { GridItemSpan(maxLineSpan) }) {
                        Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
                    }
                }
            }
            failed != null -> CenterMessage {
                Text("Could not load the gallery")
                Text(failed.message, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = { scope.launch { load(more = false) } }) { Text("Try again") }
            }
            top == null || loading -> CenterMessage { CircularProgressIndicator() }
            top.sportChoices.isNullOrEmpty() -> CenterMessage {
                Text("No photos yet")
                Text("Open an activity to add photos. Photos and videos that you add on the web, or from a Strava export, also show here.",
                    color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            else -> CenterMessage {
                Text("Nothing matches these filters")
                Button(onClick = { sport = ""; year = ""; show = "" }) { Text("Show them all") }
            }
        }
    }

    items.firstOrNull { it.photo.id == viewingId }?.let { item ->
        AlertDialog(
            onDismissRequest = { viewingId = null },
            title = { Text(item.photo.caption?.takeIf { it.isNotBlank() } ?: if (item.photo.isVideo) "Video" else "Photo") },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp), modifier = Modifier.testTag("gallery-viewer")) {
                    // Lower on a phone on its side, so that the activity's name below it still shows
                    if (item.photo.isVideo) Box(Modifier.weight(1f, fill = false)) { AuthenticatedVideo(item.photo.url, session) }
                    else AuthenticatedPhoto(item.photo.url, session, Modifier.fillMaxWidth().weight(1f, fill = false).height(360.dp), ContentScale.Fit)
                    Text(listOf(item.activity.title, ActivityDates.short(item.activity.date)).filter { it.isNotEmpty() }.joinToString(" · "),
                        style = MaterialTheme.typography.bodyMedium)
                }
            },
            confirmButton = { TextButton(onClick = { viewingId = null }) { Text("Close") } },
            dismissButton = { TextButton(onClick = { viewingId = null; openedId = item.activity.id }) { Text("Open the activity") } },
        )
    }
}

private fun one(choices: List<ListChoice>) = listOf(ListChoiceGroup("", choices))

@Composable
private fun Tile(item: GalleryPage.Item, session: Session, onClick: () -> Unit) {
    val name = item.activity.title
    val thumb = item.photo.thumbUrl
    val said = item.photo.caption?.takeIf { it.isNotBlank() } ?: "${if (item.photo.isVideo) "Video" else "Photo"} from $name"
    Column(Modifier.clickable(onClick = onClick).semantics { contentDescription = said }.testTag(if (item.photo.isVideo) "gallery-video" else "gallery-photo")) {
        val shape = Modifier.fillMaxWidth().aspectRatio(1f).clip(RoundedCornerShape(8.dp))
        if (thumb == null) VideoTile(item.photo.url, session, shape) else AuthenticatedPhoto(thumb, session, shape)
        Row(Modifier.padding(top = 4.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(4.dp)) {
            Icon(sportIcon(item.activity.sport), contentDescription = null, Modifier.size(14.dp), tint = MaterialTheme.colorScheme.primary)
            Text(name, style = MaterialTheme.typography.labelMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
        }
        Text(ActivityDates.short(item.activity.date), style = MaterialTheme.typography.labelSmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
