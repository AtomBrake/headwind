package io.github.atombrake.headwind

import android.app.Application
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import android.os.BatteryManager
import android.os.Build
import android.provider.Settings
import io.github.atombrake.headwind.core.ApiClient
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.AppearanceStore
import io.github.atombrake.headwind.core.ExercisePictures
import io.github.atombrake.headwind.core.Feature
import io.github.atombrake.headwind.core.FoodDiary
import io.github.atombrake.headwind.core.KeystorePairingStore
import io.github.atombrake.headwind.core.LivePostLog
import io.github.atombrake.headwind.core.LiveShareController
import io.github.atombrake.headwind.core.PhotoSuggestions
import io.github.atombrake.headwind.core.RecordChoices
import io.github.atombrake.headwind.core.RecordingStarter
import io.github.atombrake.headwind.core.RideJournal
import io.github.atombrake.headwind.core.RideRecorder
import io.github.atombrake.headwind.core.RideStore
import io.github.atombrake.headwind.core.RouteGuide
import io.github.atombrake.headwind.core.RouteStore
import io.github.atombrake.headwind.core.Session
import io.github.atombrake.headwind.core.TrainingStore
import io.github.atombrake.headwind.core.VideoUploads
import io.github.atombrake.headwind.core.WidgetFigures
import io.github.atombrake.headwind.core.WorkoutGuide
import io.github.atombrake.headwind.ui.PhoneGps
import io.github.atombrake.headwind.ui.PhotoLibrary
import io.github.atombrake.headwind.ui.RecordService
import io.github.atombrake.headwind.ui.RouteAlerts
import io.github.atombrake.headwind.ui.StartRecordingActivity
import io.github.atombrake.headwind.ui.UploadWork
import io.github.atombrake.headwind.ui.VideoPrep
import io.github.atombrake.headwind.ui.VideoWork
import io.github.atombrake.headwind.ui.WidgetWork
import io.github.atombrake.headwind.ui.WorkoutAlerts
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch
import kotlinx.serialization.json.JsonElement

class HeadwindApplication : Application() {
    lateinit var appearance: AppearanceStore
        private set
    lateinit var session: Session
        private set
    lateinit var diary: FoodDiary
        private set
    lateinit var widgets: WidgetFigures
        private set
    lateinit var rides: RideStore
        private set
    lateinit var videos: VideoUploads
        private set
    lateinit var suggestions: PhotoSuggestions
        private set
    lateinit var recorder: RideRecorder
        private set
    lateinit var routes: RouteStore
        private set
    lateinit var guide: RouteGuide
        private set
    lateinit var training: TrainingStore
        private set
    lateinit var pictures: ExercisePictures
        private set
    lateinit var workouts: WorkoutGuide
        private set
    lateinit var live: LiveShareController
        private set
    lateinit var starter: RecordingStarter
        private set
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    /** A recording or a photo that the paired server doesn't have yet. */
    val somethingWaits: Boolean get() = session.pairing?.server.let { server -> rides.rides.any { it.belongsTo(server) && (it.waits || it.photos.isNotEmpty()) } }

    /** Uploads what waits. If it can't now, Android does it when there is a connection. It belongs to the app, thus it continues on another page. */
    fun upload() = uploadWith { rides.uploadPending() }

    /** Continues when its screen closes. */
    fun run(work: suspend () -> Unit) { scope.launch { work() } }

    fun uploadWith(work: suspend () -> Unit) {
        scope.launch {
            work()
            if (somethingWaits) UploadWork.wait(this@HeadwindApplication)
        }
    }

    override fun onCreate() {
        super.onCreate()
        AppLog.start(noBackupFilesDir.resolve("logs"))
        appearance = AppearanceStore(getSharedPreferences("settings", Context.MODE_PRIVATE))
        session = Session(
            KeystorePairingStore(this), getSharedPreferences("session", Context.MODE_PRIVATE),
            phoneName = Settings.Global.getString(contentResolver, Settings.Global.DEVICE_NAME) ?: Build.MODEL,
        )
        widgets = WidgetFigures(filesDir.resolve("widgets"), session)
        diary = FoodDiary(
            filesDir.resolve("food"), scope, canSend = { session.info?.canLogFood == true }, canPickDay = { session.info?.hasWholeDiary == true },
        ) { call -> session.call(call.server) { it.send(call) } }
        videos = VideoUploads(filesDir.resolve("videos"), session, onWaiting = { VideoWork.start(this) }) { from, to -> VideoPrep.prepare(this, from, to) }
        suggestions = PhotoSuggestions(getSharedPreferences("photo-suggestions", Context.MODE_PRIVATE)) { PhotoLibrary.access(this) }
        rides = RideStore(
            filesDir.resolve("recordings"), session, serverForNew = { session.pairing?.server ?: session.lastServer },
            onWaiting = { UploadWork.wait(this) }, onUploaded = {
                scope.launch { widgets.refresh(listOf(WidgetFigures.week)); WidgetWork.redraw(this@HeadwindApplication) }
                scope.launch { training.load() }                // the workout that it was is done now
            },
            takeVideo = videos::adopt,
        )
        pictures = ExercisePictures(filesDir.resolve("exercises.json"), session)
        training = TrainingStore(filesDir.resolve("training.json"), session) { page -> scope.launch { pictures.load(page.workouts) } }
        routes = RouteStore(filesDir.resolve("routes"), getSharedPreferences("routes", Context.MODE_PRIVATE))
        guide = RouteGuide(routes, onAlarm = { event, route, offBy -> RouteAlerts.alarm(this, event, route, session.units, offBy) }, onTurn = { RouteAlerts.turn(this, it, session.units) })
        workouts = WorkoutGuide(
            getSharedPreferences("record", Context.MODE_PRIVATE), scope,
            read = {
                recorder.takeIf { it.isRecording }?.let {
                    WorkoutGuide.Reading(it.elapsedS, it.tracker.distance, it.state == RideRecorder.State.Recording, it.tracker.currentSpeed.takeIf { _ -> it.sport.usesGps })
                }
            },
            onEvent = { WorkoutAlerts.changed(this, it) }, onWarning = { side, target -> WorkoutAlerts.warn(this, side, target) },
            onRunning = { WorkoutAlerts.keepAwake(this, it) }, onCue = { WorkoutAlerts.cue(this, it) },
        )
        live = LiveShareController(getSharedPreferences("live", Context.MODE_PRIVATE), scope, { session.pairing },
            followedRoute = { (if (recorder.isRecording) guide.route else routes.chosen)?.id })
        val readings = LivePostLog()
        val gps = PhoneGps(this) { recorder.received(it) }
        recorder = RideRecorder(
            RideJournal(filesDir.resolve("recordings/in-progress.jsonl")), RecordChoices(getSharedPreferences("record", Context.MODE_PRIVATE)), scope, gps,
            battery = { getSystemService(BatteryManager::class.java)?.getIntProperty(BatteryManager.BATTERY_PROPERTY_CAPACITY)?.takeIf { it in 0..100 } },
            postLive = { update ->
                // Not through session.call: a refused token doesn't unpair the phone in the middle of a recording
                session.pairing?.let { pairing ->
                    try {
                        ApiClient(pairing).post<JsonElement>("live", update.json)
                        readings.note(update, null)
                    } catch (e: AppError) {
                        readings.note(update, e)
                    }
                }
            },
            onChange = { RecordService.follow(this, it) },
            onFix = { guide.fix(it) },
            onStarted = { id, sport ->
                guide.begin(id, sport)
                workouts.begin(id, sport)
                StartRecordingActivity.offer(this, sport)
            },
            onEnded = { id ->
                guide.end(id)
                workouts.end(id)
                WorkoutAlerts.clear(this)
                live.recordingEnded(id)
                RouteAlerts.clear(this)
            },
        )
        starter = RecordingStarter(recorder, rides, session, { PhoneGps.hasPermission(this) }, ::upload,
            shareLive = { if (live.wanted && session.isOn(Feature.Live)) run { live.start(recorder) } },
            workoutFor = { workouts.workoutFor(it)?.id })
        // What was logged without a connection goes when there is one again
        getSystemService(ConnectivityManager::class.java)?.registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) { scope.launch { diary.connected(); rides.uploadPending(); VideoWork.start(this@HeadwindApplication) } }
        })
    }
}
