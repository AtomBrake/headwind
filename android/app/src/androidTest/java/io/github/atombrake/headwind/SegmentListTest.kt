package io.github.atombrake.headwind

import androidx.compose.ui.test.assertIsDisplayed
import androidx.compose.ui.test.hasContentDescription
import androidx.compose.ui.test.hasText
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import androidx.compose.ui.test.performScrollToNode
import androidx.compose.ui.test.performTextInput
import io.github.atombrake.headwind.core.SegmentList
import io.github.atombrake.headwind.core.SegmentPage
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertEquals
import org.junit.Assume.assumeTrue
import org.junit.Test

/**
 * The list of segments, from the Activities list, and the screen of a segment that has no efforts. It changes nothing on the server.
 * hw_empty_segment: the id of a segment on foot with no efforts, which activities go along from the finish to the start, and which has a segment in
 * the other direction.
 */
class SegmentListTest : LiveServerTest() {
    @Test fun anEmptySegmentInTheListSaysWhy() {
        val id = argument("hw_empty_segment")?.toIntOrNull()
        assumeTrue("The test needs hw_empty_segment", id != null)
        val segment = runBlocking { api.get<SegmentPage>("segments/$id") }
        val why = segment.noEfforts!!
        val onFoot = runBlocking { api.get<SegmentList>("segments", mapOf("sport" to "foot")) }

        tab("Activities")
        waitForTag("segments-row").performClick()
        waitForTag("segment-list-row")
        waitFor(hasContentDescription("Sport")).performClick()
        waitForText("On foot", part = true).performClick()
        waitFor(hasText(segment.name))
        waitFor(hasContentDescription("Sort by")).performClick()
        waitForText("Fewest efforts").performClick()
        assertEquals(0, onFoot.shown("", SegmentList.Order.Fewest).first().efforts)
        waitForTag("segment-list").performScrollToNode(hasText(segment.name))
        waitFor(hasText(segment.name)).performClick()

        waitForTag("no-efforts-reason").performScrollTo().assertIsDisplayed()
        (why.reasons + why.rule).forEach { waitForText(it) }
        waitForTag("segment-reverse").performScrollTo().performClick()
        waitForTag("effort-row")
        back()
        waitForTag("no-efforts-reason")
        back()
        compose.onNodeWithTag("segment-search").performTextInput("no such segment")
        waitForText("Nothing found")
        back()
        waitForTag("activities")
    }
}
