package io.github.atombrake.headwind

import android.app.Application
import android.content.Context
import io.github.atombrake.headwind.core.KeystorePairingStore
import io.github.atombrake.headwind.core.Session

class HeadwindApplication : Application() {
    lateinit var session: Session
        private set

    override fun onCreate() {
        super.onCreate()
        session = Session(KeystorePairingStore(this), getSharedPreferences("session", Context.MODE_PRIVATE))
    }
}
