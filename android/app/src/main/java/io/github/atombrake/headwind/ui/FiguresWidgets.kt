package io.github.atombrake.headwind.ui

import android.appwidget.AppWidgetManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.Paint
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.glance.GlanceId
import androidx.glance.GlanceModifier
import androidx.glance.GlanceTheme
import androidx.glance.Image
import androidx.glance.ImageProvider
import androidx.glance.LocalContext
import androidx.glance.LocalSize
import androidx.glance.action.clickable
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.GlanceAppWidgetReceiver
import androidx.glance.appwidget.LinearProgressIndicator
import androidx.glance.appwidget.SizeMode
import androidx.glance.appwidget.action.actionStartActivity
import androidx.glance.appwidget.appWidgetBackground
import androidx.glance.appwidget.cornerRadius
import androidx.glance.appwidget.provideContent
import androidx.glance.appwidget.updateAll
import androidx.glance.background
import androidx.glance.color.ColorProvider
import androidx.glance.layout.Alignment
import androidx.glance.layout.Box
import androidx.glance.layout.Column
import androidx.glance.layout.Row
import androidx.glance.layout.Spacer
import androidx.glance.layout.fillMaxSize
import androidx.glance.layout.fillMaxWidth
import androidx.glance.layout.height
import androidx.glance.layout.padding
import androidx.glance.layout.size
import androidx.glance.layout.width
import androidx.glance.material3.ColorProviders
import androidx.glance.semantics.contentDescription
import androidx.glance.semantics.semantics
import androidx.glance.text.FontWeight
import androidx.glance.text.Text
import androidx.glance.text.TextStyle
import androidx.work.Constraints
import androidx.work.CoroutineWorker
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.ExistingWorkPolicy
import androidx.work.NetworkType
import androidx.work.OneTimeWorkRequestBuilder
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.WorkerParameters
import io.github.atombrake.headwind.HeadwindApplication
import io.github.atombrake.headwind.core.FoodFigures
import io.github.atombrake.headwind.core.Units
import io.github.atombrake.headwind.core.WeekFigures
import io.github.atombrake.headwind.core.WidgetContent
import io.github.atombrake.headwind.core.WidgetFigures
import io.github.atombrake.headwind.core.WidgetMessage
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext
import java.time.ZonedDateTime
import java.util.concurrent.TimeUnit
import kotlin.math.abs

// The Home Screen widgets: today's calories and water, and the week's totals (ios/HeadwindWidgets/FiguresWidgets.swift). core/WidgetFigures.kt works
// out what they show.

private val SMALL = DpSize(130.dp, 110.dp)
private val WIDE = DpSize(240.dp, 110.dp)

/** One of the widgets. It draws what the phone has, and [WidgetWork] asks the server. */
abstract class FiguresWidget<F>(private val kind: WidgetFigures.Kind<F>, private val tab: String) : GlanceAppWidget() {
    override val sizeMode = SizeMode.Responsive(setOf(SMALL, WIDE))

    override suspend fun provideGlance(context: Context, id: GlanceId) = provideContent { Drawn() }

    @Composable
    fun Drawn() {
        val context = LocalContext.current
        val app = context.applicationContext as HeadwindApplication
        val changes by app.widgets.changes.collectAsState()
        val content = changes.let { app.widgets.content(kind) }             // read again at each change
        val open = Intent(context, MainActivity::class.java).putExtra(MainActivity.TAB, tab).setAction("tab.$tab")
        GlanceTheme(WidgetColours) {
            Box(
                GlanceModifier.fillMaxSize().appWidgetBackground().background(GlanceTheme.colors.widgetBackground).cornerRadius(20.dp).padding(12.dp)
                    .clickable(actionStartActivity(open)),
            ) {
                when (content) {
                    is WidgetContent.Message -> Message(content.message)
                    is WidgetContent.Figures -> Figures(
                        content.figures, if (content.old) WidgetFigures.time(content.at.atZone(ZonedDateTime.now().zone), ZonedDateTime.now()) else null, app.session.units,
                    )
                }
            }
        }
    }

    @Composable
    protected abstract fun Figures(figures: F, old: String?, units: Units)
}

private val WidgetColours = ColorProviders(light = Light, dark = Dark)
private val WATER_BLUE = ColorProvider(day = Color(0xFF0E8FB3), night = Color(0xFF4FC3E8))

@Composable
private fun Words(text: String, size: TextUnit = 14.sp, bold: Boolean = false, quiet: Boolean = false, modifier: GlanceModifier = GlanceModifier, lines: Int = 1) = Text(
    text, modifier, maxLines = lines,
    style = TextStyle(if (quiet) GlanceTheme.colors.onSurfaceVariant else GlanceTheme.colors.onSurface, size, if (bold) FontWeight.Bold else FontWeight.Normal),
)

@Composable
private fun Message(message: WidgetMessage) = Column(GlanceModifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
    Words(message.title, 16.sp, bold = true)
    Text(message.detail, maxLines = 4, style = TextStyle(GlanceTheme.colors.onSurfaceVariant, 12.sp))
}

/** "as of 21:40", for figures the server hasn't confirmed since. */
@Composable
private fun Old(time: String?) { if (time != null) Words("as of $time", 11.sp, quiet = true) }

class FoodWidget : FiguresWidget<FoodFigures>(WidgetFigures.food, "Today") {
    @Composable
    override fun Figures(figures: FoodFigures, old: String?, units: Units) {
        if (LocalSize.current.width < WIDE.width) Column(GlanceModifier.fillMaxSize(), Alignment.CenterVertically, Alignment.CenterHorizontally) {
            // All of it in the 110 dp of two rows on the Home Screen: "as of" takes the place of the water's bar
            Ring(figures, 64)
            Spacer(GlanceModifier.height(4.dp))
            Water(figures, bar = old == null)
            Old(old)
        } else Row(GlanceModifier.fillMaxSize(), verticalAlignment = Alignment.CenterVertically) {
            Ring(figures, 84)
            Spacer(GlanceModifier.width(16.dp))
            Column(GlanceModifier.defaultWeight()) {
                Line("Eaten", "${Units.whole(figures.eaten)} kcal")
                figures.goal?.let { Line("Goal", "${Units.whole(it)} kcal") }
                Spacer(GlanceModifier.height(4.dp))
                Water(figures)
                Old(old)
            }
        }
    }

    @Composable
    private fun Ring(figures: FoodFigures, size: Int) =
        Box(GlanceModifier.size(size.dp).semantics { contentDescription = "Calories: ${figures.caloriesLine}" }, Alignment.Center) {
            Image(ImageProvider(ring(figures.caloriesShare.toFloat(), figures.isOver)), contentDescription = null, GlanceModifier.fillMaxSize())
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Words(Units.whole(abs(figures.left ?: figures.eaten)), 16.sp, bold = true)
                Words(if (figures.left == null) "kcal" else if (figures.isOver) "kcal over" else "kcal left", 10.sp, quiet = true)
            }
        }

    @Composable
    private fun Water(figures: FoodFigures, bar: Boolean = true) = Column(GlanceModifier.fillMaxWidth().semantics { contentDescription = "Water: ${figures.waterLine}" }) {
        Words("💧 ${figures.waterLine}", 12.sp)
        if (bar) LinearProgressIndicator(figures.waterShare.toFloat(), GlanceModifier.fillMaxWidth().height(4.dp), color = WATER_BLUE, backgroundColor = GlanceTheme.colors.surfaceVariant)
    }

    @Composable
    private fun Line(caption: String, value: String) = Row(GlanceModifier.fillMaxWidth()) {
        Words(caption, 13.sp, quiet = true, modifier = GlanceModifier.defaultWeight())
        Words(value, 13.sp)
    }

    /** A widget has no arc of its own to draw with. */
    private fun ring(share: Float, over: Boolean): Bitmap {
        val side = 240
        val width = 24f
        val colour = if (over) Color(0xFFEB9500) else Accent
        val bitmap = Bitmap.createBitmap(side, side, Bitmap.Config.ARGB_8888)
        val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE; strokeWidth = width; strokeCap = Paint.Cap.ROUND }
        Canvas(bitmap).apply {
            val edge = width / 2
            drawArc(edge, edge, side - edge, side - edge, 0f, 360f, false, paint.apply { color = colour.copy(alpha = 0.2f).toArgb() })
            if (share > 0) drawArc(edge, edge, side - edge, side - edge, -90f, 360 * share, false, paint.apply { color = colour.toArgb() })
        }
        return bitmap
    }
}

class WeekWidget : FiguresWidget<WeekFigures>(WidgetFigures.week, "Overview") {
    @Composable
    override fun Figures(figures: WeekFigures, old: String?, units: Units) = Column(GlanceModifier.fillMaxSize()) {
        val wide = LocalSize.current.width >= WIDE.width
        Words(figures.title, 12.sp, bold = true, quiet = true)
        if (figures.count == 0) {
            Spacer(GlanceModifier.defaultWeight())
            Words("No activities yet", 16.sp, bold = true, lines = 2)
            Spacer(GlanceModifier.defaultWeight())
        } else {
            Row(verticalAlignment = Alignment.Bottom) {
                Words(Units.duration(figures.movingS), 20.sp, bold = true)
                if (wide) Words("  ${figures.countLine}", 12.sp, quiet = true)
            }
            if (!wide) Words(figures.countLine, 12.sp, quiet = true)
            Spacer(GlanceModifier.defaultWeight())
            figures.groups.take(if (wide) 3 else 2).forEach { group ->
                Row(GlanceModifier.fillMaxWidth().semantics { contentDescription = "${group.label}: ${group.amount(units)}" }) {
                    Words(group.label, 13.sp, quiet = !wide, modifier = GlanceModifier.defaultWeight())
                    if (wide && group.hasDistance) Words(Units.duration(group.movingS) + "   ", 13.sp, quiet = true)
                    Words(group.amount(units), 13.sp)
                }
            }
        }
        Old(old)
    }
}

class FoodWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget = FoodWidget()
    override fun onEnabled(context: Context) { super.onEnabled(context); WidgetWork.start(context) }
}

class WeekWidgetReceiver : GlanceAppWidgetReceiver() {
    override val glanceAppWidget = WeekWidget()
    override fun onEnabled(context: Context) { super.onEnabled(context); WidgetWork.start(context) }
}

/** Asks the server for the widgets on the Home Screen: each half hour, soon after a miss, and just after midnight, when the day starts again. */
class WidgetWork(private val context: Context, parameters: WorkerParameters) : CoroutineWorker(context, parameters) {
    override suspend fun doWork(): Result {
        val kinds = placed(context)
        val work = WorkManager.getInstance(context)
        if (kinds.isEmpty()) {
            NAMES.forEach(work::cancelUniqueWork)
            return Result.success()
        }
        val app = context.applicationContext as HeadwindApplication
        val reached = withContext(Dispatchers.Main) { app.widgets.refresh(kinds) }
        redraw(context)
        val online = Constraints(requiredNetworkType = NetworkType.CONNECTED)
        if (!reached) work.enqueueUniqueWork(RETRY, ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<WidgetWork>().setInitialDelay(15, TimeUnit.MINUTES).setConstraints(online).build())
        work.enqueueUniqueWork(MIDNIGHT, ExistingWorkPolicy.REPLACE,
            OneTimeWorkRequestBuilder<WidgetWork>().setInitialDelay(WidgetFigures.untilTomorrow(ZonedDateTime.now()), TimeUnit.SECONDS).build())
        return Result.success()
    }

    companion object {
        private const val EVERY = "widgets"
        private const val RETRY = "widgets-retry"
        private const val MIDNIGHT = "widgets-midnight"
        private val NAMES = listOf(EVERY, RETRY, MIDNIGHT)

        fun start(context: Context) {
            val work = WorkManager.getInstance(context)
            work.enqueueUniqueWork("widgets-now", ExistingWorkPolicy.REPLACE, OneTimeWorkRequestBuilder<WidgetWork>().build())
            work.enqueueUniquePeriodicWork(EVERY, ExistingPeriodicWorkPolicy.KEEP, PeriodicWorkRequestBuilder<WidgetWork>(30, TimeUnit.MINUTES).build())
        }

        /** What is on the Home Screen. */
        private fun placed(context: Context): List<WidgetFigures.Kind<*>> {
            val manager = AppWidgetManager.getInstance(context) ?: return emptyList()
            fun has(receiver: Class<*>) = manager.getAppWidgetIds(ComponentName(context, receiver)).isNotEmpty()
            return listOfNotNull(WidgetFigures.food.takeIf { has(FoodWidgetReceiver::class.java) }, WidgetFigures.week.takeIf { has(WeekWidgetReceiver::class.java) })
        }

        /** Costs nothing with no widget on the screen. */
        suspend fun redraw(context: Context) {
            FoodWidget().updateAll(context)
            WeekWidget().updateAll(context)
        }
    }
}
