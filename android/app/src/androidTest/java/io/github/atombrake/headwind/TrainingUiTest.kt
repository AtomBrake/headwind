package io.github.atombrake.headwind

import androidx.compose.ui.test.assertIsSelected
import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import io.github.atombrake.headwind.core.Appearance
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * The Android side of TrainingUITests: a planned workout skipped and put back, then done with an indoor ride: its steps, + 1 min, Next step and the
 * end. hw_training names two workouts of today by id: "<ride id>,<other id>". The ride is a VirtualRide with three steps: 20 s, then 60 s with a
 * target, then 60 s. The recording is discarded, thus the server keeps its plan.
 */
class TrainingUiTest : RecordTestBase() {
    @Test fun aWorkoutFromThePlanToTheRecording() {
        val ids = argument("hw_training")?.split(",").orEmpty()
        assumeTrue("Set hw_training for a server with two workouts today", ids.size == 2)
        val (ride, other) = ids
        tab("Training")
        waitForTag("choice-training").performClick()             // another test can leave the Overview open
        waitForTag("workout-$other").performScrollTo().performClick()
        waitForText("Skip this workout").performScrollTo().performClick()
        waitForText("Do not skip").performScrollTo().performClick()
        waitForText("Skip this workout")
        back()

        waitForTag("workout-$ride").performScrollTo().performClick()
        waitForText("Steps")
        waitForTag("workout-start").performScrollTo().performClick()
        waitForTag("workout-clear")
        waitForText("First: Warm-up", part = true)
        compose.onNodeWithTag("start-ride").performClick()
        waitFor(hasTestTag("workout-step") and hasText("Warm-up"))
        waitFor(hasTestTag("workout-step") and hasText("Work"), seconds = 30)          // by itself
        waitForTag("workout-target")
        compose.onNodeWithTag("workout-extend").performClick()
        waitFor(hasTestTag("workout-left") and (hasText("1:", substring = true) or hasText("2:00")))
        compose.onNodeWithTag("workout-skip-step").performClick()
        waitForText("End the workout")
        compose.onNodeWithTag("workout-step").assertTextIs("Cool-down")
        compose.onNodeWithTag("workout-skip-step").performClick()
        waitForTag("workout-done")
        compose.onNodeWithTag("finish-ride").performScrollTo().performClick()
        waitForTag("discard-ride").performClick()
        waitForTag("start-ride")
        assertFalse("The workout is still chosen after the recording", has("workout-clear"))
        openOverview()
        waitForTag("overview-screen")
    }

    /** hw_follow: a Strength workout of today, with a timed step, a set of repetitions and a rest first. */
    @Test fun aStrengthWorkoutIsFollowedOnALargeScreen() {
        val id = argument("hw_follow").orEmpty()
        assumeTrue("Set hw_follow for a server with a strength workout today", id.isNotEmpty())
        tab("Training")
        waitForTag("choice-training").performClick()
        waitForTag("workout-$id").performScrollTo().performClick()
        waitForTag("workout-start").performScrollTo().performClick()
        waitForTag("workout-hands-free")
        compose.onNodeWithTag("start-ride").performScrollTo().performClick()
        waitForTag("workout-total-left")
        waitForTag("exercise-help")
        compose.onNodeWithTag("workout-skip-step").performScrollTo().performClick()
        waitForTag("workout-usual")                              // repetitions: they wait for Done
        waitForTag("workout-round")
        waitFor(hasTestTag("workout-skip-step") and hasText("Done"))
        compose.onNodeWithTag("workout-skip-step").performScrollTo().performClick()
        waitFor(hasTestTag("workout-step") and hasText("Rest"))
        compose.onNodeWithTag("workout-back-step").performScrollTo().performClick()
        compose.waitForIdle()                                    // after 3 seconds in the rest, Back starts the rest again
        if (!has("workout-usual")) compose.onNodeWithTag("workout-back-step").performScrollTo().performClick()
        waitForTag("workout-usual")
        compose.onNodeWithTag("finish-ride").performClick()         // always on the screen, below the part that scrolls
        waitForTag("discard-ride").performClick()
        waitForTag("start-ride")
    }

    private fun androidx.compose.ui.test.SemanticsNodeInteraction.assertTextIs(text: String) = assertTrue(hasText(text).matches(fetchSemanticsNode()))
}

/** Settings → Appearance changes the app, and stays. */
class AppearanceUiTest : LiveServerTest() {
    @Test fun theChoiceChangesTheAppAndStays() {
        val app = compose.activity.application as HeadwindApplication
        try {
            Appearance.entries.reversed().forEach { a ->
                tab("Settings")
                waitForTag("choice-${a.key}").performScrollTo().performClick()
                compose.onNodeWithTag("choice-${a.key}").assertIsSelected()
                assertTrue(app.appearance.chosen == a)
                compose.activityRule.scenario.recreate()
                assertTrue(app.appearance.chosen == a)
                compose.onNodeWithText("Appearance").assertExists()
            }
        } finally {
            compose.runOnUiThread { app.appearance.choose(Appearance.Auto) }
        }
    }

    /** The phone turns, or changes to dark in the evening: Android makes the activity of the app again. */
    @Test fun anActivityStaysOpen() {
        tab("Activities")
        waitForTag("activity-row").performClick()
        waitForTag("activity-page")
        compose.activityRule.scenario.recreate()
        waitForTag("activity-page")
    }
}
