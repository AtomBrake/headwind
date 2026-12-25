package io.github.atombrake.headwind.ui

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.location.Location
import android.location.LocationListener
import android.location.LocationManager
import android.location.OnNmeaMessageListener
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import io.github.atombrake.headwind.HeadwindApplication
import io.github.atombrake.headwind.R
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.LocationFeed
import io.github.atombrake.headwind.core.LogValue.Companion.why
import io.github.atombrake.headwind.core.RidePoint
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.SeaLevel
import io.github.atombrake.headwind.core.Units
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

/** The phone's own GPS, without Google's location service: Android's LocationManager, one fix each second. */
class PhoneGps(private val context: Context, private val onFix: (RidePoint) -> Unit) : LocationFeed, LocationListener {
    private val manager = context.getSystemService(LocationManager::class.java)
    private var running = false
    private var heights = SeaLevel()
    private val sentences = OnNmeaMessageListener { text, _ -> heights.heard(text) }

    override fun start(background: Boolean) {
        if (running || !hasPermission(context)) return
        val provider = LocationManager.GPS_PROVIDER.takeIf { it in manager?.allProviders.orEmpty() } ?: return
        try {
            @SuppressLint("MissingPermission")                                  // asked just above
            manager?.requestLocationUpdates(provider, 1000L, 0f, this, Looper.getMainLooper())
            heights = SeaLevel()
            manager?.addNmeaListener(sentences, Handler(Looper.getMainLooper()))
            running = true
            isOff = manager?.isProviderEnabled(provider) == false
        } catch (e: SecurityException) {
            AppLog.recording.error("GPS: {}", why(e))
        }
    }

    override fun stop() {
        if (!running) return
        manager?.removeUpdates(this)
        manager?.removeNmeaListener(sentences)
        running = false
    }

    override fun onLocationChanged(location: Location) {
        isOff = false
        onFix(RidePoint(
            location.time, location.latitude, location.longitude, if (location.hasAltitude()) heights.height(location.altitude, SystemClock.elapsedRealtime()) else null,
            if (location.hasAccuracy()) location.accuracy.toDouble() else null, if (location.hasSpeed()) location.speed.toDouble() else null,
        ))
    }

    override fun onProviderDisabled(provider: String) {
        if (!isOff) AppLog.recording.error("Location was switched off on the phone")
        isOff = true
    }

    override fun onProviderEnabled(provider: String) {
        if (isOff) AppLog.recording.info("Location was switched on on the phone")
        isOff = false
    }

    @Deprecated("Android 9 calls it") override fun onStatusChanged(provider: String?, status: Int, extras: Bundle?) = Unit

    companion object {
        /** Location is off for the whole phone, in its quick settings. */
        var isOff by mutableStateOf(false)
            private set

        /** Where the phone was last, for a map that has no fix yet. */
        fun lastKnown(context: Context): Pair<Double, Double>? {
            if (!hasPermission(context)) return null
            return try {
                @SuppressLint("MissingPermission")                              // asked just above
                val last = context.getSystemService(LocationManager::class.java)?.getLastKnownLocation(LocationManager.GPS_PROVIDER)
                last?.let { it.latitude to it.longitude }
            } catch (_: RuntimeException) {
                null                                                            // a phone without GPS
            }
        }

        /** The precise position: the tracker would drop each fix of the approximate one. */
        fun hasPermission(context: Context) =
            ContextCompat.checkSelfPermission(context, android.Manifest.permission.ACCESS_FINE_LOCATION) == PackageManager.PERMISSION_GRANTED
    }
}

/**
 * Keeps the app running during a recording, with the screen off or another app in front, and shows it in a notification: sport, time, distance,
 * and Pause or Resume. Finish is only in the app, which asks first. The recording itself is in [RideRecorder].
 */
class RecordService : Service() {
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)
    private val app get() = application as HeadwindApplication

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            PAUSE -> app.recorder.pause()
            RESUME -> app.recorder.resume()
        }
        val recorder = app.recorder
        if (!recorder.isRecording) {
            stopSelf()
            return START_NOT_STICKY
        }
        val type = ServiceInfo.FOREGROUND_SERVICE_TYPE_HEALTH or if (recorder.sport.usesGps) ServiceInfo.FOREGROUND_SERVICE_TYPE_LOCATION else 0
        try {
            ServiceCompat.startForeground(this, NOTIFICATION, notification(this, recorder, app.session.units), type)
        } catch (e: RuntimeException) {
            // Android refuses it: the recording continues while the app is in front
            AppLog.recording.error("Keeping the recording running in the background: {}", why(e))
            stopSelf()
        }
        if (ticking == null) ticking = scope.launch {
            while (true) {
                delay(10_000)
                if (recorder.state == RideRecorder.State.Recording) show(this@RecordService, recorder)
            }
        }
        // Not started again on its own: after a stop by the system, the app offers what the journal has
        return START_NOT_STICKY
    }

    private var ticking: kotlinx.coroutines.Job? = null

    override fun onDestroy() {
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        private const val CHANNEL = "recording"
        private const val NOTIFICATION = 1
        private const val PAUSE = "pause"
        private const val RESUME = "resume"

        /** After each start, pause, resume and end. */
        fun follow(context: Context, recorder: RideRecorder) {
            val service = Intent(context, RecordService::class.java)
            if (!recorder.isRecording) {
                context.stopService(service)
                return
            }
            try {
                ContextCompat.startForegroundService(context, service)
            } catch (e: IllegalStateException) {                    // not from the background, since Android 12
                AppLog.recording.error("Starting the service of the recording: {}", why(e))
            }
        }

        private fun show(context: Context, recorder: RideRecorder) {
            val app = context.applicationContext as HeadwindApplication
            // Without the permission for notifications this shows nothing, and the recording runs the same
            context.getSystemService(NotificationManager::class.java)?.notify(NOTIFICATION, notification(context, recorder, app.session.units))
        }

        private fun notification(context: Context, recorder: RideRecorder, units: Units): Notification {
            context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
                NotificationChannel(CHANNEL, "Recording", NotificationManager.IMPORTANCE_LOW).apply { description = "The time and the distance of a recording, with Pause" },
            )
            val open = Intent(context, MainActivity::class.java).putExtra(MainActivity.TAB, Tab.Record.name).setAction("tab.Record")
            val paused = recorder.state == RideRecorder.State.Paused
            val figures = listOfNotNull(
                if (paused) "Paused at ${Units.clock(recorder.elapsedS)}" else null,
                if (recorder.sport.usesGps) units.distance(recorder.tracker.distance) else null,
                if (!paused && recorder.sport.usesGps) units.rate(recorder.tracker.currentSpeed, recorder.sport) else null,
            )
            fun action(what: String) = PendingIntent.getService(
                context, what.hashCode(), Intent(context, RecordService::class.java).setAction(what), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            return NotificationCompat.Builder(context, CHANNEL)
                .setSmallIcon(R.drawable.ic_recording)
                .setContentTitle(recorder.sport.title)
                .setContentText(figures.joinToString(" · ").ifEmpty { "Recording" })
                .setContentIntent(PendingIntent.getActivity(context, 0, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT))
                .setOngoing(true).setOnlyAlertOnce(true).setSilent(true)
                .setCategory(NotificationCompat.CATEGORY_WORKOUT)
                .setForegroundServiceBehavior(NotificationCompat.FOREGROUND_SERVICE_IMMEDIATE)
                // The clock counts without a new notification each second
                .setShowWhen(!paused).setUsesChronometer(!paused).setWhen(System.currentTimeMillis() - (recorder.elapsedS * 1000).toLong())
                .addAction(0, if (paused) "Resume" else "Pause", action(if (paused) RESUME else PAUSE))
                .build()
        }
    }
}

/** Uploads what waits when there is a connection, also when the app is closed. */
class UploadWork(private val context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val app = context.applicationContext as HeadwindApplication
        val left = withContext(Dispatchers.Main) {
            app.rides.uploadPending()
            app.somethingWaits
        }
        // Not for ever: the app tries again too, each time that it opens
        return if (left && runAttemptCount < 8) Result.retry() else Result.success()
    }

    companion object {
        fun wait(context: Context) {
            WorkManager.getInstance(context).enqueueUniqueWork("recordings", ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<UploadWork>()
                .setConstraints(Constraints(requiredNetworkType = NetworkType.CONNECTED))
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 1, TimeUnit.MINUTES).build())
        }
    }
}
