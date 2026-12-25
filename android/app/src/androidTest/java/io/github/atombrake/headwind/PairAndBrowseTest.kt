package io.github.atombrake.headwind

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Test

/** Pairs with typed details and opens each tab, as PairAndBrowseUITests in the iPhone app. */
class PairAndBrowseTest : LiveServerTest() {
    override val pairFirst = false

    @Test fun aTypedTokenPairsAndEachTabLoads() {
        waitForText("Pair with your Headwind").assertIsDisplayed()
        compose.onNodeWithText("Enter details manually").performScrollTo().performClick()
        waitForTag("server").performScrollTo().performTextInput(pairing.server)
        compose.onNodeWithTag("token").performScrollTo().performTextInput("hw_not-the-token-of-this-server")
        tapOn(compose.onNodeWithTag("pair"))
        waitForText("The server does not accept", part = true)                     // and the phone is still not paired
        assertNull(session.pairing)
        compose.onNodeWithTag("token").performScrollTo().performTextInput("")
        compose.runOnUiThread { session.pendingLink = "headwind://pair?u=${java.net.URLEncoder.encode(pairing.server, "UTF-8")}&t=${pairing.token}" }
        waitForText("Pair with ${pairing.host}?")
        tab("Pair")                                                                // the last one is the button of the dialog
        waitForTag("activities")
        assertEquals(pairing, session.pairing)

        tab("Today")
        waitForTag("today-screen")
        tab("Overview")
        waitForTag("overview-screen")
        tab("Settings")
        waitForText("Unpair this phone").performScrollTo().performClick()
        waitForText("Unpair").performClick()
        waitForText("Pair with your Headwind")
        assertNull(session.pairing)
    }
}
