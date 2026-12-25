package io.github.atombrake.headwind.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import io.github.atombrake.headwind.core.Session

/** The iPhone app's accent (AccentColor in ios/Headwind/Assets.xcassets) and the web's. */
internal val Accent = Color(0xFFFC4C02)

internal val Light = lightColorScheme(primary = Accent, onPrimary = Color.White, secondary = Accent)
internal val Dark = darkColorScheme(primary = Accent, onPrimary = Color.White, secondary = Accent)

@Composable
fun HeadwindTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) Dark else Light, content = content)
}

/** The app's Session, for any screen to read (the iPhone app's @Environment(Session.self)). */
val LocalSession = staticCompositionLocalOf<Session> { error("No Session provided") }
