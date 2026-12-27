package io.github.atombrake.headwind.ui

import android.animation.ValueAnimator
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.withFrameMillis
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.graphics.BlendMode
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.Path
import androidx.compose.ui.graphics.StrokeCap
import androidx.compose.ui.graphics.StrokeJoin
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.semantics.contentDescription
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ExercisePicture
import io.github.atombrake.headwind.core.PlannedWorkout

/** How to do an exercise: a figure that moves, if the server has one, and the text (ios/Headwind/Training/ExerciseHelp.swift). */
@Composable
internal fun ExerciseHelp(exercise: PlannedWorkout.Exercise) = Column(Modifier.fillMaxWidth().testTag("exercise-help"), verticalArrangement = Arrangement.spacedBy(2.dp)) {
    headwindApp().pictures[exercise.id]?.let { ExerciseFigure(it, "Picture of the exercise ${exercise.name}", Modifier.widthIn(max = minOf(220.0, 150 * it.aspect).dp).align(Alignment.CenterHorizontally)) }
    Text(exercise.name, style = MaterialTheme.typography.titleSmall)
    Small(exercise.muscles)
    Text(exercise.how, style = MaterialTheme.typography.bodyMedium)
}

/** How much wider the empty edge of a line is, in the units of the picture. */
private const val EDGE = 5f

/** The figure moves, unless the phone has its animations off. */
@Composable
private fun ExerciseFigure(picture: ExercisePicture, words: String, modifier: Modifier) {
    val ms = remember(picture) { mutableLongStateOf(0) }
    if (picture.moves && ValueAnimator.areAnimatorsEnabled()) LaunchedEffect(picture) {
        val start = withFrameMillis { it }
        while (true) withFrameMillis { ms.longValue = it - start }
    }
    val scheme = MaterialTheme.colorScheme
    val top = remember(picture) { picture.top }
    Canvas(modifier.fillMaxWidth().aspectRatio(picture.aspect.toFloat()).graphicsLayer(compositingStrategy = CompositingStrategy.Offscreen).testTag("exercise-picture").semantics { contentDescription = words }) {
        val scale = (size.width / picture.width).toFloat()
        picture.at(ms.longValue.toDouble()).forEach { line ->
            val colour = when (line.part) {
                "place" -> scheme.outlineVariant
                "gear" -> scheme.primary
                "far" -> scheme.onSurfaceVariant.copy(alpha = 0.6f)
                else -> scheme.onSurface
            }
            val points = line.points.chunked(2).filter { it.size == 2 }.map { (x, y) -> Offset(x.toFloat() * scale, (y - top).toFloat() * scale) }
            val width = line.width.toFloat() * scale
            fun draw(width: Float, blend: BlendMode) {
                if (points.size == 1) drawCircle(colour, width / 2, points[0], blendMode = blend)
                else if (points.isNotEmpty()) drawPath(
                    Path().apply { moveTo(points[0].x, points[0].y); points.drop(1).forEach { lineTo(it.x, it.y) } }, colour,
                    style = Stroke(width, cap = StrokeCap.Round, join = StrokeJoin.Round), blendMode = blend,
                )
            }
            if (line.edge) draw(width + EDGE * scale, BlendMode.Clear)
            draw(width, BlendMode.SrcOver)
        }
    }
}
