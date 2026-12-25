package io.github.atombrake.headwind

import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.test.platform.app.InstrumentationRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

/** Settings → Export logs makes a text file for the share sheet. The Android side of ExportLogsUITests. */
class ExportLogsTest : LiveServerTest() {
    @Test fun theLogIsSharedAsATextFileWithNoTokenOrAddress() {
        tab("Settings")
        waitForTag("settings-export-logs").performScrollTo().performClick()
        val folder = compose.activity.cacheDir.resolve("shared-logs")
        compose.waitUntil(10_000) { folder.listFiles().orEmpty().isNotEmpty() }
        val file = folder.listFiles()!!.single()
        assertEquals("txt", file.extension)
        val text = file.readText()
        assertTrue(text, "Paired, server API" in text)
        assertFalse(pairing.token in text || java.net.URI(pairing.server).host in text)
        // The share sheet is Android's: close it, so that the next test has the app in front
        compose.waitUntil(20_000) { !compose.activity.hasWindowFocus() }
        InstrumentationRegistry.getInstrumentation().uiAutomation.performGlobalAction(android.accessibilityservice.AccessibilityService.GLOBAL_ACTION_BACK)
        compose.waitUntil(10_000) { compose.activity.hasWindowFocus() }
        waitForTag("settings-export-logs")
    }
}
