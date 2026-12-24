import Foundation
import Testing
@testable import Headwind

/// GET /api/v1/notices (api 16), as services/notices.for_phone writes it (tests/test_phone_notices.py), and where each row goes.
struct NoticeTests {
    private let server = URL(string: "https://bike.example.com")!

    private func list() throws -> NoticeList {
        let url = try #require(Bundle(for: BundleToken.self).url(forResource: "notices", withExtension: "json"))
        return try JSONDecoder.headwind.decode(NoticeList.self, from: Data(contentsOf: url))
    }

    @Test func theListDecodesInTheServersOrder() throws {
        let l = try list()
        #expect(l.count == 3 && l.waiting.map(\.key) == ["news", "check:uplift", "update"])
        #expect(l.putAway.map(\.key) == ["gear"])
        #expect(l.waiting[1].away == Notice.Away(label: "Not now", mark: "147") && l.waiting[0].away.label == "Dismiss")
        #expect(l.unseen == 2 && l.news.map(\.id) == [12, 11, 7])
        #expect(l.update?.action.external == true)
    }

    @Test func aRowOpensTheWebPageOnThePairedServer() throws {
        let l = try list()
        #expect(NoticeDestination.of(l.notices[1], in: l, server: server) == .web(URL(string: "https://bike.example.com/activities?check=uplift")!))
        #expect(NoticeDestination.of(l.notices[3], in: l, server: server) == .web(URL(string: "https://example.invalid/notes")!))
        let inAFolder = URL(string: "https://example.com/headwind/")!
        #expect(NoticeDestination.page("/riders/1#leftovers", external: false, server: inAFolder)?.absoluteString == "https://example.com/headwind/riders/1#leftovers")
    }

    @Test func onlyAWebAddressIsOpened() {
        #expect(NoticeDestination.page("tel:123", external: true, server: server) == nil)
        #expect(NoticeDestination.page("//elsewhere", external: false, server: server)?.host() == "bike.example.com")
        #expect(NoticeDestination.page("elsewhere", external: false, server: server) == nil)
    }

    @Test func oneItemOfNewsOpensItselfAndSeveralTheList() throws {
        var l = try list()
        #expect(NoticeDestination.of(l.notices[0], in: l, server: server) == .news)
        l.notices[0].count = 1
        #expect(NoticeDestination.of(l.notices[0], in: l, server: server) == .item(l.news[0]))
        l.news = []
        #expect(NoticeDestination.of(l.notices[0], in: l, server: server) == .news)
    }

    @Test func aGoalOpensTodayWhenItShowsGoals() {
        #expect(NoticeDestination.of(newsPage: "/goals", showsGoals: true, server: server) == .goals)
        #expect(NoticeDestination.of(newsPage: "/goals", showsGoals: false, server: server) == .web(URL(string: "https://bike.example.com/goals")!))
        #expect(NoticeDestination.of(newsPage: "/challenges/3", showsGoals: true, server: server) == .web(URL(string: "https://bike.example.com/challenges/3")!))
    }
}

private final class BundleToken {}
