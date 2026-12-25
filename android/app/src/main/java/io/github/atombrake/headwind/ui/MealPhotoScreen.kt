package io.github.atombrake.headwind.ui

import android.net.Uri
import androidx.activity.compose.BackHandler
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts.PickMultipleVisualMedia
import androidx.activity.result.contract.ActivityResultContracts.PickVisualMedia
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.text.input.TextFieldLineLimits
import androidx.compose.foundation.text.input.rememberTextFieldState
import androidx.compose.foundation.text.input.selectAll
import androidx.compose.foundation.text.input.setTextAndPlaceCursorAtEnd
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.ArrowDropDown
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.DropdownMenu
import androidx.compose.material3.DropdownMenuItem
import androidx.compose.material3.FilledTonalIconButton
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.IconButton
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Surface
import androidx.compose.material3.Switch
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.produceState
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.runtime.snapshotFlow
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.focus.onFocusChanged
import androidx.compose.ui.graphics.ImageBitmap
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalFocusManager
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.clearAndSetSemantics
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.core.content.edit
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.FoodDiary
import io.github.atombrake.headwind.core.FoodNumber
import io.github.atombrake.headwind.core.MealDraft
import io.github.atombrake.headwind.core.MealReview
import io.github.atombrake.headwind.core.Session
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.flow.drop
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.time.ZoneId
import java.time.format.DateTimeFormatter
import java.util.Locale

/** An estimate from its question to its review. In FoodNav, so that the answer still comes when the phone turns. */
internal class MealAsk(meal: String, private val scope: CoroutineScope) {
    enum class Step { Pick, Busy, Review }

    var meal by mutableStateOf(meal)
    var step by mutableStateOf(Step.Pick)
    var review by mutableStateOf<MealReview?>(null)
    var error by mutableStateOf<String?>(null)
    private var job: Job? = null

    fun estimate(diary: FoodDiary, session: Session, countWater: Boolean) {
        error = null
        step = Step.Busy
        val photos = diary.mealDraft.photos.map { it.jpeg }
        val note = diary.mealDraft.note.trim()
        job = scope.launch {
            try {
                review = MealReview.of(diary.estimate(photos, note), fromPhotos = photos.isNotEmpty(), countWater = countWater)
                step = Step.Review
            } catch (e: AppError) {
                if (!e.isNetwork) session.refreshInfo()                 // the AI provider may be what's missing
                error = if (session.info?.ai == false) null else MealReview.why(e)
                step = Step.Pick
            }
        }
    }

    fun cancel() {
        job?.cancel()
        step = Step.Pick
    }
}

/** A meal or a drink from photos, a description, or both: the AI's estimate, checked before it's logged (ios/Headwind/Food/MealPhotoView.swift). */
@Composable
internal fun MealPhotoScreen(step: FoodStep.MealPhoto, ask: MealAsk, nav: FoodNav, onBack: () -> Unit) {
    val diary = LocalDiary.current
    val session = LocalSession.current
    val draft = diary.mealDraft
    val prefs = LocalContext.current.let { remember { it.getSharedPreferences("food", android.content.Context.MODE_PRIVATE) } }
    var nameless by remember { mutableStateOf(false) }
    /** Photos picked and not ready yet. */
    var preparing by remember { mutableIntStateOf(0) }
    var writing by remember { mutableStateOf(false) }
    val focus = LocalFocusManager.current
    LaunchedEffect(Unit) { if (session.info?.ai == false) session.refreshInfo() }                // it may have been set up since
    BackHandler(enabled = ask.step != MealAsk.Step.Pick) { ask.cancel() }

    FoodPage(if (ask.step == MealAsk.Step.Review) "Check the estimate" else "What did you have?", "Back", { if (ask.step == MealAsk.Step.Pick) onBack() else ask.cancel() }) {
        Box(Modifier.weight(1f)) {
            when (ask.step) {
                MealAsk.Step.Pick -> PickForm(draft, ask, session.info?.ai == false, preparing, { preparing += it }, writing)
                MealAsk.Step.Busy -> Column(Modifier.fillMaxSize(), Arrangement.spacedBy(12.dp, Alignment.CenterVertically), Alignment.CenterHorizontally) {
                    CircularProgressIndicator()
                    Text(if (draft.photos.isEmpty()) "Estimating…" else "Looking at your meal…", style = MaterialTheme.typography.titleMedium)
                    Note("Usually 5–15 seconds")
                }
                MealAsk.Step.Review -> ask.review?.let { review ->
                    ReviewForm(review, ask.meal, draft.photos.firstOrNull()?.jpeg, { ask.meal = it }, again = { writing = true; ask.cancel() }) {
                        if (it.countWater != review.countWater) prefs.edit { putBoolean(COUNT_WATER, it.countWater) }
                        ask.review = it
                    }
                }
            }
        }
        Surface(tonalElevation = 3.dp) {
            val wide = Modifier.fillMaxWidth().padding(horizontal = 16.dp, vertical = 10.dp)
            when (ask.step) {
                MealAsk.Step.Pick -> Button(
                    onClick = { focus.clearFocus(); writing = false; ask.estimate(diary, session, prefs.getBoolean(COUNT_WATER, true)) },
                    enabled = !draft.isEmpty && preparing == 0, modifier = wide.testTag("estimate-meal"),
                ) { Text("Estimate") }
                MealAsk.Step.Busy -> OutlinedButton(onClick = ask::cancel, wide.testTag("cancel-estimate")) { Text("Cancel") }
                MealAsk.Step.Review -> Button(onClick = {
                    val review = ask.review
                    if (review?.needsName == true) nameless = true
                    else if (review != null) {
                        diary.log(review, ask.meal, step.day)
                        draft.clear()
                        nav.close()
                    }
                }, wide.testTag("log-meal")) { Text(ask.review?.logLabel ?: "Log") }
            }
        }
    }
    if (nameless) AlertDialog(onDismissRequest = { nameless = false }, text = { Text("Enter a name for the entry.") },
        confirmButton = { TextButton(onClick = { nameless = false }) { Text("OK") } })
}

private const val COUNT_WATER = "meal_count_water"
private val KEPT = DateTimeFormatter.ofPattern("d MMM, HH:mm", Locale.UK)

/** The photos and the note. */
@Composable
private fun PickForm(draft: MealDraft, ask: MealAsk, noAI: Boolean, preparing: Int, prepare: (Int) -> Unit, writing: Boolean) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val room = draft.room - preparing
    val note = rememberTextFieldState(draft.note)
    val noteFocus = remember { FocusRequester() }
    LaunchedEffect(Unit) { if (writing) noteFocus.requestFocus() }
    LaunchedEffect(note) { snapshotFlow { note.text.toString() }.collect(draft::write) }

    fun add(uris: List<Uri>) {
        if (uris.isEmpty()) return
        ask.error = null
        prepare(uris.size)
        scope.launch {
            for (uri in uris) {
                try {
                    draft.add(PhotoPrep.jpeg(context, uri, keepPlace = false))
                } catch (e: AppError) {
                    ask.error = e.message
                } finally {
                    prepare(-1)
                }
            }
        }
    }
    val several = rememberLauncherForActivityResult(remember(room) { PickMultipleVisualMedia(room.coerceAtLeast(2)) }) { add(it.take(draft.room)) }
    val one = rememberLauncherForActivityResult(PickVisualMedia()) { add(listOfNotNull(it)) }
    val camera = rememberCamera { add(listOf(it)) }

    FormColumn {
        if (noAI) Surface(Modifier.fillMaxWidth().testTag("no-ai"), shape = RoundedCornerShape(12.dp), color = MaterialTheme.colorScheme.secondaryContainer) {
            Text("Your Headwind has no AI provider, thus it cannot estimate a meal. Set one up on the web, in Settings → AI. The app keeps what you add here until then.",
                Modifier.padding(12.dp), style = MaterialTheme.typography.bodyMedium)
        }
        ask.error?.let { Problem(it, Modifier.testTag("meal-error")) }
        draft.keptFrom?.let { from ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Note("Kept from ${from.atZone(ZoneId.systemDefault()).format(KEPT)}", Modifier.weight(1f))
                TextButton(onClick = { draft.clear(); note.setTextAndPlaceCursorAtEnd(""); ask.error = null }, Modifier.testTag("clear-draft")) { Text("Clear") }
            }
        }
        if (draft.photos.isNotEmpty() || preparing > 0) Row(horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            draft.photos.forEachIndexed { n, photo ->
                Box {
                    JpegThumb(photo.jpeg, 76.dp, Modifier.testTag("meal-photo").semantics { contentDescription = "Photo ${n + 1}" })
                    FilledTonalIconButton(onClick = { draft.remove(photo.id) }, Modifier.align(Alignment.TopEnd).size(28.dp)) {
                        Icon(Icons.Filled.Clear, contentDescription = "Remove photo ${n + 1}", Modifier.size(16.dp))
                    }
                }
            }
            repeat(preparing) { Box(Modifier.size(76.dp), Alignment.Center) { CircularProgressIndicator(Modifier.size(28.dp)) } }
        }
        if (room > 0) Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (camera != null) OutlinedButton(onClick = camera, Modifier.weight(1f).testTag("meal-camera")) { Text(if (draft.photos.isEmpty()) "Take a photo" else "Another photo") }
            OutlinedButton(onClick = {
                val images = PickVisualMediaRequest(PickVisualMedia.ImageOnly)
                if (room == 1) one.launch(images) else several.launch(images)
            }, Modifier.weight(1f).testTag("meal-library")) { Text("Choose photos") }
        }
        Note("Take it from above, in good light, with the full plate in view. You can also add the packet, the menu or the receipt. The maximum is ${MealDraft.MAX_PHOTOS} photos.")
        OutlinedTextField(
            state = note, lineLimits = TextFieldLineLimits.MultiLine(3, 8),
            label = { Text(if (draft.photos.isEmpty()) "Or describe it" else "More information for the AI (optional)") },
            placeholder = { Text(if (draft.photos.isEmpty()) "e.g. a pint of Guinness and a bag of salt and vinegar crisps" else "e.g. large portion, half the chips left, no sauce") },
            modifier = Modifier.fillMaxWidth().focusRequester(noteFocus).testTag("meal-note"),
        )
        Note("The AI estimates the calories, macros and any alcohol. You can correct all of it before Headwind logs it.")
    }
}

/** The estimate, for the athlete to correct: MealReview has the sums, this the boxes. */
@Composable
private fun ReviewForm(review: MealReview, meal: String, photo: ByteArray?, onMeal: (String) -> Unit, again: () -> Unit, change: (MealReview) -> Unit) {
    val focus = LocalFocusManager.current
    // A button that changes the figures takes the cursor out of its box, which then shows the new figure
    val press = { to: MealReview -> focus.clearFocus(); change(to) }
    FormColumn {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(14.dp)) {
            photo?.let { JpegThumb(it, 72.dp, Modifier.clearAndSetSemantics {}) }
            Column(Modifier.weight(1f)) {
                if (review.isNamed) OutlinedTextField(review.name, { change(review.copy(name = it)) }, Modifier.fillMaxWidth().testTag("meal-name"), label = { Text("Name of the entry") })
                else Text(review.count, style = MaterialTheme.typography.titleMedium)
                Note("AI estimate · ${review.confidence} confidence")
            }
        }
        if (review.assumptions.isNotEmpty()) Note(review.assumptions)

        Text("Portion size (scales everything)", style = MaterialTheme.typography.titleSmall)
        Segmented(MealReview.scales.map { "$it" to "${FoodNumber.text(it, 2)}×" }, "${review.scale}") { press(review.copy(scale = it.toDouble())) }

        HorizontalDivider()
        Text("What the AI found", style = MaterialTheme.typography.titleSmall)
        Note("You can rename or remove an item, or change its kcal. Its macros then change with it.")
        review.items.forEach { item ->
            Column {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    OutlinedTextField(item.name, { change(review.renamed(item.id, it)) }, Modifier.weight(1f).testTag("item-name").semantics { contentDescription = "Item name" }, singleLine = true)
                    FigureBox("kcal for ${item.name}", item.kcal * review.scale, 0, "item-kcal", Modifier.width(104.dp), suffix = "kcal") { change(review.withKcal(it, item.id)) }
                    if (review.items.size > 1) IconButton(onClick = { press(review.without(item.id)) }) { Icon(Icons.Filled.Clear, contentDescription = "Remove ${item.name}") }
                }
                Note(review.meta(item))
            }
        }
        if (review.items.size > 1) Segmented(listOf("one" to "One entry", "each" to "Each item (${review.items.size})"), if (review.split) "each" else "one") { press(review.splitUp(it == "each")) }

        HorizontalDivider()
        MealReview.Figure.entries.forEach { figure ->
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(figure.label, Modifier.weight(1f).clearAndSetSemantics {}, style = MaterialTheme.typography.bodyLarge)
                // Each item's own figures are logged: the totals then only add them up
                FigureBox(figure.label, figure.get(review.totals)?.times(review.scale), figure.places, "total-${figure.name.lowercase()}", Modifier.width(130.dp),
                    prompt = "not given", enabled = !review.split) { change(review.withTotal(figure, it)) }
            }
        }
        if (review.units > 0) Text("🍺 ${FoodNumber.text(review.units)} units of alcohol, which count in the week's units", style = MaterialTheme.typography.bodyMedium)
        if (review.drinkMl > 0) Row(verticalAlignment = Alignment.CenterVertically) {
            val label = "Count ${Units.whole(review.drinkMl)} ml towards the water of the day"
            Text(label, Modifier.weight(1f), style = MaterialTheme.typography.bodyMedium)
            Switch(review.countWater, { press(review.countingWater(it)) }, Modifier.testTag("count-water").semantics { contentDescription = label })
        }
        Note(review.range)

        HorizontalDivider()
        MealPicker(meal, onPick = onMeal)
        Row(verticalAlignment = Alignment.CenterVertically) {
            var open by remember { mutableStateOf(false) }
            Text("Save it for the next time", Modifier.weight(1f), style = MaterialTheme.typography.bodyLarge)
            Box {
                TextButton(onClick = { open = true }, Modifier.testTag("save-for-next-time")) {
                    Text(if (review.save == MealReview.Save.No) "No" else review.save.label.removeSuffix(" (these items)").removeSuffix(" (per 100 g)"))
                    Icon(Icons.Filled.ArrowDropDown, contentDescription = "Change")
                }
                DropdownMenu(expanded = open, onDismissRequest = { open = false }) {
                    review.saveChoices.forEach { DropdownMenuItem(text = { Text(it.label) }, onClick = { open = false; press(review.copy(save = it)) }) }
                }
            }
        }
        if (review.saveNote.isNotEmpty()) Note(review.saveNote)
        TextButton(onClick = again) { Text("Add a note and estimate again") }
    }
}

/** A box for a figure that also changes by itself (a new portion, another item's kcal): it shows the figure, or while it's being typed in, what's typed. */
@Composable
private fun FigureBox(
    label: String, value: Double?, places: Int, tag: String, modifier: Modifier, prompt: String = "", suffix: String? = null, enabled: Boolean = true,
    /** Only for what a person types, null for an empty box or one that isn't a number. */
    typed: (Double?) -> Unit,
) {
    val shown = value?.let { FoodNumber.text(FoodNumber.round(it, places), places) }.orEmpty()
    val state = rememberTextFieldState(shown)
    var focused by remember { mutableStateOf(false) }
    val tell by rememberUpdatedState(typed)
    LaunchedEffect(shown, focused) { if (!focused && state.text.toString() != shown) state.setTextAndPlaceCursorAtEnd(shown) }
    LaunchedEffect(focused) { if (focused) state.edit { selectAll() } }
    LaunchedEffect(focused) { if (focused) snapshotFlow { state.text.toString() }.drop(1).collect { tell(FoodNumber.parse(it)) } }
    OutlinedTextField(
        state = state, enabled = enabled, lineLimits = TextFieldLineLimits.SingleLine,
        textStyle = TextStyle(textAlign = TextAlign.End, color = MaterialTheme.colorScheme.onSurface),
        placeholder = { Text(prompt, Modifier.fillMaxWidth(), textAlign = TextAlign.End, maxLines = 1) }, suffix = suffix?.let { { Text(" $it") } },
        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Decimal),
        modifier = modifier.testTag(tag).semantics { contentDescription = label }.onFocusChanged { focused = it.isFocused },
    )
}

/** A photo still on the phone, decoded small. */
@Composable
private fun JpegThumb(jpeg: ByteArray, size: Dp, modifier: Modifier = Modifier) {
    val image by produceState<ImageBitmap?>(null, jpeg) { value = withContext(Dispatchers.Default) { decodeAtMost(jpeg, 400) }?.asImageBitmap() }
    Surface(modifier.size(size), shape = RoundedCornerShape(10.dp), color = MaterialTheme.colorScheme.surfaceVariant) {
        image?.let { Image(it, contentDescription = null, Modifier.fillMaxSize(), contentScale = ContentScale.Crop) }
    }
}
