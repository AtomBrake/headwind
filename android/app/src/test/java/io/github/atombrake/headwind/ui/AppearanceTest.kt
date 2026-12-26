package io.github.atombrake.headwind.ui

import androidx.compose.material3.ColorScheme
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.luminance
import io.github.atombrake.headwind.core.Appearance
import io.github.atombrake.headwind.core.AppearanceStore
import io.github.atombrake.headwind.core.MemoryPrefs
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** The cases of AppearanceTests of the iPhone. */
class AppearanceTest {
    /** The contrast of WCAG. */
    private fun contrast(a: Color, b: Color): Double {
        val (x, y) = a.luminance() to b.luminance()
        return (maxOf(x, y) + 0.05) / (minOf(x, y) + 0.05)
    }

    private fun check(mode: String, scheme: ColorScheme, status: StatusColours) {
        val texts = with(status) { mapOf("good" to good, "caution" to caution, "bad" to bad, "info" to info, "extreme" to extreme) } + mapOf("primary" to scheme.primary, "secondary" to scheme.secondary)
        val behind = with(scheme) { listOf(background, surface, surfaceContainerLow, surfaceContainer, surfaceContainerHigh, surfaceContainerHighest) }
        texts.forEach { (name, text) -> behind.forEach { assertTrue("$name in $mode: ${contrast(text, it)}", contrast(text, it) >= 4.5) } }
        assertTrue("a button in $mode", contrast(scheme.onPrimary, scheme.primary) >= 4.5)
    }

    @Test fun smallTextIsEasyToRead() {
        check("light mode", Light, LightStatus)
        check("dark mode", Dark, DarkStatus)
    }

    @Test fun autoFollowsThePhone() {
        assertTrue(Appearance.Auto.isDark(phoneIsDark = true) && Appearance.Dark.isDark(phoneIsDark = false))
        assertFalse(Appearance.Auto.isDark(phoneIsDark = false) || Appearance.Light.isDark(phoneIsDark = true))
    }

    @Test fun theChoiceStaysOnThePhone() {
        val prefs = MemoryPrefs()
        assertEquals(Appearance.Auto, AppearanceStore(prefs).chosen)
        AppearanceStore(prefs).choose(Appearance.Dark)
        assertEquals(Appearance.Dark, AppearanceStore(prefs).chosen)
        assertEquals("one that this version does not know", Appearance.Auto, Appearance.of("sepia"))
    }
}
