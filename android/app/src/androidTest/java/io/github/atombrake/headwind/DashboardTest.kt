package io.github.atombrake.headwind

import androidx.compose.ui.test.hasTestTag
import androidx.compose.ui.test.onNodeWithTag
import androidx.compose.ui.test.onNodeWithText
import androidx.compose.ui.test.performClick
import androidx.compose.ui.test.performScrollTo
import io.github.atombrake.headwind.core.Overview
import io.github.atombrake.headwind.core.WeightHistory
import kotlinx.coroutines.runBlocking
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test

/** Today, the weight trend and Overview. */
class DashboardTest : LiveServerTest() {
    @Test fun theWeightCardOpensTheTrendAndBackComesBackToToday() {
        val history = runBlocking { api.get<WeightHistory>("weight", mapOf("period" to "ALL")) }
        assumeTrue("The server needs weigh-ins", history.raw.isNotEmpty())
        tab("Today")
        waitForTag("weight-card").performScrollTo().performClick()
        waitForText("This period")
        listOf("W", "3M", "6M", "Y", "ALL", "M").forEach {
            compose.onNodeWithTag("choice-$it").performScrollTo().performClick()
            compose.waitForIdle()
            waitForTag("stat-This period")
        }
        waitForText("Weigh-ins").performScrollTo()
        assertFalse("A date is not in the server's own form", shows("2026-", part = true))
        back()
        waitForTag("today-screen")
    }

    @Test fun todayHasACardForEachPartThatIsOn() {
        tab("Today")
        waitForTag("today-screen")
        if (session.info?.isOn(io.github.atombrake.headwind.core.Feature.Nutrition) == true) {
            waitForTag("calories-ring")
            compose.onNodeWithText("Macros").performScrollTo()
            compose.onNodeWithText("Food diary").performScrollTo()
        } else assertFalse(shows("Calories"))
    }

    @Test fun overviewChangesItsPeriodAndTheSportOfItsChart() {
        val overview = runBlocking { api.get<Overview>("overview") }
        assumeTrue("The server needs activities", overview.groups.isNotEmpty())
        val group = overview.groups.first()
        tab("Overview")
        waitForTag("group-${group.key}")
        compose.onNodeWithTag("choice-all").performClick()
        val count = group.totals.getValue("all").count
        waitFor(androidx.compose.ui.test.hasAnyAncestor(hasTestTag("group-${group.key}")) and hasTestTag("stat-Activities"))
        assertTrue("$count activities of all time", shows("$count") || shows("%,d".format(count)))
        compose.onNodeWithTag("weeks-sport").performScrollTo().performClick()
        waitFor(androidx.compose.ui.test.hasText(group.label) and androidx.compose.ui.test.hasAnyAncestor(androidx.compose.ui.test.isPopup())).performClick()
        waitForText(if (group.hasDistance != false) "Last 12 weeks · ${if (session.units.metric) "km" else "mi"}" else "Last 12 weeks · hours")
        compose.onNodeWithTag("overview-weekly-chart").performScrollTo()
    }
}
