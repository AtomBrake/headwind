import CoreLocation
import Foundation
import Testing
@testable import Headwind

/// Where an activity is cut (CropEnds, for GET /api/v1/activities/<id>/crop): the same cases as CropTest.kt in the Android app.
struct CropTests {
    /// Out along a road for 100 s and back on it, a point each 10 s, at 10 m/s, started at 23:59:00.
    private func ends() throws -> CropEnds {
        let t = (0...20).map { Double($0 * 10) }
        let m = t.map { $0 <= 100 ? $0 * 10 : (200 - $0) * 10 }
        let ll = m.map { "[\(51 + $0 / 111_195), -1.0]" }.joined(separator: ",")
        let d = t.map { "\($0 * 10)" }.joined(separator: ",")
        let json = """
        {"t": [\(t.map { "\($0)" }.joined(separator: ","))], "ll": [\(ll)], "d": [\(d)], "v": null, "hr": null,
         "first": 0, "last": 200, "start": 0, "end": 200, "min_s": 10, "clock_s": 86340}
        """
        return CropEnds(try JSONDecoder.headwind.decode(CropPage.self, from: Data(json.utf8)))
    }

    @Test func theEndsStayInsideAndApart() throws {
        var e = try ends()
        #expect(!e.cutsSomething)
        e.move(.start, to: -5)
        #expect(e.start == 0)
        e.move(.end, to: 150.4)
        #expect(e.end == 150 && e.cutsSomething)
        e.move(.start, to: 199)
        #expect(e.start == 140)
        e.move(.end, to: 0)
        #expect(e.end == 150)
        e.move(.end, to: 900)
        #expect(e.end == 200)
    }

    @Test func itSaysWhatIsCutAndKept() throws {
        var e = try ends()
        #expect(e.summary { "\(Int($0)) m" } == "Nothing to cut off yet: 2000 m in 3:20.")
        e.move(.start, to: 65)
        #expect(e.summary { "\(Int($0)) m" } == "Cuts off the first 1:05. Keeps 1350 m in 2:15.")
        e.move(.end, to: 180)
        #expect(e.summary { "\(Int($0)) m" } == "Cuts off the first 1:05 and the last 0:20. Keeps 1150 m in 1:55.")
        #expect(e.clock(0) == "23:59:00" && e.clock(65) == "00:00:05")
    }

    @Test func theLineIsCutBetweenThePoints() throws {
        let e = try ends()
        let line = e.line(5, 25)
        #expect(line.count == 4)
        #expect(abs((line[0].latitude - 51) * 111_195 - 50) < 0.1 && abs((line[3].latitude - 51) * 111_195 - 250) < 0.1)
        #expect(e.line(10, 10).isEmpty)
    }

    @Test func aDragOnTheMapStaysOnItsOwnPassOfTheRoad() throws {
        var e = try ends()
        let at = CLLocationCoordinate2D(latitude: 51 + 300 / 111_195, longitude: -1.0001)       // passed at 30 s and at 170 s
        #expect(e.second(for: .start, near: at, reach: 20) == 30)
        #expect(e.second(for: .end, near: at, reach: 20) == 170)
        e.move(.end, to: 40)
        #expect(e.second(for: .end, near: at, reach: 20) == 30)
    }

    @Test func withoutATrackThereIsNoMap() throws {
        let page = try JSONDecoder.headwind.decode(CropPage.self, from: Data(#"""
        {"t": [0, 60, 120], "ll": null, "d": null, "v": null, "hr": [100, null, 120], "first": 0, "last": 120, "start": 0, "end": 120, "min_s": 10, "clock_s": 0}
        """#.utf8))
        let e = CropEnds(page)
        #expect(e.place(0) == nil && e.second(for: .start, near: .init(latitude: 0, longitude: 0), reach: 9) == nil)
        #expect(e.summary { "\($0)" } == "Nothing to cut off yet: 2:00.")
    }

    @Test func theAnalysisButtonNeedsApi25TheCoachAndAProvider() {
        #expect(PingInfo(api: 25, ai: true).canWriteAnalysis)
        #expect(!PingInfo(api: 24, ai: true).canWriteAnalysis && !PingInfo(api: 25, ai: false).canWriteAnalysis)
        #expect(!PingInfo(api: 25, featuresOff: ["coach"], ai: true).canWriteAnalysis)
    }
}
