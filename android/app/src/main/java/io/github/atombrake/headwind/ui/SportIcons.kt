package io.github.atombrake.headwind.ui

import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.automirrored.filled.DirectionsBike
import androidx.compose.material.icons.automirrored.filled.DirectionsRun
import androidx.compose.material.icons.automirrored.filled.DirectionsWalk
import androidx.compose.material.icons.filled.DownhillSkiing
import androidx.compose.material.icons.filled.ElectricBike
import androidx.compose.material.icons.filled.FitnessCenter
import androidx.compose.material.icons.filled.GolfCourse
import androidx.compose.material.icons.filled.Hiking
import androidx.compose.material.icons.filled.IceSkating
import androidx.compose.material.icons.filled.Kayaking
import androidx.compose.material.icons.filled.PedalBike
import androidx.compose.material.icons.filled.Pool
import androidx.compose.material.icons.filled.SelfImprovement
import androidx.compose.material.icons.filled.Sports
import androidx.compose.material.icons.filled.SportsGymnastics
import androidx.compose.material.icons.filled.Surfing
import androidx.compose.material.icons.filled.Terrain
import androidx.compose.material.icons.filled.Waves
import androidx.compose.ui.graphics.vector.ImageVector
import io.github.atombrake.headwind.core.ActivitySport
import io.github.atombrake.headwind.core.SportIcon

/** The picture for any sport the server sends: Material's nearest to the iPhone app's SF Symbols. */
fun sportIcon(sport: String?): ImageVector = when (ActivitySport.icon(sport)) {
    SportIcon.Ride -> Icons.AutoMirrored.Filled.DirectionsBike
    SportIcon.EBike -> Icons.Filled.ElectricBike
    SportIcon.IndoorRide -> Icons.Filled.PedalBike
    SportIcon.Run, SportIcon.Treadmill -> Icons.AutoMirrored.Filled.DirectionsRun
    SportIcon.Walk -> Icons.AutoMirrored.Filled.DirectionsWalk
    SportIcon.Hike -> Icons.Filled.Hiking
    SportIcon.Swim -> Icons.Filled.Pool
    SportIcon.OpenWater -> Icons.Filled.Waves
    SportIcon.Surf -> Icons.Filled.Surfing
    SportIcon.Paddle -> Icons.Filled.Kayaking
    SportIcon.Ski -> Icons.Filled.DownhillSkiing
    SportIcon.Skate -> Icons.Filled.IceSkating
    SportIcon.Golf -> Icons.Filled.GolfCourse
    SportIcon.Climb -> Icons.Filled.Terrain
    SportIcon.Yoga -> Icons.Filled.SelfImprovement
    SportIcon.Strength -> Icons.Filled.FitnessCenter
    SportIcon.Hiit -> Icons.Filled.SportsGymnastics
    SportIcon.Other -> Icons.Filled.Sports
}
