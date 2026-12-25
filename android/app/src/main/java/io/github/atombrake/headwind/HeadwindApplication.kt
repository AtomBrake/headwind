package io.github.atombrake.headwind

import android.app.Application
import android.content.Context
import android.net.ConnectivityManager
import android.net.Network
import io.github.atombrake.headwind.core.AppLog
import io.github.atombrake.headwind.core.FoodDiary
import io.github.atombrake.headwind.core.KeystorePairingStore
import io.github.atombrake.headwind.core.Session
import io.github.atombrake.headwind.core.WidgetFigures
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.launch

class HeadwindApplication : Application() {
    lateinit var session: Session
        private set
    lateinit var diary: FoodDiary
        private set
    lateinit var widgets: WidgetFigures
        private set
    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main)

    override fun onCreate() {
        super.onCreate()
        AppLog.start(noBackupFilesDir.resolve("logs"))
        session = Session(KeystorePairingStore(this), getSharedPreferences("session", Context.MODE_PRIVATE))
        widgets = WidgetFigures(filesDir.resolve("widgets"), session)
        diary = FoodDiary(
            filesDir.resolve("food"), scope, canSend = { session.info?.canLogFood == true }, canPickDay = { session.info?.hasWholeDiary == true },
        ) { call -> session.call { it.send(call) } }
        // What was logged without a connection goes when there is one again
        getSystemService(ConnectivityManager::class.java)?.registerDefaultNetworkCallback(object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) { scope.launch { diary.connected() } }
        })
    }
}
