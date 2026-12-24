package io.github.atombrake.headwind.core

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import java.time.LocalDateTime
import java.time.ZoneId
import java.time.ZoneOffset
import java.time.format.DateTimeFormatter
import java.time.format.FormatStyle

/**
 * GET /api/v1/notices (api 16; services/notices.for_phone): what's waiting for the athlete, most urgent first, and the last 90 days' news.
 * The words, the order, what's switched off and what's put away are all the server's. The same as ios/Headwind/Notices/NoticeStore.swift.
 */
@Serializable
data class NoticeList(
    /** How many aren't put away: the Today tab's badge. */
    val count: Int,
    val notices: List<Notice>,
    val news: List<NewsItem>,
) {
    val waiting: List<Notice> get() = notices.filter { !it.hidden }
    val putAway: List<Notice> get() = notices.filter { it.hidden }
    val unseen: Int get() = news.count { !it.seen }

    /** A newer Headwind, which the Settings tab says too. */
    val update: Notice? get() = notices.firstOrNull { it.key == "update" }
}

@Serializable
data class Notice(
    val key: String,
    val level: String,
    val text: String,
    val hint: String = "",
    val count: Int = 1,
    val hidden: Boolean = false,
    val action: Action,
    val away: Away,
) {
    /** [url]: a path on the server, or a whole address when [external]. */
    @Serializable data class Action(val url: String? = null, val label: String, val external: Boolean = false)

    /** Not now, or Dismiss on the news. [mark] goes back as it came: it says what this list showed, so anything newer isn't put away with it. */
    @Serializable data class Away(val label: String, val mark: String)
}

@Serializable
data class NewsItem(val id: Int, val kind: String, val title: String, val body: String = "", val at: String, val seen: Boolean) {
    /** When it happened, here: the server sends "2026-12-20 08:00:00", UTC. */
    fun shownAt(zone: ZoneId = ZoneId.systemDefault()): String = runCatching {
        LocalDateTime.parse(at.take(19).replace(' ', 'T')).atOffset(ZoneOffset.UTC).atZoneSameInstant(zone)
            .format(DateTimeFormatter.ofLocalizedDateTime(FormatStyle.MEDIUM, FormatStyle.SHORT))
    }.getOrDefault("")
}

@Serializable
data class NewsPage(val url: String)

/** Where a row goes: the app's own screen when it has one for it, else the web page. */
sealed interface NoticeDestination {
    /** The News list (several unseen). */
    data object News : NoticeDestination

    /** One piece of news, marked seen as it's opened. */
    data class Item(val item: NewsItem) : NoticeDestination

    /** Today, which has the goals. */
    data object Goals : NoticeDestination
    /** The To check list, of one kind of check. */
    data class ToCheck(val kind: String) : NoticeDestination
    data class Web(val url: String) : NoticeDestination

    companion object {
        fun of(notice: Notice, list: NoticeList, server: String): NoticeDestination? {
            if (notice.key.startsWith("check:")) return ToCheck(notice.key.removePrefix("check:"))
            if (notice.key == "news") {
                val item = list.news.firstOrNull { !it.seen }
                return if (notice.count == 1 && item != null) Item(item) else News
            }
            return notice.action.url?.let { page(it, notice.action.external, server) }?.let(::Web)
        }

        /** Where an opened piece of news goes: a goal to Today, when Goals is on. A challenge's or a race's standings are only on the web. */
        fun ofNewsPage(path: String, showsGoals: Boolean, server: String): NoticeDestination? =
            if (path == "/goals" && showsGoals) Goals else page(path, external = false, server)?.let(::Web)

        fun page(url: String, external: Boolean, server: String): String? = when {
            external -> url.takeIf { it.startsWith("https://", ignoreCase = true) || it.startsWith("http://", ignoreCase = true) }
            url.startsWith("/") -> server.trimEnd('/') + url
            else -> null
        }
    }
}

/** The notices as the server last gave them, for the Today tab's badge and card, the Notices screen and Settings. */
class NoticeStore(private val session: Session) {
    /** null until the server has answered, and for one from before api 16 (it answers 404): nothing about notices shows. */
    var list by mutableStateOf<NoticeList?>(null)
        private set

    /** Goes up when the list is replaced by an answer, so a slower load that began before it doesn't put the old list back. */
    private var answered by mutableIntStateOf(0)

    val count: Int get() = list?.count ?: 0

    suspend fun load() {
        val began = answered
        val pairing = session.pairing
        try {
            val fresh = session.load<NoticeList>("notices")
            if (answered == began && session.pairing == pairing) list = fresh
        } catch (e: AppError) {
            // Offline: what was last known stays.
            if (e.isNotFound && session.pairing == pairing) list = null
        }
    }

    /** Not now or Dismiss. The reply is the list as it is after. */
    suspend fun putAway(key: String, mark: String) {
        val body = JsonObject(mapOf("key" to JsonPrimitive(key), "mark" to JsonPrimitive(mark)))
        val fresh = session.call { it.post<NoticeList>("notices/away", body) }
        answered++
        list = fresh
    }

    /** Everything seen, up to the newest item in the list. */
    suspend fun dismissNews() {
        list?.news?.firstOrNull()?.let { putAway("news", it.id.toString()) }
    }

    /** Marks an item seen and gives the path of the page it's about. */
    suspend fun open(item: NewsItem): String {
        val page = session.call { it.post<NewsPage>("news/${item.id}/open", JsonObject(emptyMap())) }
        load()
        return page.url
    }

    /** Paired with another server: the old one's notices go. */
    fun forget() {
        answered++
        list = null
    }
}
