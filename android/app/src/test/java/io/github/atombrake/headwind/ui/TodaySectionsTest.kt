package io.github.atombrake.headwind.ui

import io.github.atombrake.headwind.core.FoodEntry
import io.github.atombrake.headwind.core.Today
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class TodaySectionsTest {
    @Test fun featureSwitchesHideTheirTodaySectionsButKeepActivities() {
        val today = Today(
            date = "2026-10-20",
            waterMl = 500.0,
            steps = Today.Steps(today = 1200.0),
            activityGoals = listOf(Today.ActivityGoal(id = 1, title = "Ride")),
            challenges = listOf(Today.ChallengeStanding(id = 2, name = "Club miles")),
            weight = Today.WeightSnapshot(raw = 80.0),
            workouts = listOf(Today.Workout(id = "3", sport = "Ride")),
            entries = listOf(FoodEntry(id = 4, foodName = "Toast")),
        )

        val hidden = todaySections(today, nutrition = false, steps = false, weight = false, goals = false, challenges = false)

        assertEquals(setOf(TodaySection.Activities), hidden)
        assertFalse(TodaySection.FoodDiary in hidden)
        assertFalse(TodaySection.Steps in hidden)
    }

    @Test fun nutritionCanShowTheSnapshotButAWeightOnlyServerNeedsWeightEnabled() {
        val today = Today(date = "2026-10-20", weight = Today.WeightSnapshot(trend = 79.5))

        val nutritionSections = todaySections(today, nutrition = true, steps = false, weight = false, goals = false, challenges = false)
        val weightSections = todaySections(today, nutrition = false, steps = false, weight = true, goals = false, challenges = false)

        assertTrue(TodaySection.Weight in nutritionSections)
        assertTrue(TodaySection.Weight in weightSections)
        assertFalse(TodaySection.Weight in todaySections(today, false, false, false, false, false))
    }
}
