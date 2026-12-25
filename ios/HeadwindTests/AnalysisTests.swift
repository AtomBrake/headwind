import Foundation
import Testing
@testable import Headwind

/// The AI coach's analysis on an activity (`kudos` in GET /api/v1/activities/<id>), shown where the web page shows it.
struct AnalysisTests {
    private func detail(_ json: String) throws -> ActivityDetail {
        try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(json.utf8))
    }

    @Test func yourOwnShowsWithItsParagraphs() throws {
        let d = try detail(#"{"id": "a", "own": true, "kudos": "Good climb.\n\nRest tomorrow.\n"}"#)
        #expect(d.analysis(coachOn: true) == "Good climb.\n\nRest tomorrow.")
        #expect(d.analysis(coachOn: false) == nil)
    }

    @Test func aFriendsAndOneWithNoTextShowNothing() throws {
        #expect(try detail(#"{"id": "a", "own": false, "kudos": "Good climb."}"#).analysis(coachOn: true) == nil)
        #expect(try detail(#"{"id": "a", "own": true, "kudos": null}"#).analysis(coachOn: true) == nil)
        #expect(try detail(#"{"id": "a", "own": true, "kudos": " "}"#).analysis(coachOn: true) == nil)
    }

    @Test func theCoachCanBeOff() {
        #expect(!PingInfo(api: 24, featuresOff: ["coach"]).isOn(.coach) && PingInfo(api: 24).isOn(.coach))
    }
}
