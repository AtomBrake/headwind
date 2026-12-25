package io.github.atombrake.headwind

import android.graphics.Bitmap
import android.graphics.Canvas
import android.view.View
import android.view.ViewGroup
import android.widget.FrameLayout
import android.widget.TextView
import androidx.compose.ui.unit.DpSize
import androidx.compose.ui.unit.dp
import androidx.glance.appwidget.GlanceAppWidget
import androidx.glance.appwidget.compose
import io.github.atombrake.headwind.core.Overview
import io.github.atombrake.headwind.core.Today
import io.github.atombrake.headwind.core.WidgetFigures
import io.github.atombrake.headwind.core.WidgetMessage
import io.github.atombrake.headwind.core.figures
import io.github.atombrake.headwind.ui.FoodWidget
import io.github.atombrake.headwind.ui.WeekWidget
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.runBlocking
import kotlinx.coroutines.withContext
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test
import java.io.File

/** The Home Screen widgets, drawn as the launcher draws them, with the figures of the server. */
class WidgetsTest : LiveServerTest() {
    private val app get() = compose.activity.application as HeadwindApplication

    private fun refresh() = runBlocking { withContext(Dispatchers.Main) { app.widgets.refresh(listOf(WidgetFigures.food, WidgetFigures.week)) } }

    /** The widget at a size, laid out. A picture of it stays in the files of the app, to look at. */
    private fun draw(widget: GlanceAppWidget, width: Int, name: String): View {
        val size = DpSize(width.dp, 120.dp)
        val drawn = runBlocking { widget.compose(app, size = size) }
        val density = app.resources.displayMetrics.density
        val (w, h) = (width * density).toInt() to (120 * density).toInt()
        lateinit var view: View
        compose.runOnUiThread {
            view = drawn.apply(compose.activity, FrameLayout(compose.activity))
            view.measure(View.MeasureSpec.makeMeasureSpec(w, View.MeasureSpec.EXACTLY), View.MeasureSpec.makeMeasureSpec(h, View.MeasureSpec.EXACTLY))
            view.layout(0, 0, w, h)
            val picture = Bitmap.createBitmap(w, h, Bitmap.Config.ARGB_8888).also { view.draw(Canvas(it)) }
            File(app.filesDir, "widget-$name.png").outputStream().use { picture.compress(Bitmap.CompressFormat.PNG, 100, it) }
        }
        return view
    }

    private fun texts(view: View): List<String> = when (view) {
        is TextView -> listOf(view.text.toString())
        is ViewGroup -> (0 until view.childCount).flatMap { texts(view.getChildAt(it)) }
        else -> emptyList()
    }

    private fun clickable(view: View): View? = if (view.hasOnClickListeners()) view else (view as? ViewGroup)?.let { g -> (0 until g.childCount).firstNotNullOfOrNull { clickable(g.getChildAt(it)) } }

    @Test fun theyShowTheFiguresOfTheServer() {
        assertTrue(refresh())
        val food = runBlocking { api.get<Today>("today") }.figures
        listOf("small" to 140, "wide" to 260).forEach { (size, width) ->
            val shown = texts(draw(FoodWidget(), width, "food-$size"))
            assertTrue("$shown has the water", shown.any { food.waterLine in it })
            assertTrue("$shown has the calories", shown.any { it.startsWith("kcal") })
        }
        val week = runBlocking { api.get<Overview>("overview") }.figures
        listOf("small" to 140, "wide" to 260).forEach { (size, width) ->
            val shown = texts(draw(WeekWidget(), width, "week-$size"))
            assertTrue("$shown has the week", shown.any { week.title in it })
            if (week.count == 0) assertTrue("No activities yet" in shown) else assertTrue("$shown has the count", shown.any { week.countLine in it })
        }
    }

    @Test fun aTapOpensItsTab() {
        refresh()
        tab("Activities")
        waitForTag("activities")
        val week = draw(WeekWidget(), 260, "week-wide")
        compose.runOnUiThread { clickable(week)!!.performClick() }
        waitForTag("overview-weekly-chart")
    }

    @Test fun withNoServerTheyAskYouToPair() {
        refresh()
        compose.runOnUiThread { session.unpair() }
        compose.waitForIdle()
        assertEquals(WidgetMessage.NotPaired.title, texts(draw(FoodWidget(), 140, "not-paired")).first())
    }
}
