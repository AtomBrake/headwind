package io.github.atombrake.headwind.ui

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.content.pm.ServiceInfo
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.work.BackoffPolicy
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingWorkPolicy
import androidx.work.ForegroundInfo
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import io.github.atombrake.headwind.HeadwindApplication
import io.github.atombrake.headwind.R
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.LogValue.Companion.why
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.util.concurrent.TimeUnit

/** Makes the videos smaller and uploads them (VideoUploads), also with the app closed. Its notification lets it run for more than ten minutes. */
class VideoWork(private val context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val videos = (context.applicationContext as HeadwindApplication).videos
        try {
            setForeground(getForegroundInfo())
        } catch (e: IllegalStateException) {                // not from the background, since Android 12: then it has ten minutes
            AppLog.upload.error("Uploading videos without a notification: {}", why(e))
        }
        val left = withContext(Dispatchers.Main) {
            videos.send()
            videos.waits
        }
        // Not for ever: the app starts it again each time that it opens or gets a connection
        return if (left && runAttemptCount < 8) Result.retry() else Result.success()
    }

    override suspend fun getForegroundInfo(): ForegroundInfo {
        context.getSystemService(NotificationManager::class.java)?.createNotificationChannel(
            NotificationChannel(CHANNEL, "Video uploads", NotificationManager.IMPORTANCE_LOW).apply { description = "Shows while the app uploads your videos" },
        )
        val notification = NotificationCompat.Builder(context, CHANNEL).setSmallIcon(R.drawable.ic_recording).setContentTitle("Uploading videos")
            .setOngoing(true).setSilent(true).setProgress(0, 0, true).build()
        return if (Build.VERSION.SDK_INT >= 29) ForegroundInfo(NOTIFICATION, notification, ServiceInfo.FOREGROUND_SERVICE_TYPE_DATA_SYNC) else ForegroundInfo(NOTIFICATION, notification)
    }

    companion object {
        private const val CHANNEL = "videos"
        private const val NOTIFICATION = 2

        /** Starts now if something waits. The run in progress, if there is one, takes the new videos too. */
        fun start(context: Context) {
            val videos = (context.applicationContext as HeadwindApplication).videos
            if (!videos.waits || videos.isSending) return
            WorkManager.getInstance(context).enqueueUniqueWork("videos", ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<VideoWork>()
                .setConstraints(Constraints(requiredNetworkType = NetworkType.CONNECTED))
                .setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 1, TimeUnit.MINUTES).build())
        }
    }
}
