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
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.derivedStateOf
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Session
import io.github.atombrake.headwind.core.ToCheckPage
import kotlinx.coroutines.launch

private const val PAGE = 30

/** How many of your activities have something to check; 0 when it can't be told (an older server has no such list). */
internal suspend fun toCheckCount(session: Session): Int =
    try { session.load<ToCheckPage>("findings", mapOf("limit" to "0")).total } catch (_: AppError) { 0 }

/** The Activities list's way in. */
@Composable
internal fun ToCheckRow(count: Int, onClick: () -> Unit) {
    Text("$count ${if (count == 1) "activity" else "activities"} to check", style = MaterialTheme.typography.titleSmall,
        color = MaterialTheme.colorScheme.primary,
        modifier = Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 14.dp).testTag("to-check"))
}

/**
 * Your activities with something to check, newest first (GET /api/v1/findings, api 17), of one kind of check ("climb", "uplift", "looks_wrong",
 * "sport", "merged_gear") or, with null, of every kind, with a line for each to open it alone. A row says what was found and opens the
 * activity, whose page asks. As ToCheckView in the iPhone app.
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ToCheckScreen(kind: String?, onBack: () -> Unit) {
    val session = LocalSession.current
    val scope = rememberCoroutineScope()
    var items by remember(kind) { mutableStateOf<List<ToCheckPage.Item>>(emptyList()) }
    var counts by remember(kind) { mutableStateOf<List<ToCheckPage.Count>>(emptyList()) }
    var total by remember(kind) { mutableStateOf<Int?>(null) }
    var error by remember(kind) { mutableStateOf<AppError?>(null) }
    var loading by remember(kind) { mutableStateOf(false) }
    var opened by remember { mutableStateOf<ActivityItem?>(null) }
    var openedKind by remember { mutableStateOf<String?>(null) }
    val listState = rememberLazyListState()

    openedKind?.let { one ->
        ToCheckScreen(one, onBack = { openedKind = null })
        return
    }
    opened?.let { item ->
        ActivityDetailScreen(item, onBack = { opened = null }, onDeleted = { opened = null })
        return
    }

    suspend fun load(more: Boolean) {
        if (loading) return
        loading = true
        try {
            // As many as are shown when loading again, so the list stays where it is (100 is the server's most)
            val limit = if (more) PAGE else items.size.coerceIn(PAGE, 100)
            val page = session.load<ToCheckPage>("findings", buildMap {
                put("offset", (if (more) items.size else 0).toString())
                put("limit", limit.toString())
                kind?.let { put("kind", it) }
            })
            items = if (more) (items + page.items).distinctBy { it.id } else page.items
            counts = page.counts
            total = page.total
            error = null
        } catch (e: AppError) {
            error = e
        } finally {
            loading = false
        }
    }

    LaunchedEffect(kind) { load(more = false) }                 // and again on coming back from an activity: it may be answered now
    val nearEnd by remember { derivedStateOf { listState.layoutInfo.let { (it.visibleItemsInfo.lastOrNull()?.index ?: 0) >= it.totalItemsCount - 2 } } }
    LaunchedEffect(listState) { snapshotFlow { nearEnd }.collect { if (it && items.isNotEmpty() && items.size < (total ?: 0)) load(more = true) } }
    BackHandler(onBack = onBack)

    Column(Modifier.fillMaxSize()) {
        TopAppBar(title = { Text("To check") }, navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
        val failed = error
        when {
            items.isNotEmpty() -> LazyColumn(state = listState, modifier = Modifier.fillMaxSize().testTag("to-check-list")) {
                if (kind == null && counts.size > 1) items(counts, key = { "kind-${it.kind}" }) { c ->
                    Text(c.text, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.primary,
                        modifier = Modifier.fillMaxWidth().clickable { openedKind = c.kind }.padding(horizontal = 16.dp, vertical = 10.dp).testTag("to-check-kind-${c.kind}"))
                    HorizontalDivider()
                } else counts.firstOrNull { it.kind == kind }?.let { c ->
                    item(key = "header") { Text(c.text, Modifier.padding(16.dp), style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
                }
                items(items, key = { it.id }) { item ->
                    ItemRow(item) { opened = item.activity }
                    HorizontalDivider(Modifier.padding(start = 58.dp))
                }
                if (loading) item(key = "loading") {
                    Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
                }
            }
            failed != null -> CenterMessage {
                Text("Couldn't load what's to check")
                Text(failed.message, color = MaterialTheme.colorScheme.onSurfaceVariant)
                Button(onClick = { scope.launch { load(more = false) } }) { Text("Try again") }
            }
            total == null -> CenterMessage { CircularProgressIndicator() }
            else -> CenterMessage { Text("Nothing to check"); Text("Every question has been answered.", color = MaterialTheme.colorScheme.onSurfaceVariant) }
        }
    }
}

@Composable
private fun ItemRow(item: ToCheckPage.Item, onClick: () -> Unit) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 10.dp).testTag("to-check-row"),
        horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Icon(sportIcon(item.sport), contentDescription = item.label ?: item.sport ?: "Activity", tint = MaterialTheme.colorScheme.primary,
            modifier = Modifier.size(30.dp))
        Column(Modifier.weight(1f)) {
            Text(item.activity.title, style = MaterialTheme.typography.titleMedium, maxLines = 1)
            item.findings.forEach { f ->
                Text(f.title, style = MaterialTheme.typography.bodyMedium)
                f.says?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant) }
            }
        }
        Text(ActivityDates.short(item.date), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}
