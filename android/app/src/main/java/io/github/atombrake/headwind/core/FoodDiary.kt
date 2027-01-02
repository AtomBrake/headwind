package io.github.atombrake.headwind.core

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateMapOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import io.github.atombrake.headwind.core.LogValue.Companion.why
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.CoroutineStart
import kotlinx.coroutines.Job
import kotlinx.coroutines.launch
import kotlinx.serialization.KSerializer
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put
import kotlinx.serialization.serializer
import java.io.File
import java.io.IOException
import java.net.ConnectException
import java.net.NoRouteToHostException
import java.net.UnknownHostException
import java.time.Instant
import java.time.ZoneId
import java.util.UUID

/** A diary entry the phone is talking about: one the server has, or one still in the queue, known by its operation's id until then. */
@Serializable
sealed interface EntryRef {
    @Serializable @SerialName("server") data class Server(val id: Int) : EntryRef
    @Serializable @SerialName("queued") data class Queued(val op: String) : EntryRef
}

/**
 * One change to the food diary on its way to the server. Its id is the client_id of what it logs, the same at every try, so an entry whose reply was
 * lost isn't logged twice (routes/nutrition._claim_client_op).
 */
@Serializable
data class FoodOp(
    val id: String = UUID.randomUUID().toString(),
    /** The server it was made for: it goes nowhere else. */
    val server: String,
    val kind: Kind,
    /** Sent at least once with no answer, so the server may have it already. */
    val attempted: Boolean = false,
    /** The entry's id once the server has it. Such an operation stays until /today has been loaded again, so the diary doesn't lose it between. */
    val serverId: Int? = null,
    val done: Boolean = false,
) {
    @Serializable
    sealed interface Kind {
        /** The day it changes. */
        val date: String

        @Serializable @SerialName("log") data class Log(val body: FoodLogBody) : Kind { override val date get() = body.date }

        /** A saved meal; [entries] is what it comes to, for the diary to show meanwhile. */
        @Serializable @SerialName("meal")
        data class Meal(val meal: Int, val name: String, val scale: Double, val mealType: String, override val date: String, val entries: List<FoodLogBody>) : Kind

        /** What came of an estimate: its entries and the drinks counted as water, logged together or not at all. */
        @Serializable @SerialName("batch")
        data class Batch(val name: String, val entries: List<FoodLogBody>, val waterMl: Double, override val date: String) : Kind

        /** The day before's entries, all of them or one meal's ([mealType], called [label]), which the server copies as they are when it gets this;
         * [entries] is what the phone knows of them, for the diary to show meanwhile. */
        @Serializable @SerialName("copy")
        data class Copy(val from: String, override val date: String, val mealType: String?, val label: String, val entries: List<FoodLogBody>) : Kind

        @Serializable @SerialName("edit") data class Edit(val ref: EntryRef, val body: FoodLogBody) : Kind { override val date get() = body.date }
        @Serializable @SerialName("delete") data class Delete(val ref: EntryRef, val name: String, override val date: String) : Kind
        @Serializable @SerialName("water") data class Water(val ml: Double, override val date: String) : Kind
        @Serializable @SerialName("undo_water") data class UndoWater(val ref: EntryRef, val ml: Double, override val date: String) : Kind
    }

    val date: String get() = kind.date

    /** The entry it changes, for one that isn't new. */
    val target: EntryRef? get() = when (kind) {
        is Kind.Edit -> kind.ref
        is Kind.Delete -> kind.ref
        is Kind.UndoWater -> kind.ref
        else -> null
    }

    fun retargeted(ref: EntryRef): FoodOp = when (kind) {
        is Kind.Edit -> copy(kind = kind.copy(ref = ref))
        is Kind.Delete -> copy(kind = kind.copy(ref = ref))
        is Kind.UndoWater -> copy(kind = kind.copy(ref = ref))
        else -> this
    }

    /** What it was doing, for the message when the server refuses it. */
    val what: String get() = when (kind) {
        is Kind.Log -> "log ${kind.body.name}"
        is Kind.Meal -> "log ${kind.name}"
        is Kind.Batch -> "log ${kind.name}"
        is Kind.Edit -> "change ${kind.body.name}"
        is Kind.Copy -> "copy ${kind.label}"
        is Kind.Delete -> "delete ${kind.name}"
        is Kind.Water -> "log your water"
        is Kind.UndoWater -> "undo your water"
    }
}

/** A request to one of the nutrition endpoints or /today: what FoodDiary sends through, so the tests can answer for the server. */
data class FoodCall(
    val path: String,
    val method: String = "GET",
    val query: Map<String, String> = emptyMap(),
    /** JSON, or with [photos] the fields of a form. */
    val body: JsonObject? = null,
    val photos: List<ByteArray>? = null,
    /** Longer than usual for a reply that takes a while. */
    val timeoutS: Long? = null,
    /** The diary's server: the request goes to no other, also if the phone was paired with one meanwhile. */
    val server: String? = null,
)

/** One row of the diary on screen. */
data class DiaryRow(
    /** null for a food of a saved meal that isn't on the server yet: it has no entry of its own to change. */
    val ref: EntryRef?,
    val entry: FoodEntry,
    /** Not on the server yet. */
    val waiting: Boolean,
    val id: String,
)

data class LastWater(val ref: EntryRef, val ml: Double)

/**
 * The Today screen's data, and the food diary's changes to it. The Android side of ios/Headwind/Food/FoodDiary.swift. Every change is kept on the
 * phone first and shown at once, then sent in order; one made offline waits, and goes when the app is next open with a connection. The last /today is
 * kept too, so there's a diary to add to with no connection. Another day's diary ([go]) is /today with its date, kept the same way. Each change
 * carries its own day, so it lands there whenever it's sent.
 *
 * Sending and loading take turns ([refresh]), so a /today never comes back while an entry is in flight and shows it twice. All of it is on one thread,
 * the main one, as [scope] is.
 */
class FoodDiary(
    private val folder: File,
    private val scope: CoroutineScope,
    private val now: () -> Instant = Instant::now,
    private val zone: () -> ZoneId = ZoneId::systemDefault,
    private val canSend: () -> Boolean = { true },
    private val canPickDay: () -> Boolean = { true },
    transport: suspend (FoodCall) -> ByteArray,
) {
    val transport: suspend (FoodCall) -> ByteArray = { transport(it.copy(server = server)) }

    private class Loaded(val diary: Today, val at: Instant)
    private data class Picked(val day: String, val on: String)

    var ops by mutableStateOf(emptyList<FoodOp>())
        private set
    var error by mutableStateOf<AppError?>(null)
        private set

    /** The last try didn't reach the server, so what's shown is from [shownAt]. */
    var offline by mutableStateOf(false)
        private set

    /** A change the server refused, or that the phone couldn't keep: said once, by TodayScreen. */
    var problem by mutableStateOf<String?>(null)
    private var loaded by mutableStateOf<Loaded?>(null)

    /** Other days' diaries, as they were last loaded. */
    private val others = mutableStateMapOf<String, Loaded>()

    /** The day on screen when it isn't today, and what today was when it was picked: the next day, the app is back on today, so that breakfast
     * doesn't go on the day looked at the night before. */
    private var picked by mutableStateOf<Picked?>(null)
    private var server by mutableStateOf<String?>(null)

    /** Entries sent since the app started, for a card still open on one by its queue id after the queue has let go of it. */
    private val sentIds = mutableMapOf<String, Int>()
    private var running: Job? = null
    private var again = false
    private var wantsToday = false

    /** The ids of requests that make something and whose reply hasn't come: the same one asked for again is the same one ([make]). */
    private val making = mutableMapOf<String, String>()

    private val queueFile = File(folder, "queue.json")

    /** Copies of the server's replies; the queue isn't in it, so clearing it loses nothing. */
    private val savedFolder = File(folder, "saved")

    /** The photos and the note of a meal to estimate, until it's logged. */
    val mealDraft by lazy { MealDraft(File(folder, "draft")) }

    init {
        folder.mkdirs()
        ops = runCatching { json.decodeFromString<List<FoodOp>>(queueFile.readText()) }.getOrDefault(emptyList())
    }

    // Which server

    /** The paired server, or null when unpaired. What was kept from another one is thrown away, but its unsent changes wait for it. */
    fun use(server: String?) {
        if (isSameServer(server, this.server)) return
        if (server == null || this.server != null) mealDraft.clear()          // not when the app opens: it's kept for then
        this.server = server
        loaded = null
        others.clear()
        picked = null
        making.clear()
        error = null
        offline = false
        val saved = server?.let { readSaved(TODAY) }?.takeIf { isSameServer(it.server, server) }
        if (saved == null) savedFolder.deleteRecursively()
        else loaded = runCatching { Loaded(decode(saved.data.encodeToByteArray()), Instant.ofEpochMilli(saved.at)) }.getOrNull()
        if (server != null) scope.launch { refresh() }
    }

    /** The server answers at a new address: its waiting changes follow it there. */
    fun serverMoved(old: String, new: String) {
        ops = ops.map { if (isSameServer(it.server, old)) it.copy(server = new) else it }
        if (isSameServer(server, old)) server = new
        keep()
    }

    fun waitingCount(server: String): Int = ops.count { !it.done && isSameServer(it.server, server) }
    val waitingCount: Int get() = server?.let(::waitingCount) ?: 0
    private val mine: List<FoodOp> get() = ops.filter { isSameServer(it.server, server) }

    /** The phone has a connection again. */
    fun connected() {
        if (offline || waitingCount > 0) scope.launch { refresh() }
    }

    // Which day

    private fun dateOf(at: Instant) = at.atZone(zone()).toLocalDate().toString()

    /** The server's today, unless that was loaded on an earlier day. */
    val todayDate: String get() = loaded?.takeIf { dateOf(it.at) == dateOf(now()) }?.diary?.date ?: dateOf(now())

    /** The day on screen, which new entries go on. A screen that adds or changes one keeps the day it was opened for. */
    val day: String get() = picked?.takeIf { it.on == todayDate && canPickDay() }?.day ?: todayDate
    val isToday: Boolean get() = day == todayDate

    /** As far as tomorrow, as on the web. */
    val hasNextDay: Boolean get() = day <= todayDate

    fun step(days: Long) = go(DiaryDay.move(day, days))

    /** Another day's diary on screen, or with null today's. */
    fun go(to: String?) {
        if (!canPickDay()) return
        picked = to?.takeIf { it != todayDate }?.let { Picked(it, todayDate) }
        bringBack(day)
        scope.launch { refresh(today = false) }
    }

    fun label(day: String): String = DiaryDay.label(day, todayDate)

    /** The day on screen has been loaded, now or before; otherwise only what this phone has put on it is known. */
    val isLoaded: Boolean get() = reply(day) != null

    /** When what's shown was loaded. */
    val shownAt: Instant? get() = reply(day)?.at

    /** When [today] is from; null until today itself has been loaded, as on a new day with no connection. */
    val todayAt: Instant? get() = reply(todayDate)?.at

    private fun reply(day: String): Loaded? = loaded?.takeIf { it.diary.date == day } ?: others[day]

    /** The copy of a day kept on the phone from before. */
    private fun bringBack(day: String) {
        if (reply(day) != null) return
        val saved = readSaved(nameOf(day))?.takeIf { isSameServer(it.server, server) } ?: return
        others[day] = Loaded(runCatching { decode<Today>(saved.data.encodeToByteArray()) }.getOrNull() ?: return, Instant.ofEpochMilli(saved.at))
    }

    // What the screen shows

    /** Today, whichever day is on screen. */
    val today: Today? get() = diary(todayDate)

    /** The day on screen. */
    val shown: Today? get() = diary(day)

    /** /today, or a day's, with this phone's own changes on it. One that hasn't been loaded has the goals and meals and nothing in it. */
    private fun diary(day: String): Today? {
        val any = reply(day)?.diary ?: loaded?.diary ?: return null
        var t = if (any.date == day) any else any.emptied(day)
        if (day != todayDate) t = t.withoutWhatIsAboutToday()
        val changes = changes(day)
        if (changes.isEmpty()) return t
        val water = changes.fold(t.waterMl ?: 0.0) { sum, op ->
            when (val kind = op.kind) {
                is FoodOp.Kind.Water -> sum + kind.ml
                is FoodOp.Kind.Batch -> sum + kind.waterMl
                is FoodOp.Kind.UndoWater -> sum - kind.ml
                else -> sum
            }
        }
        return t.copy(entries = rows(day).map { it.entry }, waterMl = maxOf(0.0, water)).countedUp()
    }

    private fun changes(day: String) = mine.filter { it.date == day }

    /** The entries of the day on screen, with the waiting ones after the server's. */
    val rows: List<DiaryRow> get() = rows(day)

    fun rows(day: String): List<DiaryRow> {
        val rows = reply(day)?.diary?.entries.orEmpty().map { DiaryRow(EntryRef.Server(it.id), it, false, "s${it.id}") }.toMutableList()
        fun add(op: FoodOp, entries: List<FoodLogBody>, ref: EntryRef?) =
            entries.forEachIndexed { n, body -> rows += DiaryRow(ref, body.entry, !op.done, if (op.kind is FoodOp.Kind.Log) op.id else "${op.id}-$n") }
        for (op in changes(day)) when (val kind = op.kind) {
            is FoodOp.Kind.Log -> add(op, listOf(kind.body), EntryRef.Queued(op.id))
            is FoodOp.Kind.Meal -> add(op, kind.entries, null)
            is FoodOp.Kind.Copy -> add(op, kind.entries, null)
            // Alone, it can be changed or deleted while it waits; the server answers with the first entry's id only
            is FoodOp.Kind.Batch -> add(op, kind.entries, if (kind.entries.size == 1 && kind.waterMl == 0.0) EntryRef.Queued(op.id) else null)
            is FoodOp.Kind.Edit -> {
                val i = index(kind.ref, rows)
                if (i >= 0) {
                    val was = rows[i].entry
                    rows[i] = rows[i].copy(entry = kind.body.entry.copy(id = was.id, nutriScoreLabel = was.nutriScoreLabel, tags = was.tags), waiting = !op.done)
                }
            }
            is FoodOp.Kind.Delete -> index(kind.ref, rows).let { if (it >= 0) rows.removeAt(it) }
            is FoodOp.Kind.Water, is FoodOp.Kind.UndoWater -> Unit
        }
        return rows
    }

    private fun index(ref: EntryRef, rows: List<DiaryRow>): Int {
        val there = settled(ref)
        return rows.indexOfFirst { row -> row.ref != null && (row.ref == ref || settled(row.ref) == there) }
    }

    /** A queued entry's place on the server once it has one. */
    private fun settled(ref: EntryRef): EntryRef {
        if (ref !is EntryRef.Queued) return ref
        return (sentIds[ref.op] ?: ops.firstOrNull { it.id == ref.op }?.serverId)?.let(EntryRef::Server) ?: ref
    }

    /** The water Undo takes away: the last one added on the day on screen, here or on the web. null when there's none, or it isn't known until the
     * next load. */
    val lastWater: LastWater? get() {
        val changes = changes(day)
        val undone = changes.mapNotNull { op -> (op.kind as? FoodOp.Kind.UndoWater)?.let { settled(it.ref) } }.toSet()
        for (op in changes.asReversed()) {
            val kind = op.kind
            if (kind is FoodOp.Kind.Water && settled(EntryRef.Queued(op.id)) !in undone) return LastWater(EntryRef.Queued(op.id), kind.ml)
            if (kind is FoodOp.Kind.Batch && kind.waterMl > 0) return null                          // its water has no id here yet
        }
        val last = reply(day)?.diary?.lastWater ?: return null
        return if (EntryRef.Server(last.id) in undone) null else LastWater(EntryRef.Server(last.id), last.ml)
    }

    // Changes

    fun log(body: FoodLogBody) = add(FoodOp.Kind.Log(body))

    fun log(meal: SavedMeal, scale: Double, mealType: String, date: String) = add(
        FoodOp.Kind.Meal(meal.id, meal.name, scale, mealType, date, meal.items.map {
            FoodLogBody.of(date, it.foodName, it.nutrients.scaled(scale), it.servingG?.times(scale), meal = mealType, source = "saved_meal")
        }),
    )

    /** An estimate as it was checked, kept for next time too if that was chosen. */
    fun log(review: MealReview, mealType: String, date: String) {
        val entries = review.entries(date, mealType)
        if (entries.isEmpty() && review.waterMl <= 0) return
        val name = if (review.isNamed) review.name.ifBlank { review.aiName } else review.aiName
        add(FoodOp.Kind.Batch(if (entries.isEmpty()) "your water" else name, entries, review.waterMl, date))
        val call = saveCall(review, entries) ?: return
        scope.launch {
            try {
                transport(call)
            } catch (e: AppError) {
                AppLog.sync.error("An estimate wasn't saved for next time: {}", why(e))
                problem = "Headwind logged it, but could not save it for the next time."
            }
        }
    }

    /** The request that keeps what was logged as chosen (nutrition.js, pmSaveForNextTime), or null. Go-Tos and saved meals keep no units: the server
     * finds them again from this entry's name. */
    internal fun saveCall(review: MealReview, entries: List<FoodLogBody>): FoodCall? {
        val e = entries.firstOrNull() ?: return null
        return when (review.save) {
            MealReview.Save.No -> null
            MealReview.Save.GoTo -> FoodCall("$API/favourites", "POST", body = JsonObject(listOf(
                "foodName" to e.name, "calories" to e.calories, "protein" to e.protein, "carbs" to e.carbs, "fat" to e.fat, "satFat" to e.satFat,
                "salt" to e.salt, "servingG" to e.servingG, "imageUrl" to e.imageUrl,
            ).known()))
            MealReview.Save.Food -> {
                val g = e.servingG?.takeIf { it > 0 } ?: return null
                fun per(v: Double?, places: Int = 1) = v?.let { FoodNumber.round(it * 100 / g, places) }
                // The same fields per 100 g as a correction has, for a food of the athlete's own
                FoodCall("$API/my-foods", "POST", body = body(FoodCorrection(
                    name = e.name, kcal = per(e.calories), protein = per(e.protein), carbs = per(e.carbs), fat = per(e.fat), fibre = per(e.fibre),
                    satFat = per(e.satFat), salt = per(e.salt, 2), servingG = g, imageUrl = e.imageUrl,
                )))
            }
            MealReview.Save.Meal -> FoodCall("$API/saved-meals", "POST", body = mealBody(review.name.trim().ifEmpty { review.aiName }, entries))
        }
    }

    /** What the AI makes of a meal, from up to four photos, a note, or both. It can take a minute on the athlete's own computer. */
    suspend fun estimate(photos: List<ByteArray>, note: String): MealEstimate = decode(transport(FoodCall(
        "$API/estimate-meal", "POST", body = buildJsonObject { put("hint", note) }, photos = photos, timeoutS = 300,
    )))

    /** Copy yd: the day before [to]'s entries for a meal, or with null all of them, put on [to] too. */
    fun copyDayBefore(meal: Today.Meal?, to: String) {
        val from = DiaryDay.move(to, -1)
        bringBack(from)
        val entries = rows(from).map { it.entry }.filter { meal == null || (it.mealType ?: FoodLogBody.UNCATEGORISED) == meal.key }
            .map { FoodLogBody.again(it, to).copy(source = "copied") }
        add(FoodOp.Kind.Copy(from, to, meal?.key, meal?.label ?: "whole day", entries))
    }

    fun change(ref: EntryRef, to: FoodLogBody) = add(FoodOp.Kind.Edit(settled(ref), to))

    fun delete(ref: EntryRef, name: String, date: String) {
        if (!takeBack(ref)) add(FoodOp.Kind.Delete(settled(ref), name, date))
    }

    fun addWater(ml: Double) = add(FoodOp.Kind.Water(ml, day))

    fun undoWater() {
        val last = lastWater ?: return
        if (!takeBack(last.ref)) add(FoodOp.Kind.UndoWater(settled(last.ref), last.ml, day))
    }

    /** An entry that has never been sent just leaves the queue, with whatever was done to it since. */
    private fun takeBack(ref: EntryRef): Boolean {
        val op = (ref as? EntryRef.Queued)?.let { q -> ops.firstOrNull { it.id == q.op } } ?: return false
        if (op.attempted || op.done) return false
        ops = ops.filterNot { it.id == op.id || it.target == ref }
        keep()
        return true
    }

    private fun add(kind: FoodOp.Kind) {
        ops = ops + FoodOp(server = server ?: return, kind = kind)
        keep()
        scope.launch { refresh() }
    }

    // Sending and loading

    fun refreshSoon() { scope.launch { refresh() } }

    /** Send what's waiting, then load the day on screen, and today too unless it's only the day that changed. A call made meanwhile has the running
     * one go round again, and waits for it. The work goes on when the screen that asked for it is gone. */
    suspend fun refresh(today: Boolean = true) {
        wantsToday = wantsToday || today
        running?.let {
            again = true
            it.join()
            return
        }
        if (server == null) return
        val work = scope.launch(start = CoroutineStart.LAZY) {
            try {
                do {
                    again = false
                    val withToday = wantsToday
                    wantsToday = false
                    val reached = send()
                    load(withToday, quietly = !reached)
                } while (again)
            } finally {
                running = null                  // nothing is waited for since `again` was read, so no call is missed
            }
        }
        running = work
        work.join()
    }

    /** In order, oldest first. False when the server couldn't be reached. One the server fails over (a 500) waits for the next time, with whatever else
     * is about its entry; the others go on. */
    private suspend fun send(): Boolean {
        val held = mutableSetOf<EntryRef>()
        for (queued in mine.filter { !it.done }) {
            if (!canSend()) return true                     // Nutrition is off, or the server is too old: they wait
            var op = mine.firstOrNull { it.id == queued.id } ?: continue        // taken back, or the pairing changed meanwhile
            val target = op.target?.let(::settled)
            if (target != null) {
                if (target in held || target is EntryRef.Queued) continue       // held up, or its entry hasn't got there
                op = op.retargeted(target)
            }
            val before = op.attempted
            op = op.copy(attempted = true)
            put(op)                                         // before it goes: if the app dies now, the server may have it
            try {
                val data = transport(call(op)).decodeToString()
                // A login page or a hotel's Wi-Fi answers 200 too: only Headwind's own ok counts.
                val reply = runCatching { json.decodeFromString<Reply>(data) }.getOrNull()?.takeIf { it.ok } ?: throw AppError.UnexpectedResponse
                op = op.copy(serverId = reply.id, done = true)
                if (reply.id != null && op.target == null) sentIds[op.id] = reply.id
                val kind = op.kind
                if (reply.count == 0 && kind is FoodOp.Kind.Copy) {
                    op = op.copy(kind = kind.copy(entries = emptyList()))
                    problem = "Nothing logged for ${kind.label} on ${label(kind.from)}."
                }
                put(op)
            } catch (e: AppError) {
                AppLog.sync.error("A food diary change wasn't taken: {}", why(e))
                when (outcome(e)) {
                    Outcome.Unreachable -> {
                        put(op.copy(attempted = before || !e.neverArrived))
                        return false
                    }
                    Outcome.Stop -> return true
                    Outcome.Later -> held += op.target ?: EntryRef.Queued(op.id)
                    Outcome.Refused -> {
                        ops = ops.filterNot { it.id == op.id || it.target == EntryRef.Queued(op.id) }
                        keep()
                        problem = "Headwind could not ${op.what}: ${e.message}"
                    }
                }
            }
        }
        return true
    }

    enum class Outcome {
        /** No answer from Headwind: the rest would get none either. */
        Unreachable,

        /** It answered, but isn't taking anything now (Nutrition switched off, too many requests). */
        Stop,

        /** It failed over this one. */
        Later,

        /** It won't have this one, now or ever. */
        Refused,
    }

    @Serializable private class Reply(val ok: Boolean = false, val id: Int? = null, val count: Int? = null)

    private fun call(op: FoodOp): FoodCall {
        fun post(path: String, body: JsonObject) = FoodCall("$API/$path", "POST", body = body)
        fun id(ref: EntryRef) = (ref as EntryRef.Server).id                                         // send() has settled it
        return when (val kind = op.kind) {
            is FoodOp.Kind.Log -> post("log", body(kind.body.copy(clientId = op.id)))
            is FoodOp.Kind.Edit -> post("log", body(kind.body.copy(id = id(kind.ref))))
            is FoodOp.Kind.Meal -> post("saved-meals/${kind.meal}/log", buildJsonObject {
                put("client_id", op.id); put("date", kind.date); put("meal_type", kind.mealType); put("scale", kind.scale)
            })
            is FoodOp.Kind.Batch -> post("log-batch", buildJsonObject {
                put("client_id", op.id); put("date", kind.date); put("items", JsonArray(kind.entries.map { body(it) }))
                if (kind.waterMl > 0) put("water_ml", kind.waterMl)
            })
            is FoodOp.Kind.Copy -> post("copy-day", buildJsonObject {
                put("client_id", op.id); put("from_date", kind.from); put("to_date", kind.date); kind.mealType?.let { put("meal_type", it) }
            })
            is FoodOp.Kind.Water -> post("water", buildJsonObject { put("client_id", op.id); put("date", kind.date); put("ml", kind.ml) })
            is FoodOp.Kind.Delete -> FoodCall("$API/log/${id(kind.ref)}", "DELETE")
            is FoodOp.Kind.UndoWater -> FoodCall("$API/water/${id(kind.ref)}", "DELETE")
        }
    }

    private suspend fun load(today: Boolean, quietly: Boolean) {
        val server = server ?: return
        if (quietly) {                                      // it has just not answered: no second wait for the same
            offline = true
            if (loaded != null) return
        }
        // A day's reply has everything sent for it before it was asked for, so what was sent is let go of once its day is loaded again. That's the day
        // on screen and today, and any other the phone keeps a copy of, which would be out of date. The rest nobody is looking at.
        val current = todayDate
        val shown = day
        val sent = mine.filter { it.done }.map { it.date }.toSet()
        val days = if (canPickDay()) (sent.filter { reply(it) != null || readSaved(nameOf(it)) != null } + shown).toSet() - current else emptySet()
        val settledDays = (sent - days - current).toMutableSet()
        var failed: AppError? = null
        for (day in days.sortedWith(compareBy({ it != shown }, { it }))) {
            if (failed?.isNetwork == true) break
            try {
                val (diary, data) = fetchDay(day)
                if (this.server != server) return                               // paired with another meanwhile
                if (diary.date == day) {
                    val at = now()
                    others[day] = Loaded(diary, at)
                    save(SavedReply(server, at.toEpochMilli(), data), nameOf(day))
                }
                settledDays += day
            } catch (e: AppError) {
                if (this.server != server) return
                failed = e
            }
        }
        if ((today || current in sent || loaded?.diary?.date != current) && failed?.isNetwork != true) {
            try {
                val (fresh, data) = fetchDay(null)
                if (this.server != server) return
                val old = loaded
                if (old != null && old.diary.date != fresh.date && old.diary.date !in others && old.diary.date !in sent) readSaved(TODAY)?.let {
                    others[old.diary.date] = Loaded(old.diary, Instant.ofEpochMilli(it.at))         // yesterday, for looking back and Copy yd offline
                    save(it, nameOf(old.diary.date))
                }
                val at = now()
                loaded = Loaded(fresh, at)
                save(SavedReply(server, at.toEpochMilli(), data), TODAY)
                settledDays += listOf(fresh.date, current)
            } catch (e: AppError) {
                if (this.server != server) return
                failed = e
            }
        }
        error = failed
        offline = failed?.isNetwork == true
        // What's still waiting may be about an entry that's let go of here.
        ops = ops.map { op -> op.target?.takeIf { !op.done }?.let { op.retargeted(settled(it)) } ?: op }
            .filterNot { it.done && isSameServer(it.server, server) && it.date in settledDays }
        keep()
    }

    /** /today, or another day's. */
    private suspend fun fetchDay(day: String?): Pair<Today, String> {
        val data = transport(FoodCall("today", query = if (day == null) emptyMap() else mapOf("date" to day)))
        return decode<Today>(data) to data.decodeToString()
    }

    // The add screen's lists

    /** A list as it was last loaded, for the add screen to show at once and with no connection. */
    fun <T> saved(list: FoodList<T>): T? {
        val reply = readSaved(list.name)?.takeIf { isSameServer(it.server, server) } ?: return null
        return runCatching { ApiClient.reply(reply.data.encodeToByteArray(), 200, list.type) }.getOrNull()
    }

    suspend fun <T> fetch(list: FoodList<T>): T {
        val server = server ?: throw AppError.NotPaired
        val data = transport(list.call)
        val value = ApiClient.reply(data, 200, list.type)
        if (list.isKept && server == this.server) save(SavedReply(server, now().toEpochMilli(), data.decodeToString()), list.name)
        return value
    }

    suspend fun search(text: String): List<Food> = decode(transport(FoodCall("$API/search", query = mapOf("q" to text))))

    /** The product with this barcode, or null when Open Food Facts doesn't know it. */
    suspend fun lookUp(barcode: String): Food? = try {
        decode<Food>(transport(FoodCall("$API/lookup/$barcode"))).copy(barcode = barcode)
    } catch (e: AppError) {
        if (e.isNotFound) null else throw e
    }

    /** A food with this barcode among those kept on the phone, for a scan with no connection. */
    fun kept(barcode: String): Food? =
        (loaded?.diary?.favourites.orEmpty() + loaded?.diary?.recent.orEmpty() + (rows(todayDate) + rows).map { Food.of(it.entry) }).firstOrNull { it.barcode == barcode }

    suspend fun addToGoTos(serving: Serving) {
        val food = serving.food
        val total = serving.total
        val n = total.nutrients
        transport(FoodCall("$API/favourites", "POST", body = JsonObject(listOf<Pair<String, Any?>>(
            "foodName" to food.name, "barcode" to food.barcode, "brand" to food.brand, "calories" to n.calories, "protein" to n.protein, "carbs" to n.carbs,
            "fat" to n.fat, "satFat" to n.satFat, "salt" to n.salt, "servingG" to total.grams, "imageUrl" to food.imageUrl,
        ).known())))
    }

    // What's kept to log again (saved meals, Go-Tos, My Foods), and a food's own figures and photo (FoodShelf.swift). Unlike the diary these need a
    // connection: each is a request of its own, and the screen says when it fails.

    /** These foods under one name, which one tap logs again: a meal in the diary (Save as meal), or one put together (Build a meal). */
    suspend fun saveMeal(name: String, foods: List<FoodLogBody>) = make("saved-meals", mealBody(name, foods))

    private fun mealBody(name: String, foods: List<FoodLogBody>) = buildJsonObject {
        put("name", name)
        put("items", JsonArray(foods.map {
            JsonObject(listOf(
                "foodName" to it.name, "barcode" to it.barcode, "calories" to it.calories, "protein" to it.protein, "carbs" to it.carbs, "fat" to it.fat,
                "fibre" to it.fibre, "sugar" to it.sugar, "satFat" to it.satFat, "salt" to it.salt, "servingG" to it.servingG,
            ).known())
        }))
    }

    /** What's waiting is sent first: the server logs a saved meal from its own copy, so one logged offline would have nothing to be logged from. */
    suspend fun deleteSavedMeal(meal: SavedMeal) {
        fun waits() = ops.any { op -> !op.done && (op.kind as? FoodOp.Kind.Meal)?.meal == meal.id }
        if (waits()) refresh(today = false)
        if (waits()) throw AppError.Validation("The app did not send this meal to your Headwind yet. You can delete it after the app sends it.")
        transport(FoodCall("$API/saved-meals/${meal.id}", "DELETE"))
    }

    /** A new food of the athlete's own, or with its id one changed. */
    suspend fun saveMyFood(food: MyFood, id: Int?) {
        if (id != null) transport(FoodCall("$API/my-foods/$id", "PUT", body = body(food))) else make("my-foods", body(food))
    }

    suspend fun deleteFood(id: Int, from: FoodList<List<Food>>) {
        transport(FoodCall("${from.call.path}/$id", "DELETE"))
    }

    /** Figures put right for a food, for every time it's looked up from now on. */
    suspend fun save(correction: FoodCorrection) {
        transport(FoodCall("$API/food-nutrition", "POST", body = body(correction)))
    }

    /** Photos to choose from. With no [terms] the server works out what to look for from the name and the brand. */
    suspend fun photos(food: Food, terms: String?): List<FoodPhoto> = decode(transport(FoodCall(
        "$API/image-search", query = buildMap { put("name", food.name); put("brand", food.brand.orEmpty()); terms?.let { put("q", it) } }, timeoutS = 45,
    )))

    /** The photo for this food everywhere it's stored; its address, as the server keeps it. */
    suspend fun setPhoto(url: String, food: Food): String = imageUrl(transport(FoodCall(
        "$API/food-image", "POST", body = JsonObject(named(food) + ("url" to JsonPrimitive(url))), timeoutS = 45,
    )))

    suspend fun upload(jpeg: ByteArray, food: Food): String =
        imageUrl(transport(FoodCall("$API/food-image/upload", "POST", body = named(food), photos = listOf(jpeg), timeoutS = 60)))

    private fun named(food: Food) = buildJsonObject { put("name", food.name); put("brand", food.brand.orEmpty()); put("barcode", food.barcode.orEmpty()) }

    /** A product photo for a food known only by its name, or null when there's none, or no connection. */
    suspend fun stockPhoto(name: String): String? = try {
        decode<Photo>(transport(FoodCall("$API/stock-image", query = mapOf("name" to name)))).imageUrl
    } catch (_: AppError) {
        null
    }

    @Serializable private class Photo(val imageUrl: String? = null)
    @Serializable private class Made(val id: Int)

    private fun imageUrl(data: ByteArray) = decode<Photo>(data).imageUrl ?: throw AppError.UnexpectedResponse

    /** POST something that makes one thing. Asked for again after a reply that never came, the same content goes with the same client_id, and the server
     * answers with the one it made. */
    private suspend fun make(path: String, body: JsonObject) {
        val key = "$path$body"
        val id = making.getOrPut(key) { UUID.randomUUID().toString() }
        decode<Made>(transport(FoodCall("$API/$path", "POST", body = JsonObject(body + ("client_id" to JsonPrimitive(id))))))       // a login page isn't one
        making -= key
    }

    // Files

    /** One of the server's replies as it was, for [at], in milliseconds. */
    @Serializable private class SavedReply(val server: String, val at: Long, val data: String)

    private fun put(op: FoodOp) {
        if (ops.none { it.id == op.id }) return
        ops = ops.map { if (it.id == op.id) op else it }
        keep()
    }

    private fun keep() {
        try {
            write(queueFile, json.encodeToString(ops))
        } catch (e: IOException) {
            problem = AppError.Storage(e).message
        }
    }

    private fun save(reply: SavedReply, name: String) {
        runCatching {
            savedFolder.mkdirs()
            write(File(savedFolder, "$name.json"), json.encodeToString(reply))
        }
        if (name.startsWith(DAY)) savedFolder.list().orEmpty().filter { it.startsWith(DAY) && it != "$name.json" && !it.endsWith(PART) }.sorted().dropLast(DAYS_KEPT - 1)
            .forEach { File(savedFolder, it).delete() }
    }

    private fun readSaved(name: String): SavedReply? = runCatching { json.decodeFromString<SavedReply>(File(savedFolder, "$name.json").readText()) }.getOrNull()

    companion object {
        const val API = "/nutrition/api"
        private const val TODAY = "today"
        private const val DAY = "day-"
        private const val PART = ".part"

        /** How many other days' diaries are kept for opening with no connection, the latest first. */
        private const val DAYS_KEPT = 14
        private fun nameOf(day: String) = DAY + day.filter { it.isDigit() || it == '-' }

        /** What's left out is unknown; the quantity is always sent. */
        val json = Json { ignoreUnknownKeys = true; explicitNulls = false; encodeDefaults = true; coerceInputValues = true }

        inline fun <reified T> decode(data: ByteArray): T = ApiClient.reply(data, 200, serializer<T>())
        private inline fun <reified T> body(value: T): JsonObject = json.encodeToJsonElement(serializer<T>(), value) as JsonObject

        private fun List<Pair<String, Any?>>.known(): Map<String, JsonElement> = mapNotNull { (key, value) ->
            when (value) {
                null -> null
                is Number -> key to JsonPrimitive(value)
                else -> key to JsonPrimitive(value.toString())
            }
        }.toMap()

        /** All of it or none: a write cut short leaves the file as it was. */
        internal fun write(file: File, text: String) {
            val part = File(file.path + PART)
            part.writeText(text)
            if (!part.renameTo(file)) throw IOException("rename")
        }

        /** Only the server's own word ({"error": …}) drops a change. A status alone may be a proxy's, with Headwind down behind it. */
        fun outcome(error: AppError): Outcome {
            if (error !is AppError.Server) return Outcome.Unreachable
            return when (error.status) {
                403, 429 -> Outcome.Stop
                408, 502, 503, 504 -> Outcome.Unreachable
                in 400..499 -> if (error.serverMessage != null) Outcome.Refused else Outcome.Later
                else -> Outcome.Later
            }
        }
    }
}

/** The request can't have reached the server: there was no connection, no one to connect to, or the phone is paired with another one. */
private val AppError.neverArrived: Boolean
    get() = this is AppError.NotPaired || (this as? AppError.Network)?.cause.let { it is UnknownHostException || it is ConnectException || it is NoRouteToHostException }

/** The add screen's lists, and where each comes from. A list's first page is kept on the phone. */
class FoodList<T> private constructor(val name: String, val call: FoodCall, internal val type: KSerializer<T>, val isKept: Boolean = true) {
    companion object {
        const val PAGE = 20
        val goTos = FoodList("gotos", FoodCall("${FoodDiary.API}/favourites"), serializer<List<Food>>())
        val savedMeals = FoodList("saved-meals", FoodCall("${FoodDiary.API}/saved-meals"), serializer<List<SavedMeal>>())
        val myFoods = FoodList("my-foods", FoodCall("${FoodDiary.API}/my-foods"), serializer<List<Food>>())

        fun recent(meal: String, offset: Int = 0) = FoodList(
            "recent-${meal.filter { it.isLetter() || it == '_' }}",
            FoodCall("${FoodDiary.API}/recent", query = mapOf("meal_type" to meal, "offset" to "$offset", "limit" to "$PAGE")),
            serializer<RecentFoods>(), isKept = offset == 0,
        )
    }
}

/** The same screen at the start of another day: the goals, meals and foods to pick from stay, and nothing is eaten yet. */
internal fun Today.emptied(day: String): Today = copy(
    date = day, entries = emptyList(), waterMl = 0.0, lastWater = null, workouts = emptyList(), steps = null, burned = null, burnSource = null, weight = null,
).countedUp()

/** Another day's screen is the food diary: these are about now. (The server leaves them out of one it's asked for; the last /today has them.) */
internal fun Today.withoutWhatIsAboutToday(): Today = copy(workouts = null, steps = null, activityGoals = null, challenges = null)

/** The day's totals from its entries, as the server adds them (routes/api_v1.today). */
internal fun Today.countedUp(): Today {
    fun sum(v: (FoodEntry) -> Double?) = FoodNumber.round(entries.orEmpty().sumOf { v(it) ?: 0.0 }, 1)
    val eaten = Today.Macros(sum { it.calories }, sum { it.protein }, sum { it.carbs }, sum { it.fat }, sum { it.fibre }, sum { it.satFat }, sum { it.salt })
    return copy(eaten = eaten, remaining = Today.Remaining(
        goals?.cal?.let { FoodNumber.round(it - (eaten.calories ?: 0.0), 0) }, goals?.protein?.let { FoodNumber.round(it - (eaten.protein ?: 0.0), 0) },
    ))
}
