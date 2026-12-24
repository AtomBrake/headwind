import Foundation
import Testing
@testable import Headwind

/// GET /api/v1/activities/<id>'s findings (api 9), as routes/api_v1._findings and services/elevation.finding write them.
private let waitingJSON = """
{"id": "s", "own": true, "findings": [{"kind": "climb", "waiting": true, "can_revert": false, "title": "This climb looks wrong",
  "text": "Headwind asks because the recording leaves the ground. Nothing changes until you answer.",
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
                "The recording leaves the ground from 7.9 to 9.1 km (302 m too high at the maximum, compared with the recording near it). If you use the ground's "
                + "heights only for that stretch, and keep all other recorded heights, the climb is approximately 608 m.")
        let place = Finding.Place(label: "7.9 to 9.2 km", fromD: 7900, toD: 9150, line: [])
        #expect(FindingWords.stretches(one, units: Units(system: "metric"), places: [place])?.hasPrefix("The recording leaves the ground from 7.9 to 9.2 km (") == true)
        let two = Finding.Climb(recordedM: 912, mapM: 601, patchedM: 608, source: "recorded",
                                stretches: [.init(startM: 0, endM: 400, peakM: -120, extraM: 90), .init(startM: 7900, endM: 9100, peakM: 301.5)])
        let words = FindingWords.stretches(two, units: Units(system: "imperial")) ?? ""
        #expect(words.hasPrefix("The recording leaves the ground from 0.0 to 0.2 mi (394 ft too low at the maximum, compared with the recording near it) and from 4.9 to 5.7 mi"))
        #expect(words.contains("If you use the ground's heights only for those stretches"))
        #expect(FindingWords.stretches(Finding.Climb(recordedM: nil, mapM: 601, patchedM: nil, source: "recorded", stretches: []),
                                       units: Units(system: "metric")) == nil)
    }

    // MARK: inputs, places and the history (api 13, 16)

    private let upliftJSON = #"""
    {"id": "u", "findings": [{"kind": "uplift", "waiting": true, "title": "This looks like an uplift day",
      "answers": [{"id": "uplift", "label": "Count it as an uplift day", "confirm": null, "input": {"type": "lifts", "label": "The climbs that you did in a lift or a van",
                   "options": [{"t0": 522, "t1": 980, "gain_m": 240.4, "ticked": true}, {"t0": 2200, "t1": 3000, "gain_m": 90, "ticked": false}]}},
                  {"id": "keep", "label": "It wasn't, keep it as it is", "confirm": null}],
      "uplift": {"snow": false, "climbs": [{"t0": 522, "t1": 980, "gain_m": 240.4, "secs": 370, "vam": 2300, "why": "fast", "lift": true, "ticked": true},
                                           {"t0": 2200, "t1": 3000, "gain_m": 90, "secs": 800, "vam": null, "why": null, "lift": false, "ticked": false}]},
      "show": [{"label": "+8:42", "from_d": 941, "to_d": 1380, "line": [[51.1, -3.2], [51.2, -3.2]]},
               {"label": "+36:40", "from_d": 4961, "to_d": 5989, "line": []}]}],
     "changes": [{"id": 4, "kind": "distance", "what": "Distance taken from the GPS", "figures": [{"column": "distance", "label": "Distance",
                  "before": "43.9 km", "after": "34.2 km"}], "by_athlete": false, "at": "2026-12-24 09:19:13",
                  "note": "Done automatically, 24 Dec 2026, 09:19", "undone": false, "can_undo": true, "blocked_by": null}]}
    """#

    @Test func theLiftsPlacesAndChangesDecode() throws {
        let d = try JSONDecoder.headwind.decode(ActivityDetail.self, from: Data(upliftJSON.utf8))
        let f = try #require(d.findings?.first)
        let input = try #require(f.answers[0].input)
        #expect(input.type == "lifts" && input.options?.map(\.ticked) == [true, false] && f.answers[1].input == nil)
        #expect(f.show?.first?.fromD == 941 && f.show?.first?.line.count == 2 && f.show?.last?.line.isEmpty == true)
        let climb = try #require(f.uplift?.climbs.first)
        #expect(FindingWords.lift(try #require(input.options?.first), climb: climb, units: Units(system: "metric")) == "+8:42 · 240 m up in 6:10")
        #expect(FindingWords.why(climb.why, sport: "ridden") == "faster than a person rides" && FindingWords.why(nil, sport: "ridden") == "ridden")
        let c = try #require(d.changes?.first)
        #expect(c.canUndo && !c.undone && c.blockedBy == nil && c.figures.first?.after == "34.2 km")
    }

    @Test func anAnswersBody() throws {
        func json(_ body: FindingAnswerBody) throws -> String {
            let e = JSONEncoder()
            e.outputFormatting = .sortedKeys
            return String(decoding: try e.encode(body), as: UTF8.self)
        }
        #expect(try json(.init()) == "{}")
        #expect(try json(.init(input: .datetime("2026-10-20T18:30"))) == #"{"input":"2026-10-20T18:30"}"#)
        #expect(try json(.init(input: .lifts([.init(t0: 522, t1: 980, ticked: false)]))) == #"{"input":[{"t0":522,"t1":980,"ticked":false}]}"#)
    }

    @Test func aDateIsSentAsTheWallClock() {
        let when = Calendar(identifier: .gregorian).date(from: DateComponents(year: 2026, month: 3, day: 4, hour: 5, minute: 6))!
        #expect(FindingWords.wallClock(when) == "2026-03-04T05:06")
    }

    @Test func theShadedPartOfAChart() {
        let points = [0.0, 0, 500, 1000].map { ActivityDetail.Point(d: $0, v: 1) }
        func span(_ from: Double, _ to: Double) -> ClosedRange<Double>? {
            ChartSpan.of(.init(label: "", fromD: from, toD: to, line: []), in: points)
        }
        #expect(span(200, 400) == 200...400)
        #expect(span(3, 3) == 0...15)                       // one reading at the start: wide enough to see, and inside the chart
        #expect(span(900, 2000) == 900...1000)
        #expect(span(1200, 1300) == nil)
        #expect(ChartSpan.of(.init(label: "", fromD: 0, toD: 1, line: []), in: []) == nil)
    }

    @Test func theToCheckListDecodes() throws {
        let json = #"""
        {"total": 2, "offset": 0, "counts": [{"kind": "climb", "n": 2, "text": "2 activities climb far"}],
         "items": [{"id": "s", "name": "Spiky", "sport": "Ride", "label": "Ride", "group": "ride", "date": "2021-04-18T12:00:00", "distance_m": 30000,
                    "moving_s": 5400, "elev_m": 900, "city": null, "own": true,
                    "findings": [{"kind": "climb", "title": "This climb looks wrong", "says": "900 m recorded, 601 m by the map"}]}]}
        """#
        let page = try JSONDecoder.headwind.decode(ToCheckPage.self, from: Data(json.utf8))
        #expect(page.total == 2 && page.counts.first?.n == 2 && page.items.first?.findings.first?.says != nil)
        #expect(page.items.first?.activity.title == "Spiky" && page.items.first?.activity.isOwn == true)
    }
}
