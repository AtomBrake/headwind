package io.github.atombrake.headwind.ui

import android.content.ActivityNotFoundException
import android.content.Context
import android.content.Intent
import androidx.activity.compose.BackHandler
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.KeyboardArrowRight
import androidx.compose.material.icons.filled.Checklist
import androidx.compose.material.icons.filled.Info
import androidx.compose.material.icons.filled.Newspaper
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Warning
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Badge
import androidx.compose.material3.Card
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.material3.TopAppBar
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
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.net.toUri
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.NewsItem
import io.github.atombrake.headwind.core.Notice
import io.github.atombrake.headwind.core.NoticeDestination
import io.github.atombrake.headwind.core.NoticeList
import io.github.atombrake.headwind.core.NoticeStore
import kotlinx.coroutines.launch

private val Notice.icon: ImageVector
    get() = when (level) {
        "broken" -> Icons.Filled.Warning
        "person" -> Icons.Filled.Person
        "news" -> Icons.Filled.Newspaper
        "todo" -> Icons.Filled.Checklist
        else -> Icons.Filled.Info
    }

/** The web bar's colours: red for something that stopped, amber for what waits, the accent for news and the rest. */
@Composable
private fun Notice.tint(): Color = when {
    hidden -> MaterialTheme.colorScheme.onSurfaceVariant
    level == "broken" -> MaterialTheme.colorScheme.error
    level == "person" || level == "todo" -> Color(0xFFE08A00)
    else -> MaterialTheme.colorScheme.primary
}

internal fun openWeb(context: Context, url: String) {
    try {
        context.startActivity(Intent(Intent.ACTION_VIEW, url.toUri()))
    } catch (_: ActivityNotFoundException) {
        // No browser: nothing to open it with.
    }
}

/** The most urgent notice and how many more there are, at the top of Today: the web bar's line. Tapping it opens them all. */
@Composable
fun NoticesCard(list: NoticeList, onOpen: () -> Unit) {
    val first = list.waiting.firstOrNull() ?: return
    Card(onClick = onOpen, modifier = Modifier.fillMaxWidth().testTag("notices-card")) {
        Row(Modifier.padding(16.dp), verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
            Icon(first.icon, contentDescription = null, tint = first.tint())
            Text(first.text, Modifier.weight(1f), maxLines = 2, overflow = TextOverflow.Ellipsis)
            if (list.count > 1) Text("+${list.count - 1} more", style = MaterialTheme.typography.labelMedium)
            Icon(Icons.AutoMirrored.Filled.KeyboardArrowRight, contentDescription = null)
        }
    }
}

/** Everything waiting for the athlete, as the web dashboard lists it, with what was put away below and the news behind **All news**. */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun NoticesScreen(store: NoticeStore, onBack: () -> Unit) {
    val session = LocalSession.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var showNews by rememberSaveable { mutableStateOf(false) }
    var toCheck by rememberSaveable { mutableStateOf<String?>(null) }
    var error by remember { mutableStateOf<AppError?>(null) }
    val list = store.list

    fun attempt(work: suspend () -> Unit) {
        scope.launch { try { work() } catch (e: AppError) { error = e } }
    }

    fun open(item: NewsItem) = attempt {
        val path = store.open(item)
        val server = session.pairing?.server ?: return@attempt
        when (val to = NoticeDestination.ofNewsPage(path, session.isOn(Feature.Goals), server)) {
            is NoticeDestination.Web -> openWeb(context, to.url)
            NoticeDestination.Goals -> onBack()
            else -> Unit
        }
    }

    fun open(notice: Notice) {
        val server = session.pairing?.server ?: return
        when (val to = NoticeDestination.of(notice, list ?: return, server)) {
            NoticeDestination.News -> showNews = true
            is NoticeDestination.Item -> open(to.item)
            is NoticeDestination.ToCheck -> toCheck = to.kind
            is NoticeDestination.Web -> openWeb(context, to.url)
            else -> Unit
        }
    }

    toCheck?.let { kind ->
        ToCheckScreen(kind, onBack = { toCheck = null })
        return
    }

    LaunchedEffect(Unit) { store.load() }                       // and again on coming back from To check: fewer may be waiting
    BackHandler { if (showNews) showNews = false else onBack() }

    Column(Modifier.fillMaxSize()) {
        if (showNews) {
            TopAppBar(
                title = { Text("News") },
                navigationIcon = { TextButton(onClick = { showNews = false }) { Text("Back") } },
                actions = {
                    if ((list?.unseen ?: 0) > 0) TextButton(onClick = { attempt { store.dismissNews() } }) { Text("Dismiss") }
                },
            )
            LazyColumn(Modifier.fillMaxSize()) {
                items(list?.news.orEmpty(), key = { it.id }) { item ->
                    NewsRow(item) { open(item) }
                    HorizontalDivider()
                }
            }
        } else {
            TopAppBar(title = { Text("Notices") }, navigationIcon = { TextButton(onClick = onBack) { Text("Back") } })
            if (list == null || (list.notices.isEmpty() && list.news.isEmpty())) {
                CenterMessage { Text("Nothing waiting"); Text("What needs you, and what has happened, is listed here.") }
            } else LazyColumn(Modifier.fillMaxSize()) {
                items(list.waiting, key = { it.key }) { n ->
                    NoticeRow(n, onOpen = { open(n) }, onAway = { attempt { store.putAway(n.key, n.away.mark) } })
                    HorizontalDivider()
                }
                if (list.putAway.isNotEmpty()) {
                    item {
                        SectionTitle("Put away")
                        Text("Each comes back when there's more waiting than when you put it away, or after a day if something has stopped working.", Modifier.padding(horizontal = 16.dp),
                            style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                    items(list.putAway, key = { it.key }) { n ->
                        NoticeRow(n, onOpen = { open(n) }, onAway = null)
                        HorizontalDivider()
                    }
                }
                if (list.news.isNotEmpty()) item {
                    Row(Modifier.fillMaxWidth().clickable { showNews = true }.padding(16.dp).testTag("all-news"), Arrangement.SpaceBetween) {
                        Text("All news")
                        if (list.unseen > 0) Text("${list.unseen} new", color = MaterialTheme.colorScheme.onSurfaceVariant)
                    }
                }
            }
        }
    }
    error?.let { NoticeError(it) { error = null } }
}

@Composable
private fun NoticeRow(notice: Notice, onOpen: () -> Unit, onAway: (() -> Unit)?) {
    Row(Modifier.fillMaxWidth().clickable(onClick = onOpen).padding(16.dp), horizontalArrangement = Arrangement.spacedBy(12.dp)) {
        Icon(notice.icon, contentDescription = null, tint = notice.tint())
        Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(4.dp)) {
            Text(notice.text)
            if (notice.hint.isNotEmpty()) {
                Text(notice.hint, style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (notice.action.url != null) {
                    OutlinedButton(onClick = onOpen, Modifier.testTag("notice-open-${notice.key}")) { Text(notice.action.label) }
                }
                if (onAway != null) TextButton(onClick = onAway, Modifier.testTag("notice-away-${notice.key}")) { Text(notice.away.label) }
            }
        }
    }
}

@Composable
private fun NewsRow(item: NewsItem, onOpen: () -> Unit) {
    Column(Modifier.fillMaxWidth().clickable(onClick = onOpen).padding(16.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(item.title, Modifier.weight(1f), fontWeight = if (item.seen) null else FontWeight.SemiBold)
            if (!item.seen) Badge(containerColor = MaterialTheme.colorScheme.primary) { Text("New") }
        }
        Text(item.body, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(item.shownAt(), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** Settings' line for a newer Headwind: the update notice, with its link and Not now. */
@Composable
fun UpdateRow(notice: Notice, store: NoticeStore) {
    val session = LocalSession.current
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var error by remember { mutableStateOf<AppError?>(null) }
    NoticeRow(
        notice,
        onOpen = {
            val page = notice.action.url?.let { NoticeDestination.page(it, notice.action.external, session.pairing?.server.orEmpty()) }
            page?.let { openWeb(context, it) }
        },
        onAway = { scope.launch { try { store.putAway(notice.key, notice.away.mark) } catch (e: AppError) { error = e } } },
    )
    error?.let { NoticeError(it) { error = null } }
}

@Composable
private fun NoticeError(error: AppError, onClose: () -> Unit) {
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text("That didn't work") },
        text = { Text(error.message) },
        confirmButton = { TextButton(onClick = onClose) { Text("OK") } },
    )
}
