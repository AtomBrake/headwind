package io.github.atombrake.headwind.ui

import android.annotation.SuppressLint
import android.app.Activity
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Bundle
import android.service.quicksettings.Tile
import android.service.quicksettings.TileService
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat
import io.github.atombrake.headwind.HeadwindApplication
import io.github.atombrake.headwind.R
import io.github.atombrake.headwind.core.Sport

/**
 * Start from outside the app, as the iPhone's Action button does it: a long press on the app's icon, a shortcut on the Home Screen, or the tile in
 * Quick Settings. Not exported, thus no other app and no web page can start a recording. It has no screen: Headwind opens and starts it there,
 * because Android gives the position only to an app that is on the screen.
 */
class StartRecordingActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val app = application as HeadwindApplication
        MainActivity.startSport = intent.getStringExtra(SPORT)?.let(Sport::stored) ?: app.recorder.sport
        startActivity(Intent(this, MainActivity::class.java))
        finish()
    }

    companion object {
        private const val SPORT = "sport"

        /** Without a sport, the last one that was recorded. */
        fun intent(context: Context, sport: Sport? = null): Intent = Intent(Intent.ACTION_VIEW).setClass(context, StartRecordingActivity::class.java)
            .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK).apply { sport?.let { putExtra(SPORT, it.raw) } }

        /** The last sport first. A launcher shows four at most. */
        fun offered(last: Sport): List<Sport> = (listOf(last) + listOf(Sport.Ride, Sport.Run, Sport.Walk, Sport.Hike)).distinct().take(4)

        fun offer(context: Context, last: Sport) {
            try {
                ShortcutManagerCompat.setDynamicShortcuts(context, offered(last).mapIndexed { i, sport ->
                    ShortcutInfoCompat.Builder(context, "start-${sport.raw}").setShortLabel(sport.title).setLongLabel("Record: ${sport.title}")
                        .setIcon(IconCompat.createWithResource(context, R.drawable.ic_shortcut_record)).setIntent(intent(context, sport)).setRank(i).build()
                })
            } catch (_: RuntimeException) {
                // A locked phone, or a launcher without shortcuts
            }
        }
    }
}

/** Quick Settings: starts the last sport, or shows the recording that runs. */
class RecordTile : TileService() {
    override fun onStartListening() {
        val recorder = (application as HeadwindApplication).recorder
        qsTile?.apply {
            state = if (recorder.isRecording) Tile.STATE_ACTIVE else Tile.STATE_INACTIVE
            if (Build.VERSION.SDK_INT >= 29) subtitle = if (recorder.isRecording) "Recording" else recorder.sport.title
            updateTile()
        }
    }

    override fun onClick() = if (isLocked) unlockAndRun(::open) else open()

    @SuppressLint("StartActivityAndCollapseDeprecated")                 // the new one is there since Android 14
    private fun open() {
        val start = StartRecordingActivity.intent(this)
        if (Build.VERSION.SDK_INT >= 34) startActivityAndCollapse(PendingIntent.getActivity(this, 0, start, PendingIntent.FLAG_IMMUTABLE))
        else @Suppress("DEPRECATION") startActivityAndCollapse(start)
    }
}
