package io.github.atombrake.headwind.ui

import android.annotation.SuppressLint
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.VibrationEffect
import android.os.Vibrator
import androidx.core.app.NotificationCompat
import io.github.atombrake.headwind.R
import io.github.atombrake.headwind.core.PlannedWorkout
import io.github.atombrake.headwind.core.TargetCheck
import io.github.atombrake.headwind.core.WorkoutRun

/** What a recording says while another app is in front or the screen is off. A tap opens the recording. */
internal class AlertChannel(private val key: String, private val name: String, private val about: String, private val category: String) {
    fun show(context: Context, id: Int, title: String, text: String) {
        val manager = context.getSystemService(NotificationManager::class.java) ?: return
        manager.createNotificationChannel(NotificationChannel(key, name, NotificationManager.IMPORTANCE_HIGH).apply {
            description = about
            enableVibration(true)
        })
        val open = Intent(context, MainActivity::class.java).putExtra(MainActivity.TAB, Tab.Record.name).setAction("tab.Record")
        val alert = NotificationCompat.Builder(context, key)
            .setSmallIcon(R.drawable.ic_recording).setContentTitle(title).setContentText(text)
            .setCategory(category).setPriority(NotificationCompat.PRIORITY_HIGH).setAutoCancel(true)
            .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
            .build()
        @SuppressLint("NotificationPermission")                         // without it nothing shows, and the recording continues
        fun send() = manager.notify(id, alert)
        send()
    }
}

/** Two short vibrations, for an alert with the app open. */
internal fun buzz(context: Context) {
    @Suppress("DEPRECATION") val vibrator = context.getSystemService(Context.VIBRATOR_SERVICE) as? Vibrator
    vibrator?.vibrate(VibrationEffect.createWaveform(longArrayOf(0, 200, 120, 200), -1))
}

/** The alerts of a workout (ios/Headwind/Training/WorkoutAlerts.swift): a short sound and a vibration with the app open, else a notification. */
internal object WorkoutAlerts {
    private const val STEP = 4
    private const val TARGET = 5
    private const val SOUND_MS = 250
    private const val TICK_MS = 80
    /** Longer than any workout. Without a limit, a fault here could empty the battery. */
    private const val AWAKE_MS = 12 * 3_600_000L
    private val channel = AlertChannel("workout", "Workout steps", "The next step of the workout that you record, and when you are out of the target", NotificationCompat.CATEGORY_WORKOUT)
    private var awake: PowerManager.WakeLock? = null

    fun changed(context: Context, event: WorkoutRun.Event) {
        if (MainActivity.inFront) {
            buzz(context)
            beep(event == WorkoutRun.Event.Finished)
        } else when (event) {
            is WorkoutRun.Event.Step -> channel.show(context, STEP, event.step.label, event.step.text)
            WorkoutRun.Event.Finished -> channel.show(context, STEP, "The workout is done", "The recording continues until you finish it.")
        }
    }

    /** The last seconds of a step give a short sound, and only with the app open. */
    fun cue(context: Context, cue: WorkoutRun.Cue) = when (cue) {
        WorkoutRun.Cue.Tick -> if (MainActivity.inFront) tone(ToneGenerator.TONE_PROP_BEEP, TICK_MS) else Unit
        WorkoutRun.Cue.Halfway -> if (MainActivity.inFront) { buzz(context); tone(ToneGenerator.TONE_PROP_BEEP2, SOUND_MS) }
                                  else channel.show(context, STEP, "Change sides", "This is the middle of the exercise.")
    }

    fun warn(context: Context, side: TargetCheck.Side, target: PlannedWorkout.Target) {
        if (MainActivity.inFront) buzz(context)
        else channel.show(context, TARGET, if (side == TargetCheck.Side.Low) "Below the target" else "Above the target", "The target is ${target.text}.")
    }

    /** The recording ended: they mean nothing now. */
    fun clear(context: Context) {
        context.getSystemService(NotificationManager::class.java)?.apply { cancel(STEP); cancel(TARGET) }
    }

    /** With the screen off, a timed session has no GPS that wakes the phone. It would sleep, and tell of the next step too late. */
    fun keepAwake(context: Context, on: Boolean) {
        if (!on) {
            awake?.takeIf { it.isHeld }?.release()
            awake = null
            return
        }
        awake = context.getSystemService(PowerManager::class.java)?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "headwind:workout")?.apply {
            setReferenceCounted(false)
            acquire(AWAKE_MS)
        }
    }

    /** As loud as a notification, thus silent on a phone that is set to silent. */
    private fun beep(done: Boolean) = tone(if (done) ToneGenerator.TONE_PROP_ACK else ToneGenerator.TONE_PROP_BEEP, SOUND_MS)

    private fun tone(which: Int, ms: Int) {
        val tone = try { ToneGenerator(AudioManager.STREAM_NOTIFICATION, ToneGenerator.MAX_VOLUME) } catch (_: RuntimeException) { return }   // no sound on this phone now
        tone.startTone(which, ms)
        Handler(Looper.getMainLooper()).postDelayed(tone::release, 2L * SOUND_MS)
    }
}
