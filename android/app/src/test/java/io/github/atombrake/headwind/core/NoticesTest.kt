package io.github.atombrake.headwind.core

import kotlinx.serialization.serializer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.time.ZoneId

/** GET /api/v1/notices (api 16), as services/notices.for_phone writes it, and where each row goes; as NoticeTests on iOS. */
class NoticesTest {
    private val server = "https://bike.example.com"
    private val list: NoticeList = ApiClient.reply(
        requireNotNull(javaClass.classLoader!!.getResourceAsStream("notices.json")).readBytes(), 200, serializer<NoticeList>(),
    )

    @Test fun theListDecodesInTheServersOrder() {
        assertEquals(3, list.count)
        assertEquals(listOf("news", "check:uplift", "update"), list.waiting.map { it.key })
        assertEquals(listOf("gear"), list.putAway.map { it.key })
        assertEquals(Notice.Away("Not now", "147"), list.waiting[1].away)
        assertEquals(2, list.unseen)
        assertTrue(list.update!!.action.external)
    }

    @Test fun aRowOpensTheWebPageOnThePairedServer() {
        assertEquals(NoticeDestination.Web("$server/activities?check=uplift"), NoticeDestination.of(list.notices[1], list, server))
        assertEquals(NoticeDestination.Web("https://example.invalid/notes"), NoticeDestination.of(list.notices[3], list, server))
        assertNull(NoticeDestination.page("tel:123", external = true, server))
        assertNull(NoticeDestination.page("elsewhere", external = false, server))
    }

    @Test fun oneItemOfNewsOpensItselfAndSeveralTheList() {
        assertEquals(NoticeDestination.News, NoticeDestination.of(list.notices[0], list, server))
        val one = list.notices[0].copy(count = 1)
        assertEquals(NoticeDestination.Item(list.news[0]), NoticeDestination.of(one, list, server))
        assertEquals(NoticeDestination.News, NoticeDestination.of(one, list.copy(news = emptyList()), server))
    }

    @Test fun aGoalOpensTodayWhenGoalsAreOn() {
        assertEquals(NoticeDestination.Goals, NoticeDestination.ofNewsPage("/goals", showsGoals = true, server))
        assertEquals(NoticeDestination.Web("$server/goals"), NoticeDestination.ofNewsPage("/goals", showsGoals = false, server))
        assertEquals(NoticeDestination.Web("$server/challenges/3"), NoticeDestination.ofNewsPage("/challenges/3", showsGoals = true, server))
    }

    @Test fun newsShowsWhenItHappenedHere() {
        assertTrue(list.news[0].shownAt(ZoneId.of("Asia/Tokyo")).contains("5:00") || list.news[0].shownAt(ZoneId.of("Asia/Tokyo")).contains("17:00"))
        assertEquals("", list.news[0].copy(at = "soon").shownAt())
    }
}
