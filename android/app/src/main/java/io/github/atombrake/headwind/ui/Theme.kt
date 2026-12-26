package io.github.atombrake.headwind.ui

import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.darkColorScheme
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.runtime.CompositionLocalProvider
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.graphics.Color
import io.github.atombrake.headwind.core.Appearance
import io.github.atombrake.headwind.core.Session

/**
 * The iPhone app's accent (AccentColor in ios/Headwind/Assets.xcassets) and the web's: for tracks, charts, bars and rings. As text it is too weak,
 * thus the primary colour of light mode is a darker orange and that of dark mode a lighter one (AppearanceTest).
 */
internal val Accent = Color(0xFFFC4C02)

private val DarkOrange = Color(0xFFAC3401)
private val LightOrange = Color(0xFFFE8553)
private val OnLightOrange = Color(0xFF2B0F00)

// The tint of a raised card stays that of the accent
internal val Light = lightColorScheme(primary = DarkOrange, onPrimary = Color.White, secondary = DarkOrange, onSecondary = Color.White, surfaceTint = Accent)
internal val Dark = darkColorScheme(primary = LightOrange, onPrimary = OnLightOrange, secondary = LightOrange, onSecondary = OnLightOrange, surfaceTint = Accent)

/**
 * The colours of text and small symbols with a meaning. [GOOD], [BEHIND] and [BAD] are for bars and dots: as small text they are too weak, thus
 * light mode has darker ones and dark mode lighter ones (a contrast of 4.5:1 or more on each card, AppearanceTest).
 */
internal data class StatusColours(val good: Color, val caution: Color, val bad: Color, val info: Color, val extreme: Color)

internal val LightStatus = StatusColours(Color(0xFF0F6E2F), Color(0xFF9A4600), Color(0xFFB3261E), Color(0xFF1864AB), Color(0xFF7B2FA8))
internal val DarkStatus = StatusColours(Color(0xFF5BC77A), Color(0xFFFF9F0A), Color(0xFFFF8A80), Color(0xFF74C0FC), Color(0xFFD0A2F0))
internal val LocalStatus = staticCompositionLocalOf { LightStatus }

@Composable
internal fun HeadwindTheme(appearance: Appearance = Appearance.Auto, content: @Composable () -> Unit) {
    val dark = appearance.isDark(isSystemInDarkTheme())
    CompositionLocalProvider(LocalStatus provides if (dark) DarkStatus else LightStatus) {
        MaterialTheme(colorScheme = if (dark) Dark else Light, content = content)
    }
}

/** The app's Session, for any screen to read (the iPhone app's @Environment(Session.self)). */
val LocalSession = staticCompositionLocalOf<Session> { error("No Session provided") }
