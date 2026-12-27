package io.github.atombrake.headwind.core

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json
import java.io.File
import java.io.IOException

/**
 * A line figure that shows an exercise (GET /api/v1/exercises, from api 38; ios/Shared/ExercisePicture.swift). Points are x, y, x, y with y down.
 * One point is a dot: the head. The [frames] are the points of each of the [lines], and the movement goes from the last frame back to the first.
 */
@Serializable
data class ExercisePicture(
    val width: Double, val height: Double, val frameMs: Double, val still: List<Still> = emptyList(), val lines: List<Line>, val frames: List<List<List<Double>>>,
) {
    /** part: place (the floor or a wall), gear, far (the arm and leg away from you) or body. */
    @Serializable data class Still(val part: String, val width: Double, val points: List<Double>, val edge: Boolean = false)
    @Serializable data class Line(val part: String, val width: Double, /** An empty edge around it, thus an arm shows in front of the body. */ val edge: Boolean = false)

    val moves: Boolean get() = frames.size > 1 && frameMs > 0

    /** The empty area above the figure, in all its frames: a plank uses only the bottom of the picture. */
    val top: Double get() {
        val all = still.map { it.width to it.points } + frames.flatMap { frame -> lines.zip(frame) { line, points -> line.width to points } }
        val highest = all.flatMap { (width, points) -> points.filterIndexed { i, _ -> i % 2 == 1 }.map { it - width / 2 } }.minOrNull() ?: 0.0
        return (highest - 8).coerceIn(0.0, height / 2)
    }

    /** The width against the height of the part that is drawn. */
    val aspect: Double get() = width / (height - top)

    /** All of it at this moment, in the sequence to draw. */
    fun at(ms: Double): List<Still> {
        if (frames.isEmpty()) return still
        val place = if (moves) ms / frameMs % frames.size else 0.0
        val from = frames[place.toInt()]
        val to = frames[(place.toInt() + 1) % frames.size]
        val share = place % 1
        return still + lines.mapIndexedNotNull { i, line ->
            val a = from.getOrNull(i) ?: return@mapIndexedNotNull null
            val b = to.getOrNull(i)?.takeIf { it.size == a.size } ?: a
            Still(line.part, line.width, a.mapIndexed { k, v -> v + (b[k] - v) * share }, line.edge)
        }
    }
}

/** The pictures of the exercises in the plan. The phone keeps them, thus they show without a signal. */
class ExercisePictures(private val file: File, private val session: Session) {
    @Serializable private data class Reply(val exercises: List<Item>)
    @Serializable private data class Item(val id: String, val picture: ExercisePicture? = null)

    private var kept by mutableStateOf(read())
    /** Asked for since the app started: a newer server can have a better picture, and an older one has none. */
    private val asked = mutableSetOf<String>()

    operator fun get(id: String): ExercisePicture? = kept[id]

    suspend fun load(workouts: List<PlannedWorkout>) {
        val ids = workouts.flatMap { w -> w.exercises.map { it.id } }.toSet() - asked
        if (ids.isEmpty()) return
        val got = try {
            session.load<Reply>("exercises", mapOf("ids" to ids.joinToString(",")))
        } catch (e: AppError) {
            if (e.isNotFound) asked += ids
            return                                              // the text is sufficient, and the next load asks again
        }
        asked += ids
        kept = kept + got.exercises.mapNotNull { e -> e.picture?.let { e.id to it } }
        try { file.parentFile?.mkdirs(); file.writeText(json.encodeToString(kept)) } catch (_: IOException) { }
    }

    private fun read(): Map<String, ExercisePicture> =
        try { json.decodeFromString(file.readText()) } catch (_: IOException) { emptyMap() } catch (_: IllegalArgumentException) { emptyMap() }

    private companion object { val json = Json { ignoreUnknownKeys = true } }
}
