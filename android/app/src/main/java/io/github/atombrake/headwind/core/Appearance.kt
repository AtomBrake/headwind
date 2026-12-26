package io.github.atombrake.headwind.core

import android.content.SharedPreferences
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

/** Settings → Appearance: as the phone has it, or always light or dark (ios/Headwind/Core/Appearance.swift). */
enum class Appearance(val key: String, val label: String) {
    Auto("auto", "Auto"), Light("light", "Light"), Dark("dark", "Dark");

    fun isDark(phoneIsDark: Boolean): Boolean = if (this == Auto) phoneIsDark else this == Dark

    companion object {
        fun of(key: String?): Appearance = entries.firstOrNull { it.key == key } ?: Auto
    }
}

/** The choice, kept on this phone, as Settings → Display → Appearance on the web is of the browser. */
class AppearanceStore(private val prefs: SharedPreferences?) {
    var chosen by mutableStateOf(Appearance.of(prefs?.getString(KEY, null)))
        private set

    fun choose(appearance: Appearance) {
        chosen = appearance
        prefs?.edit()?.putString(KEY, appearance.key)?.apply()
    }

    private companion object { const val KEY = "appearance" }
}
