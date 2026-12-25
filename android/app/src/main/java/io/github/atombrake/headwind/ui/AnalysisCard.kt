package io.github.atombrake.headwind.ui

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.testTag
import androidx.compose.ui.unit.dp
import io.github.atombrake.headwind.core.ActivityDetail
import io.github.atombrake.headwind.core.AppError
import io.github.atombrake.headwind.core.Session
import kotlinx.coroutines.launch
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.buildJsonObject

@Serializable private data class AnalysisReply(val kudos: String)

/** The coach reads the activity's history and then writes: a local model can take minutes. */
private const val PATIENCE_S = 300L

/**
 * The AI coach's analysis of one of your own activities, as the web page's card and the iPhone's, with the button that writes it or writes it
 * again (POST /api/v1/activities/<id>/analysis, api 25), in the personality last selected on the web. Without a text, the card shows only if
 * the server can write one.
 */
@Composable
internal fun AnalysisCard(path: String, detail: ActivityDetail, session: Session, onWritten: (String) -> Unit) {
    val scope = rememberCoroutineScope()
    var writing by remember(path) { mutableStateOf(false) }
    var problem by remember(path) { mutableStateOf<String?>(null) }
    val text = detail.analysis(coachOn = true)
    val canWrite = session.info?.canWriteAnalysis == true
    val analysing = detail.analysing == true
    if (text == null && !canWrite && !analysing) return

    fun write() {
        if (writing) return
        writing = true
        problem = null
        scope.launch {
            try {
                onWritten(session.call { it.post<AnalysisReply>("$path/analysis", buildJsonObject {}, PATIENCE_S) }.kudos)
            } catch (e: AppError) {
                // The connection went (the phone slept, say), but the server continues: possibly the text is there
                val now = if (!e.isNetwork) null else try {
                    session.load<ActivityDetail>(path).analysis(coachOn = true)
                } catch (_: AppError) {
                    null
                }
                if (now != null && now != text) onWritten(now)
                else problem = e.message + if (e.isNetwork) " Possibly the server still writes the analysis. Refresh the activity in a minute to see it." else ""
            } finally {
                writing = false
            }
        }
    }

    CardContent("AI Coaching Analysis") {
        text?.let { SelectionContainer { Text(it, Modifier.testTag("ai-analysis")) } }
        problem?.let { Text(it, Modifier.testTag("ai-problem"), color = MaterialTheme.colorScheme.error) }
        when {
            writing -> Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CircularProgressIndicator(Modifier.size(20.dp), strokeWidth = 2.dp)
                Text("The AI coach writes the analysis. This can take a minute.", color = MaterialTheme.colorScheme.onSurfaceVariant)
            }
            analysing && text == null -> Text("The AI coach analyses this activity now. Refresh the activity in a minute to see the text.",
                color = MaterialTheme.colorScheme.onSurfaceVariant)
            canWrite -> OutlinedButton(onClick = ::write, Modifier.testTag("ai-write")) { Text(if (text == null) "Analyse activity" else "Regenerate") }
        }
    }
}
