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
}
