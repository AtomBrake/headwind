import Foundation
import Testing
@testable import Headwind

/// A segment's page (GET /api/v1/segments/<id>) as routes/api_v1.segment_detail writes it.
struct SegmentTests {
    private func efforts(_ json: String) throws -> [SegmentPage.Effort] {
        let page = #"{"id": 1, "name": "The Hill", "sport": "ride", "efforts": ["# + json + "]}"
        return try JSONDecoder.headwind.decode(SegmentPage.self, from: Data(page.utf8)).efforts
    }

    @Test func aStopShowsBelowTheTime() throws {
        let e = try efforts(#"{"id": 1, "activity_id": "a", "elapsed_s": 320, "paused_s": 200}, {"id": 2, "activity_id": "b", "elapsed_s": 4000, "paused_s": 3665}"#)
        #expect(e.map(\.pausedText) == ["3:20 paused", "1:01:05 paused"])
        #expect(e[0].elapsedS == 320)                                       // the time keeps the stop
    }

    @Test func noStopNotKnownAndAnOlderServerShowNothing() throws {
        let e = try efforts(#"{"id": 1, "activity_id": "a", "elapsed_s": 90, "paused_s": 0}, {"id": 2, "activity_id": "b", "elapsed_s": 91, "paused_s": null}, {"id": 3, "activity_id": "c", "elapsed_s": 92}"#)
        #expect(e.allSatisfy { $0.pausedText == nil })
    }

    @Test func whyASegmentHasNoEfforts() throws {
        func page(_ more: String) throws -> SegmentPage {
            try JSONDecoder.headwind.decode(SegmentPage.self, from: Data(#"{"id": 1, "name": "Lane", "sport": "foot", "efforts": []\#(more)}"#.utf8))
        }
        let why = try #require(try page(#", "no_efforts": {"rule": "A rule.", "reasons": ["3 rides.", "1 swim."], "reverse_id": 7, "on_web": null}"#).noEfforts)
        #expect(why.rule == "A rule." && why.reasons == ["3 rides.", "1 swim."] && why.reverseId == 7 && why.onWeb == nil)
        #expect(try page(#", "no_efforts": null"#).noEfforts == nil && page("").noEfforts == nil)        // null, and an older server
    }

    @Test func theListOfSegmentsIsFoundAndSorted() throws {
        let list = try JSONDecoder.headwind.decode(SegmentList.self, from: Data(#"""
        {"sport": "ride", "only": null, "sports": [{"key": "ride", "label": "Ride", "icon": "x", "count": 3}], "segments": [
        {"id": 3, "name": "Zig Hill", "distance_m": 900, "efforts": 0, "best_s": null, "pr_date": null, "fastest": [], "held_label": null, "private": true},
        {"id": 2, "name": "Alder Lane", "distance_m": 1200, "efforts": 1, "best_s": 90, "pr_date": "2026-10-02", "fastest": ["Sam", "Alex"], "held_label": "From Sam", "private": false},
        {"id": 1, "name": "beech hill", "distance_m": null, "efforts": 4, "best_s": 200, "pr_date": "2026-10-01", "fastest": ["Me"], "held_label": null, "private": false}]}
        """#.utf8))
        func ids(_ find: String, _ order: SegmentList.Order) -> [Int] { list.shown(find: find, order: order).map(\.id) }
        #expect(ids("", .newest) == [3, 2, 1] && ids("", .name) == [2, 1, 3] && ids("", .most) == [1, 2, 3])
        #expect(ids("", .fewest) == [3, 2, 1] && ids("", .longest) == [2, 3, 1] && ids(" HILL ", .newest) == [3, 1])
        #expect(list.segments[0].private && list.segments[1].fastest == ["Sam", "Alex"] && list.segments[2].distanceM == nil)
        func ping(_ api: Int) throws -> PingInfo { try JSONDecoder.headwind.decode(PingInfo.self, from: Data(#"{"api": \#(api)}"#.utf8)) }
        #expect(try ping(43).hasSegmentList && !ping(42).hasSegmentList)
    }

    /// One effort beside another (GET /api/v1/segments/<id>/efforts/<effort>), as services/segment_compare.compare writes it.
    private func compared() throws -> SegmentEffortPage {
        try JSONDecoder.headwind.decode(SegmentEffortPage.self, from: Data(#"""
        {"segment": {"id": 1, "name": "The Hill", "sport": "ride", "rate": "speed", "distance_m": 400}, "line": [[51, -1], [51.001, -1], [51.002, -1], [51.003, -1], [51.004, -1]],
         "grid_m": [0, 100, 200, 300, 400], "ahead_s": [0, 5, null, -20, -15], "gained": null,
         "lost": {"from_m": 200, "to_m": 240, "secs": 30, "text": "30 s", "i0": 2, "i1": 3}, "summary": "You finished 15 s behind Sam.", "notes": ["A note."],
         "efforts": [
          {"id": 5, "activity_id": "a", "label": "You", "own": true, "elapsed_s": 75, "stopped_s": 30, "without_stops_s": 45, "avg_power_w": 210, "hr": null, "power": null,
           "stops": [{"secs": 30, "from_s": 20, "at_m": 210, "point": [51.002, -1]}], "secs": [0, 10, 20, 60, 75], "speed": [10, 10, 2, 2, 10]},
          {"id": 6, "activity_id": "b", "label": "Sam", "own": false, "elapsed_s": 60, "stops": [], "stopped_s": 0, "without_stops_s": 60,
           "secs": [0, 15, null, 40, 60], "speed": [7, 7, null, 7, 7], "hr": [140, 141, null, 143, 144], "power": null}],
         "choices": [{"id": 6, "group": "PRs", "label": "PR of Sam"}, {"id": 7, "group": "Your other efforts", "label": "1:20"}, {"id": 8, "group": "Your other efforts", "label": "1:22"}]}
        """#.utf8))
    }

    @Test func anEffortBesideAnother() throws {
        let p = try compared()
        #expect(p.aheadS == [0, 5, nil, -20, -15] && p.gained == nil && p.lost?.secs == 30 && p.lost?.text == "30 s")
        #expect(p.efforts[0].stops.first?.atM == 210 && p.efforts[0].withoutStopsS == 45 && p.efforts[0].avgPowerW == 210)
        #expect(p.groups == ["PRs", "Your other efforts"] && p.place(at: 260) == 3)
    }

    @Test func aChartOfAFewDaysShowsTheirDates() throws {
        func days(_ texts: String...) -> [Date] { texts.compactMap(SegmentDates.day) }
        #expect(SegmentDates.marks(days("2026-11-02", "2026-11-01")) == days("2026-11-01", "2026-11-02"))
        #expect(SegmentDates.marks(days("2026-11-01", "2026-11-02", "2026-11-11")) == days("2026-11-01", "2026-11-06", "2026-11-11"))
        #expect(SegmentDates.marks(days("2026-11-01", "2026-11-01")).count == 1 && SegmentDates.marks([]).isEmpty)
    }

    @Test func whereTheOtherAthleteWasAtThatMoment() throws {
        let sam = try compared().efforts[1]
        #expect(sam.place(after: 0) == 0 && sam.place(after: 18) == 1 && sam.place(after: 45) == 3 && sam.place(after: 99) == 4)
        #expect(sam.place(after: 30) == nil)                                // the part that Sam keeps private
    }

    @Test func theEffortScreenNeedsANewerServer() throws {
        func ping(_ json: String) throws -> PingInfo { try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8)) }
        #expect(try ping(#"{"api": 40}"#).hasEffortScreen && !ping(#"{"api": 39}"#).hasEffortScreen)
        #expect(try !ping(#"{"api": 40, "features_off": ["segments"]}"#).hasEffortScreen)
    }
}
