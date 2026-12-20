import Foundation
import Testing
@testable import Headwind

/// GET /api/v1/activities/<id>'s findings (api 9), as routes/api_v1._findings and services/elevation.finding write them.
private let waitingJSON = """
{"id": "s", "own": true, "findings": [{"kind": "climb", "waiting": true, "can_revert": false, "title": "This climb looks wrong",
  "text": "Flagged because the recording leaves the ground. Nothing changes until you choose.",
  "answers": [{"id": "stretches", "label": "Fix that stretch", "confirm": "Use the ground's heights where the recording left it?"},
              {"id": "ground", "label": "Use the ground's heights", "confirm": "Use the ground's heights for this activity?"},
              {"id": "keep", "label": "Keep what was recorded", "confirm": null}],
  "climb": {"recorded_m": 912.4, "map_m": 601.0, "patched_m": 608.3, "source": "recorded",
            "stretches": [{"start_m": 7900.0, "end_m": 9100.0, "peak_m": 301.5, "extra_m": 600.2}]}}]}
"""

struct FindingTests {
    @Test func aWaitingClimbDecodesWithItsAnswers() throws {
        let d = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(waitingJSON.utf8))
        let f = try #require(d.findings?.first)
        #expect(f.kind == "climb" && f.waiting && f.canRevert == false)
        #expect(f.answers.map(\.id) == ["stretches", "ground", "keep"])
        #expect(f.answers[2].confirm == nil && f.answers[0].confirm != nil)
        let climb = try #require(f.climb)
        #expect(climb.recordedM == 912.4 && climb.mapM == 601 && climb.patchedM == 608.3 && climb.source == "recorded")
        #expect(climb.stretches.first?.startM == 7900 && climb.stretches.first?.peakM == 301.5)
    }

    @Test func anOlderServerOrAFriendsActivity() throws {
        let old = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(#"{"id": "a"}"#.utf8))
        #expect(old.findings == nil)
        let friends = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(#"{"id": "a", "own": false, "findings": []}"#.utf8))
        #expect(friends.findings?.isEmpty == true)
    }

    @Test func aKindThisAppDoesntKnowStillDecodes() throws {
        let json = #"{"id": "a", "findings": [{"kind": "sport", "waiting": true, "title": "A run?", "answers": [{"id": "run", "label": "It was a run"}]}]}"#
        let f = try #require(try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(json.utf8)).findings?.first)
        #expect(f.climb == nil && f.text == nil && f.answers.first?.label == "It was a run")
    }

    @Test func theReplyToAnAnswer() throws {
        let json = #"""
        {"id": "s", "elev_m": 608, "findings": [{"kind": "climb", "waiting": false, "can_revert": true, "title": "Heights partly from the map",
         "text": "…", "answers": [{"id": "revert", "label": "Use the recorded heights", "confirm": null}],
         "climb": {"recorded_m": 900, "map_m": 601.0, "patched_m": 608.3, "source": "patched", "stretches": []}}]}
        """#
        let reply = try JSONDecoder.headwind.decode(FindingReply.self, from: Data(json.utf8))
        #expect(reply.elevM == 608 && reply.findings.first?.canRevert == true && reply.findings.first?.answers.map(\.id) == ["revert"])
    }

    @Test func theStretchesInWordsAsTheWebSaysThem() {
        let one = Finding.Climb(recordedM: 912, mapM: 601, patchedM: 608, source: "recorded",
                                stretches: [.init(startM: 7900, endM: 9100, peakM: 301.5, extraM: 600)])
        #expect(FindingWords.stretches(one, units: Units(system: "metric")) ==
                "The recording leaves the ground from 7.9 to 9.1 km (up to 302 m above it). Replacing only that stretch with the ground's "
                + "heights, and keeping the rest as recorded, makes the climb about 608 m.")
        let two = Finding.Climb(recordedM: 912, mapM: 601, patchedM: 608, source: "recorded",
                                stretches: [.init(startM: 0, endM: 400, peakM: -120, extraM: 90), .init(startM: 7900, endM: 9100, peakM: 301.5)])
        let words = FindingWords.stretches(two, units: Units(system: "imperial")) ?? ""
        #expect(words.hasPrefix("The recording leaves the ground from 0.0 to 0.2 mi (up to 394 ft below it) and from 4.9 to 5.7 mi"))
        #expect(words.contains("Replacing only those stretches"))
        #expect(FindingWords.stretches(Finding.Climb(recordedM: nil, mapM: 601, patchedM: nil, source: "recorded", stretches: []),
                                       units: Units(system: "metric")) == nil)
    }
}
