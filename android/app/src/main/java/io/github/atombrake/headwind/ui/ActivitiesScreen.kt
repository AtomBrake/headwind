package io.github.atombrake.headwind.ui

import android.content.Context
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.clickable
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.lazy.rememberLazyListState
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.clearText
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.layout.heightIn
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Build
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.FilterList
import androidx.compose.material.icons.filled.Group
import androidx.compose.material.icons.filled.Groups
import androidx.compose.material.icons.filled.People
import androidx.compose.material.icons.filled.Person
import androidx.compose.material.icons.filled.Public
import androidx.compose.material.icons.filled.Search
import androidx.compose.material.icons.filled.WifiOff
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.ExperimentalMaterial3Api
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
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
import androidx.compose.ui.graphics.vector.ImageVector
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import io.github.atombrake.headwind.core.ActivityDates
import io.github.atombrake.headwind.core.ActivityItem
import io.github.atombrake.headwind.core.ActivityPage
import io.github.atombrake.headwind.core.ActivityPath
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.FriendList
import io.github.atombrake.headwind.core.ListChoice
import io.github.atombrake.headwind.core.ListChoiceGroup
import io.github.atombrake.headwind.core.Sport
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.keeping
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

private const val PAGE_SIZE = 30

/** The sport filter's choices, as the iPhone's: a stat group or a sport, sent as ?group=. */
private val sportFilters = listOf("" to "Every sport", "ride" to "Rides", "foot" to "On foot", "swim" to "Swims",
    "Strength" to "Strength", "HIIT" to "HIIT", "Yoga" to "Yoga")

/**
 * Every activity on the server, of every sport, newest first (GET /api/v1/activities, a page at a time), with a sport filter, search, Gear,
 * Done with and Zwift world menus (what they offer comes with the first page), and a Whose picker for a friend's activities or everyone's together (ios/Headwind/Activities/ActivitiesView.swift).
 */
@OptIn(ExperimentalMaterial3Api::class)
@Composable
fun ActivitiesScreen() {
    val session = LocalSession.current
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("ui", Context.MODE_PRIVATE) }
    val scope = rememberCoroutineScope()

    // Replaced whole, never changed in place: a list that gets shorter between two frames stops the app
    var items by remember { mutableStateOf(emptyList<ActivityItem>()) }
    // Saved, thus the activity stays open when the phone turns, or changes between light and dark
    var selectedActivity by rememberSaveable(stateSaver = jsonSaver(ActivityItem.serializer())) { mutableStateOf<ActivityItem?>(null) }
    var total by remember { mutableIntStateOf(0) }
    var error by remember { mutableStateOf<AppError?>(null) }
    var loading by remember { mutableStateOf(false) }
    var refreshing by remember { mutableStateOf(false) }
    // The state-based text field: the value-and-callback one can drop or reorder characters typed quickly.
    val search = rememberTextFieldState()
    val query = search.text.toString()
    var group by rememberSaveable { mutableStateOf("") }
    /** The Gear, Done with and Zwift world menus' choices, sent as ?gear=, ?with= and ?world=, "" for none; and what they offer, as the last first page said. */
    var gear by rememberSaveable { mutableStateOf("") }
    var with by rememberSaveable { mutableStateOf("") }
    var world by rememberSaveable { mutableStateOf("") }
    var gearChoices by remember { mutableStateOf<List<ListChoiceGroup>>(emptyList()) }
    var withChoices by remember { mutableStateOf<List<ListChoice>>(emptyList()) }
    var worldChoices by remember { mutableStateOf<List<ListChoice>>(emptyList()) }
    /** "" for your own, a friend's rider id, or "all": sent as ?rider=. Kept between launches, as the iPhone keeps it, with
     *  the server it was chosen on: a friend's id means someone else, or no one, on another. */
    val server = remember { session.pairing?.server }
    var whose by remember {
        mutableStateOf(prefs.getString("activities-whose", "").orEmpty().takeIf { prefs.getString("activities-whose-server", null) == server }.orEmpty())
    }
    /** null until asked; empty when there are none, or Friends is switched off. */
    var friends by remember { mutableStateOf<List<FriendList.Friend>?>(null) }

    /** How many of your activities have something to check (ToCheckScreen); 0 from a server before GET /api/v1/findings. */
    var toCheck by remember { mutableIntStateOf(0) }
    // Kept when the phone turns, or goes from light to dark
    var showToCheck by rememberSaveable { mutableStateOf(false) }
    var showGallery by rememberSaveable { mutableStateOf(false) }
    var showSegments by rememberSaveable { mutableStateOf(false) }

    // Before the screens that open in place of the list, thus Back finds it at the same row
    val listState = rememberLazyListState()
    /** The filters that [items] came with: coming back from an activity does not load the first page again. */
    var loadedFor by remember { mutableStateOf<List<String>?>(null) }

    if (showToCheck) {
        ToCheckScreen(kind = null, onBack = { showToCheck = false })
        return
    }
    if (showGallery) {
        GalleryScreen(
            onBack = { showGallery = false },
            onDeleted = { id ->
                if (items.any { it.id == id }) total = (total - 1).coerceAtLeast(0)
                items = items.filterNot { it.id == id }
            },
        )
        return
    }
    if (showSegments) {
        SegmentsScreen(onBack = { showSegments = false })
        return
    }
    selectedActivity?.let { selected ->
        ActivityDetailScreen(
            item = selected,
            onBack = { selectedActivity = null },
            onDeleted = { id ->
                items = items.filterNot { it.id == id }
                total = (total - 1).coerceAtLeast(0)
                selectedActivity = null
            },
        )
        return
    }

    fun setWhose(value: String) {
        whose = value
        prefs.edit { putString("activities-whose", value).putString("activities-whose-server", server) }
    }

    suspend fun loadFriends() {
        if (!session.isOn(Feature.Friends)) {              // switched off on the server: your own activities only, with no Whose picker
            friends = emptyList()
            setWhose("")
            return
        }
        val list = try { session.load<FriendList>("friends").friends } catch (_: AppError) { if (friends == null) friends = emptyList(); return }
        friends = list
        // A saved choice of a friend who's gone (unlinked on the web) goes back to your own.
        if (whose.isNotEmpty() && whose != "all" && list.none { it.riderId.toString() == whose }) setWhose("")
    }

    suspend fun load(reset: Boolean) {
        if (loading && !reset) return
        loading = true
        val asked = listOf(whose, group, gear, with, world, search.text.toString())
        fun current() = asked == listOf(whose, group, gear, with, world, search.text.toString())
        try {
            val q = buildMap {
                put("offset", (if (reset) 0 else items.size).toString())
                put("limit", PAGE_SIZE.toString())
                if (group.isNotEmpty()) put("group", group)
                val text = search.text.toString()        // read now, not when this was composed: the paging effect below outlives it
                if (text.isNotEmpty()) put("q", text)
                if (whose.isNotEmpty()) put("rider", whose)
                if (gear.isNotEmpty()) put("gear", gear)
                if (with.isNotEmpty()) put("with", with)
                if (world.isNotEmpty()) put("world", world)
            }
            val page = session.load<ActivityPage>(ActivityPath.LIST, q)
            if (!current()) return                          // the list has moved on: this page isn't of it
            if (reset) {
                gearChoices = page.gearChoices.orEmpty()
                withChoices = page.withChoices.orEmpty()
                worldChoices = page.worldChoices.orEmpty()
                // One no longer offered is no filter: set back, so nothing is chosen in a menu that doesn't show it
                gear = gearChoices.flatMap { it.choices }.keeping(gear)
                with = withChoices.keeping(with)
                world = worldChoices.keeping(world)
                items = page.items
                if (loadedFor != null && loadedFor != asked) listState.requestScrollToItem(0)       // another filter's list starts at its top
            } else {
                val have = items.map { it.id }.toSet()
                items = items + page.items.filter { it.id !in have }
            }
            total = page.total
            loadedFor = asked
            error = null
        } catch (e: AppError) {
            if (current()) error = e
        } finally {
            loading = false
        }
    }

    LaunchedEffect(whose, group, gear, with, world, query) {
        if (loadedFor == listOf(whose, group, gear, with, world, query)) return@LaunchedEffect
        if (friends == null) loadFriends()
        if (query.isNotEmpty()) delay(350)                  // typing: wait for a pause before asking the server
        load(reset = true)
    }

    LaunchedEffect(Unit) { toCheck = toCheckCount(session) }        // and again on coming back from the list, or from an activity
    // The next page once the last row is in sight.
    val nearEnd by remember { derivedStateOf { (listState.layoutInfo.visibleItemsInfo.lastOrNull()?.index ?: 0) >= items.size - 1 } }
    LaunchedEffect(listState) {
        snapshotFlow { nearEnd }.collect { if (it && items.isNotEmpty() && items.size < total) load(reset = false) }
    }

    Column(Modifier.fillMaxSize()) {
        TopAppBar(
            title = { Text("Activities") },
            actions = {
                if (!friends.isNullOrEmpty()) {
                    WhoseMenu(whose, friends.orEmpty(), ::setWhose)
                }
                SportMenu(group) { group = it }
                if (gearChoices.isNotEmpty() && session.isOn(Feature.Gear)) {
                    ChoiceMenu("Gear", Icons.Filled.Build, "Any gear", gearChoices, gear) { gear = it }
                }
                if (withChoices.isNotEmpty()) {
                    ChoiceMenu("Done with", Icons.Filled.People, "With or without others", listOf(ListChoiceGroup("", withChoices)), with) { with = it }
                }
                if (worldChoices.isNotEmpty()) {
                    ChoiceMenu("Zwift world", Icons.Filled.Public, "Any world or none", listOf(ListChoiceGroup("", worldChoices)), world) { world = it }
                }
            },
        )
        OutlinedTextField(
            state = search,
            lineLimits = TextFieldLineLimits.SingleLine,
            placeholder = { Text("Name or place") },
            leadingIcon = { Icon(Icons.Filled.Search, contentDescription = null) },
            trailingIcon = {
                if (query.isNotEmpty()) IconButton(onClick = { search.clearText() }) { Icon(Icons.Filled.Clear, contentDescription = "Clear") }
            },
            modifier = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 4.dp).testTag("search"),
        )
        PullToRefreshBox(
            isRefreshing = refreshing,
            onRefresh = {
                scope.launch {
                    refreshing = true
                    loadFriends()
                    load(reset = true)
                    toCheck = toCheckCount(session)
                    refreshing = false
                }
            },
            modifier = Modifier.fillMaxSize(),
        ) {
            val shownError = error
            LazyColumn(state = listState, modifier = Modifier.fillMaxSize().testTag("activities")) {
                if (toCheck > 0 && whose.isEmpty() && query.isEmpty()) item(key = "to-check") {
                    ToCheckRow(toCheck) { showToCheck = true }
                    HorizontalDivider()
                }
                if (session.info?.hasGallery == true && whose.isEmpty() && query.isEmpty()) item(key = "gallery") {
                    GalleryRow { showGallery = true }
                    HorizontalDivider()
                }
                if (session.info?.hasSegmentList == true && whose.isEmpty() && query.isEmpty()) item(key = "segments") {
                    SegmentsRow { showSegments = true }
                    HorizontalDivider()
                }
                // In the list, not behind it, where TalkBack can't reach them; and an empty list can still be pulled to refresh
                if (shownError != null && items.isEmpty()) item {
                    Box(Modifier.fillParentMaxSize()) {
                        Empty(Icons.Filled.WifiOff, "Could not connect to Headwind", shownError.message) {
                            Button(onClick = { scope.launch { load(reset = true) } }) { Text("Try again") }
                        }
                    }
                } else if (items.isEmpty() && !loading) item {
                    val friend = friends?.firstOrNull { it.riderId.toString() == whose }
                    val title = when {
                        listOf(query, group, gear, with, world).any { it.isNotEmpty() } -> "Nothing found"
                        friend != null -> "No activities synced from ${friend.name} yet"
                        else -> "No activities yet"
                    }
                    Box(Modifier.fillParentMaxSize()) { Empty(sportIcon(null), title, null) }
                }
                items(items, key = { it.id }) { item ->
                    ActivityRow(item, session.units, showWhose = whose == "all", onClick = { selectedActivity = item })
                    HorizontalDivider(Modifier.padding(start = 58.dp))
                }
                if (loading && !refreshing) {
                    item {
                        Box(Modifier.fillMaxWidth().padding(16.dp), contentAlignment = Alignment.Center) { CircularProgressIndicator() }
                    }
                }
            }
        }
    }
}

@Composable
private fun WhoseMenu(whose: String, friends: List<FriendList.Friend>, onPick: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }) {
            Icon(if (whose.isEmpty()) Icons.Filled.Person else Icons.Filled.Group, contentDescription = "Whose")
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            MenuChoice("Me", whose == "", Icons.Filled.Person) { onPick(""); open = false }
            friends.forEach { f ->
                MenuChoice(f.name, whose == f.riderId.toString(), null) { onPick(f.riderId.toString()); open = false }
            }
            MenuChoice("Everyone", whose == "all", Icons.Filled.Groups) { onPick("all"); open = false }
        }
    }
}

@Composable
private fun SportMenu(group: String, onPick: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }) {
            Icon(Icons.Filled.FilterList, contentDescription = "Sport",
                tint = if (group.isEmpty()) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.primary)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
            sportFilters.forEach { (key, label) ->
                val icon = when (key) { "" -> null; "foot" -> sportIcon("Run"); "swim" -> sportIcon("Swim"); else -> sportIcon(key) }
                MenuChoice(label, group == key, icon) { onPick(key); open = false }
            }
        }
    }
}

/** The Gear, Done with or Zwift world menu: [none] for no filter, then the server's choices under their headings. */
@Composable
internal fun ChoiceMenu(name: String, icon: ImageVector, none: String, groups: List<ListChoiceGroup>, chosen: String, onPick: (String) -> Unit) {
    var open by remember { mutableStateOf(false) }
    Box {
        IconButton(onClick = { open = true }) {
            Icon(icon, contentDescription = name, tint = if (chosen.isEmpty()) MaterialTheme.colorScheme.onSurface else MaterialTheme.colorScheme.primary)
        }
        DropdownMenu(expanded = open, onDismissRequest = { open = false }, modifier = Modifier.heightIn(max = 480.dp)) {
            MenuChoice(none, chosen.isEmpty(), null) { onPick(""); open = false }
            groups.forEach { g ->
                if (g.group.isNotEmpty()) {
                    HorizontalDivider()
                    Text(g.group, style = MaterialTheme.typography.labelMedium, color = MaterialTheme.colorScheme.onSurfaceVariant,
                        modifier = Modifier.padding(horizontal = 12.dp, vertical = 6.dp))
                }
                g.choices.forEach { c -> MenuChoice(c.label, chosen == c.value, null) { onPick(c.value); open = false } }
            }
        }
    }
}

@Composable
internal fun MenuChoice(label: String, selected: Boolean, icon: ImageVector?, onClick: () -> Unit) {
    DropdownMenuItem(
        text = { Text(label, color = if (selected) MaterialTheme.colorScheme.primary else MaterialTheme.colorScheme.onSurface) },
        leadingIcon = icon?.let { { Icon(it, contentDescription = null) } },
        onClick = onClick,
    )
}

@Composable
private fun ActivityRow(item: ActivityItem, units: Units, showWhose: Boolean, onClick: () -> Unit) {
    Row(
        Modifier.fillMaxWidth().clickable(onClick = onClick).padding(horizontal = 16.dp, vertical = 10.dp).testTag("activity-row"),
        verticalAlignment = Alignment.CenterVertically,
        horizontalArrangement = Arrangement.spacedBy(12.dp),
    ) {
        Icon(
            sportIcon(item.sport),
            contentDescription = null,
            tint = MaterialTheme.colorScheme.primary,
            modifier = Modifier.size(30.dp).semantics { contentDescription = item.label ?: item.sport ?: "Activity" },
        )
        Column(Modifier.weight(1f)) {
            Text(item.title, style = MaterialTheme.typography.titleMedium, maxLines = 1, overflow = TextOverflow.Ellipsis)
            Text(
                details(item, units, showWhose).joinToString(" · "),
                style = MaterialTheme.typography.bodyMedium,
                color = MaterialTheme.colorScheme.onSurfaceVariant,
                maxLines = 1,
                overflow = TextOverflow.Ellipsis,
            )
        }
        Spacer(Modifier.width(4.dp))
        Text(ActivityDates.short(item.date), style = MaterialTheme.typography.bodySmall, color = MaterialTheme.colorScheme.onSurfaceVariant)
    }
}

/** The row's second line: whose (under Everyone), distance, moving time, climbing for rides and on foot, and who it was done with. */
internal fun details(item: ActivityItem, units: Units, showWhose: Boolean): List<String> = buildList {
    if (showWhose && !item.isOwn) item.rider?.let(::add)
    item.distanceM?.takeIf { it > 0 }?.let { d -> add(Sport.of(item.sport)?.let { units.distance(d, it) } ?: units.distance(d)) }
    item.movingS?.takeIf { it > 0 }?.let { add(Units.duration(it)) }
    if (item.group == "ride" || item.group == "foot") item.elevM?.takeIf { it > 0 }?.let { add(units.elevation(it)) }
    item.with?.takeIf { it.isNotEmpty() }?.let { add("with " + it.joinToString(", ")) }       // done together (api 10)
}

@Composable
private fun Empty(icon: ImageVector, title: String, message: String?, action: (@Composable () -> Unit)? = null) {
    Column(
        Modifier.fillMaxSize().padding(32.dp),
        verticalArrangement = Arrangement.spacedBy(12.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Icon(icon, contentDescription = null, Modifier.size(48.dp), tint = MaterialTheme.colorScheme.onSurfaceVariant)
        Text(title, style = MaterialTheme.typography.titleMedium)
        message?.let { Text(it, style = MaterialTheme.typography.bodyMedium, color = MaterialTheme.colorScheme.onSurfaceVariant) }
        action?.invoke()
    }
}
