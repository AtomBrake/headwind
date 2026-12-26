package io.github.atombrake.headwind.core

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/**
 * Starts a recording, for the Start button and for a shortcut, the Quick Settings tile and Google Assistant alike
 * (ios/Headwind/Record/RecordingStarter.swift).
 */
class RecordingStarter(
    private val recorder: RideRecorder,
    private val rides: RideStore,
    private val session: Session,
    private val hasLocation: () -> Boolean = { true },
    private val upload: () -> Unit = {},
    private val shareLive: () -> Unit = {},
    /** The planned workout that a recording of this sport does. */
    private val workoutFor: (Sport) -> Int? = { null },
) {
    enum class Outcome { Started, AlreadyRecording, NotPaired, NeedsLocation, Failed }

    /** Why the last start from outside the app didn't happen, for the Record screen. */
    var problem by mutableStateOf<AppError?>(null)

    /** The sport chosen, with its bike or kit. One that was cut off is saved first; if that fails this throws, and nothing starts. */
    fun start() {
        if (recorder.isRecording) return
        val unfinished = recorder.recovered != null
        try {
            recorder.startAfterSaving(session.info?.bikes.orEmpty(), session.info?.kit.orEmpty(), workoutFor(recorder.sport), rides::add)
        } finally {
            if (unfinished && recorder.recovered == null) upload()
        }
        if (recorder.isRecording && recorder.sport.usesGps) shareLive()
    }

    /** From outside the app, which is on the screen by now. A recording under way is never stopped, replaced or changed. */
    fun start(sport: Sport): Outcome {
        problem = null
        if (recorder.isRecording) return Outcome.AlreadyRecording
        if (session.pairing == null) return Outcome.NotPaired                   // the pairing screen says what to do
        if (sport !in Sport.onPhone) {
            problem = AppError.Validation("The phone does not record a ${sport.title.lowercase()}.")
            return Outcome.Failed
        }
        recorder.choose(sport)
        if (sport.usesGps && !hasLocation()) return Outcome.NeedsLocation       // the Record screen asks for it, as Start does
        return try {
            try {
                start()
            } catch (e: AppError) {
                // One that was cut off and is too short to keep is gone now: the press still means "start"
                if (recorder.recovered != null) throw e
                start()
            }
            Outcome.Started
        } catch (e: AppError) {
            problem = e
            Outcome.Failed
        }
    }
}
