package io.github.atombrake.headwind.ui

import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.Sort
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.FilterList
import androidx.compose.material.icons.filled.Flag
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.material3.pulltorefresh.PullToRefreshBox
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.SegmentList
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.launch

/** The Activities list's way in. */
@Composable
internal fun SegmentsRow(onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 14.dp).testTag("segments-row"),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Icon(Icons.Filled.Flag, contentDescription = null, tint = MaterialTheme.colorScheme.primary)
        Text("Segments", style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary)
    }
}

/**
 * Every segment of one sport (GET /api/v1/segments, api 43), as the web's Segments page lists them: your efforts, your best time, and who is the
 * fastest. Each opens its screen ([SegmentScreen]), also one with no efforts, which says why it has none. The web has the map, makes segments,
 * and exports and imports them. As SegmentsView in the iPhone app.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun SegmentsScreen(onBack: () -> Unit) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var list by remember { mutableStateOf<SegmentList?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    /** The sport that you picked; "" until then, and the server opens on one that has segments. */
    var sport by rememberSaveable { mutableStateOf("") }
    /** "" for every effort, or "bike" or "ebike": sent as ?only=. */
    var only by rememberSaveable { mutableStateOf("") }
    var order by rememberSaveable { mutableStateOf(SegmentList.Order.Newest) }
    var opened by rememberSaveable { mutableStateOf<Int?>(null) }
    var refreshing by remember { mutableStateOf(false) }
    val find = rememberTextFieldState()
    val rows = rememberLazyListState()              // before the segment that opens in place of the list, thus Back finds the same row

    opened?.let { id ->
        SegmentScreen(id, list?.segments?.firstOrNull { it.id == id }?.name ?: "Segment", list?.only.orEmpty(), onBack = { opened = null })
        return
    }

    suspend fun load() {
        val asked = sport to only
        try {
            val page = session.load<SegmentList>("segments", buildMap {
                if (sport.isNotEmpty()) put("sport", sport)
                if (only.isNotEmpty()) put("only", only)
            })
            if (asked != sport to only) return
            list = page
            error = null
        } catch (e: AppError) {
            if (asked == sport to only) error = e
        }
    }
    LaunchedEffect(sport, only) { load() }          // and again on Back from a segment
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text("Segments") },
            navigationIcon = { TextButton(onClick = onBack) { Text("Back") } },
            actions = {
                list?.let { page ->
                    PickMenu("Sport", Icons.Filled.FilterList, page.sports.map { it.key to "${it.icon} ${it.label} (${it.count})" }, page.sport) { sport = it }
                    PickMenu("Sort by", Icons.AutoMirrored.Filled.Sort, SegmentList.Order.entries.map { it.name to it.label }, order.name) {
                        order = SegmentList.Order.valueOf(it)
                    }
                }
            },
        )
        val page = list
        if (page == null) { NotLoaded(error, ::load); return@Column }
        OutlinedTextField(
            state = find,
            lineLimits = TextFieldLineLimits.SingleLine,
            placeholder = { Text("Part of a name") },
            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
            trailingIcon = {
                if (find.text.isNotEmpty()) IconButton(onClick = { find.clearText() }) { Icon(Icons.Filled.Clear, contentDescription = "Clear") }
            },
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).testTag("segment-search"),
        )
        if (page.sport == "ride" && page.segments.isNotEmpty()) Box(Modifier.padding(horizontal = 16.dp, vertical = 4.dp)) {
            Segmented(listOf("" to "All", "bike" to "Bike", "ebike" to "E-bike"), only) { only = it }
        }
        val shown = page.shown(find.text.toString(), order)
        PullToRefreshBox(refreshing, { scope.launch { refreshing = true; load(); refreshing = false } }, Modifier.fillMaxSize()) {
            LazyColumn(Modifier.fillMaxSize().testTag("segment-list"), rows) {
                error?.let { item { Text("Could not refresh: ${it.message}", Modifier.padding(16.dp), color = MaterialTheme.colorScheme.error) } }
                if (shown.isEmpty()) item {
                    Box(Modifier.fillParentMaxSize()) {
                        CenterMessage {
                            val none = page.segments.isEmpty()
                            Text(if (none) "No segments yet" else "Nothing found", style = MaterialTheme.typography.titleMedium)
                            if (none) Text("To make a segment, open an activity that has a map on the web.", color = MaterialTheme.colorScheme.onSurfaceVariant)
                        }
                    }
                }
                items(shown, key = { it.id }) { s ->
                    SegmentListRow(s, page.sport, session.units) { opened = s.id }
                    HorizontalDivider()
                }
            }
        }
    }
}

@Composable
private fun PickMenu(name: String, icon: androidx.compose.ui.graphics.vector.ImageVector, choices: List<Pair<String, String>>, chosen: String, onPick: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }) { Icon(icon, contentDescription = name) }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            choices.forEach { (key, label) -> MenuChoice(label, key == chosen, null) { onPick(key); open = false } }
        }
    }
}

/** "1.20 km · 3 efforts · PR 2 Oct 26". */
internal fun segmentDetails(s: SegmentList.Item, sport: String, units: Units): String = listOfNotNull(
    s.distanceM?.takeIf { it > 0 }?.let { if (sport == "swim") units.distance(it, Sport.OpenWaterSwim) else units.segmentDistance(it) },
    if (s.efforts == 1) "1 effort" else "${s.efforts} efforts",
    s.prDate?.let { "PR ${ActivityDates.short(it)}" },
).joinToString(" · ")

/** Whose it is and who is the fastest; null for neither. */
internal fun segmentPeople(s: SegmentList.Item): String? =
    listOfNotNull(s.heldLabel, s.fastest.takeIf { it.isNotEmpty() }?.let { "Fastest: ${it.joinToString(", ")}" }).joinToString(" · ").ifEmpty { null }

@Composable
private fun SegmentListRow(s: SegmentList.Item, sport: String, units: Units, onClick: () -> Unit) {
    val faint = MaterialTheme.colorScheme.onSurfaceVariant
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 10.dp).testTag("segment-list-row"),
        verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
        Column(Modifier.weight(1f)) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(s.name, Modifier.weight(1f, fill = false), style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
                if (s.private) Icon(Icons.Filled.Lock, contentDescription = "Private", Modifier.size(14.dp), tint = faint)
            }
            Text(segmentDetails(s, sport, units), style = MaterialTheme.typography.bodyMedium, color = faint, maxLines = 1, overflow = TextOverflow.Ellipsis)
            segmentPeople(s)?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = faint, maxLines = 1, overflow = TextOverflow.Ellipsis) }
        }
        s.bestS?.let { Text(Units.clock(it), style = MaterialTheme.typography.titleSmall, color = MaterialTheme.colorScheme.primary) }
    }
}
