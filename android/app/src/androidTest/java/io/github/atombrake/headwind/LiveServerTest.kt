package io.github.atombrake.headwind

import androidx.compose.ui.semantics.SemanticsActions
import androidx.compose.ui.test.ExperimentalTestApi
import androidx.compose.ui.test.SemanticsMatcher
import androidx.compose.ui.test.SemanticsNodeInteraction
import androidx.compose.ui.test.hasScrollAction
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.junit4.v2.createAndroidComposeRule
import androidx.compose.ui.test.onAllNodesWithTag
import androidx.compose.ui.test.onAllNodesWithText
import androidx.compose.ui.test.onFirst
import androidx.compose.ui.test.onLast
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performTextInput
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.test.platform.app.InstrumentationRegistry
import io.github.atombrake.headwind.core.ApiClient
import io.github.atombrake.headwind.core.PairLink
import io.github.atombrake.headwind.core.Pairing
import io.github.atombrake.headwind.core.Session
import io.github.atombrake.headwind.ui.MainActivity
import kotlinx.coroutines.runBlocking
import org.junit.Assume.assumeTrue
import org.junit.Before
import org.junit.Rule

/**
 * A UI test against a Headwind server with test data, as the HeadwindUITests of the iPhone. The server and its token come from the arguments
 * hw_server and hw_token of the run (README.md, "UI tests"). A test with no server, or without the activity that it needs, is skipped.
 */
abstract class LiveServerTest {
    // The rule of v2: with the earlier one, an effect that waited for the server went on in the thread of the reply, and not in the main thread as
    // in the app. It could then lay out the page while the main thread drew it, which crashed a run from time to time.
    @get:Rule val compose = createAndroidComposeRule<MainActivity>()

    protected val session: Session get() = (compose.activity.application as HeadwindApplication).session
    protected val pairing: Pairing by lazy {
        val server = argument("hw_server")
        val token = argument("hw_token")
        assumeTrue("Set hw_server and hw_token to run against a server", server != null && token != null)
        PairLink.make(server!!, token!!)
    }

    /** The server without the app, to see what the app changed there. */
    protected val api by lazy { ApiClient(pairing) }

    protected fun argument(name: String): String? = InstrumentationRegistry.getArguments().getString(name)

    /** The id of an activity that the test needs, from the arguments, or the test is skipped. */
    protected fun activityFrom(name: String): String {
        val id = argument(name)
        assumeTrue("Set $name to the id of such an activity", id != null)
        return id!!
    }

    protected open val pairFirst = true

    @Before fun pairWithTheServer() {
        val to = pairing
        if (pairFirst) compose.runOnUiThread { runBlocking { session.pair(to) } }
        else compose.runOnUiThread { session.unpair() }
        compose.waitForIdle()
    }

    @OptIn(ExperimentalTestApi::class)
    protected fun waitFor(what: SemanticsMatcher, seconds: Int = 15): SemanticsNodeInteraction {
        compose.waitUntilAtLeastOneExists(what, seconds * 1000L)
        return compose.onAllNodes(what).onFirst()
    }

    protected fun waitForText(text: String, part: Boolean = false, seconds: Int = 15) = waitFor(hasText(text, substring = part), seconds)
    protected fun waitForTag(tag: String, seconds: Int = 15) = waitFor(hasTestTag(tag), seconds)
    protected fun shows(text: String, part: Boolean = false) = compose.onAllNodesWithText(text, substring = part).fetchSemanticsNodes().isNotEmpty()
    protected fun has(tag: String) = compose.onAllNodesWithTag(tag).fetchSemanticsNodes().isNotEmpty()

    /** A tab of the bar at the bottom, which is after the page. */
    protected fun tab(name: String) = compose.onAllNodesWithText(name).onLast().performClick()

    /** The Overview, which is in the Training tab if the server has Training. */
    protected fun openOverview() {
        if (session.info?.hasTraining != true) { tab("Overview"); return }
        tab("Training")
        waitForTag("choice-overview").performClick()
    }

    /** Taps one on a page that scrolls, after it is on the screen. */
    protected fun tapOn(node: SemanticsNodeInteraction) {
        hideKeyboard()
        runCatching { node.performScrollTo() }
        node.performClick()
    }

    /** The page moves while the keyboard opens or closes, and a tap can then miss its button. */
    protected fun hideKeyboard() {
        val view = compose.activity.window.decorView
        fun isOpen() = ViewCompat.getRootWindowInsets(view)?.isVisible(WindowInsetsCompat.Type.ime()) == true
        compose.waitForIdle()
        if (!isOpen()) return
        compose.runOnUiThread { WindowCompat.getInsetsController(compose.activity.window, view).hide(WindowInsetsCompat.Type.ime()) }
        compose.waitUntil(5000) { !isOpen() }
        compose.waitForIdle()
    }

    /** The system's Back, as a swipe from the edge. */
    protected fun back() {
        compose.runOnUiThread { compose.activity.onBackPressedDispatcher.onBackPressed() }
        compose.waitForIdle()
    }

    /** Opens the activity from the list, found by its name. */
    protected fun open(id: String) {
        val name = runBlocking { api.get<io.github.atombrake.headwind.core.ActivityDetail>("activities/$id") }.name!!
        tab("Activities")
        waitForTag("search").performTextInput(name)
        waitFor(SemanticsMatcher("the row of $name") { node ->
            node.config.contains(SemanticsActions.OnClick) && !node.config.contains(SemanticsActions.SetText) &&
                node.config.getOrElse(androidx.compose.ui.semantics.SemanticsProperties.Text) { emptyList() }.any { it.text == name }
        }).performClick()
        waitForTag("activity-page")
    }

    protected fun scrolls() = compose.onAllNodes(hasScrollAction()).onFirst()
}

private fun <T> androidx.compose.ui.semantics.SemanticsConfiguration.getOrElse(key: androidx.compose.ui.semantics.SemanticsPropertyKey<T>, other: () -> T): T =
    if (contains(key)) get(key) else other()
