import Foundation
import HealthKit
import Testing
import UIKit
@testable import Headwind

/// A straight track north at a steady speed, one fix per second (~5 m apart).
private func track(from start: Date = Date(timeIntervalSince1970: 1_760_000_000), seconds: Int) -> [RidePoint] {
    (0..<seconds).map { i in
        RidePoint(time: start.addingTimeInterval(Double(i)), lat: 51.5 + Double(i) * 5 / 111_195.0, lon: -0.1, accuracy: 5, speed: 5)
    }
}

private func tempJournal() -> RideJournal {
    RideJournal(url: FileManager.default.temporaryDirectory.appending(path: "journal-\(UUID().uuidString).jsonl"))
}

private func tempDefaults() -> UserDefaults {
    let name = "headwind-tests-\(UUID().uuidString)"
    let d = UserDefaults(suiteName: name)!
    d.removePersistentDomain(forName: name)
    return d
}

private let start = Date(timeIntervalSince1970: 1_760_000_000)

struct SportTests {
    @Test func gpxTypesAreWhatTheServerParserMaps() {
        // services/parser.py _SPORT_MAP: cycling → Ride, ebike → EBikeRide, running → Run, walking → Walk, hiking → Hike, swimming → Swim
        let gps = Sport.phoneSports.filter(\.usesGPS) + [.openWaterSwim]
        #expect(gps.map(\.gpxType) == ["cycling", "ebike", "running", "walking", "hiking", "swimming"])
        #expect(gps.map(\.serverSport) == ["Ride", "EBikeRide", "Run", "Walk", "Hike", "Swim"])
        // The rest go by the server's own name, which tests/test_watch_sports.py reads back with the server's parser.
        #expect(Sport.kayak.gpxType == "Kayak" && Sport.kayak.serverSport == "Kayak" && Sport.kayak.usesGPS && !Sport.squash.usesGPS)
        #expect(!Sport.phoneSports.contains(.poolSwim) && !Sport.phoneSports.contains(.openWaterSwim))
        let gpx = String(decoding: GPXWriter.gpx(segments: [track(seconds: 2)],
                                                 summary: RideSummary(start: start, distance: 5, movingTime: 1, elapsedTime: 1, elevationGain: 0, sport: .ebike)),
                         as: UTF8.self)
        #expect(gpx.contains("<type>ebike</type>"))
    }

    @Test func namesBySport() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "UTC")!
        let morning = Date(timeIntervalSince1970: Double(1_760_000_000 - 1_760_000_000 % 86_400) + 7 * 3600)
        #expect(GPXWriter.rideName(start: morning, sport: .run, calendar: cal) == "Morning Run")
        #expect(GPXWriter.rideName(start: morning, sport: .ebike, calendar: cal) == "Morning E-bike Ride")
        #expect(GPXWriter.rideName(start: morning, calendar: cal) == "Morning Ride")
    }

    @Test func unknownSportsAreRides() {
        #expect(Sport(stored: nil) == .ride)
        #expect(Sport(stored: "Quidditch") == .ride)
        #expect(Sport(stored: "Kitesurf") == .kitesurf)
        #expect(Sport(stored: "Hike") == .hike)
    }

    @Test func everySportHasASymbol() {
        for sport in Sport.allCases { #expect(UIImage(systemName: sport.systemImage) != nil, "\(sport.rawValue): \(sport.systemImage)") }
    }

    @Test func aPlannedSportGoesOnThePhoneAsTheNearest() {
        #expect(Sport.gravelRide.onPhone == .ride && Sport.eMountainBikeRide.onPhone == .ebike && Sport.trailRun.onPhone == .run)
        #expect(Sport.yoga.onPhone == .yoga && Sport.poolSwim.onPhone == nil && Sport.kayak.onPhone == nil)
        #expect(Sport.phoneSports.count == 10)
    }

    @Test func paceOnFoot() {
        #expect(Units(system: "metric").pace(metresPerSecond: 1000.0 / 332) == "5:32 /km")
        #expect(Units(system: "imperial").pace(metresPerSecond: 1609.344 / 600) == "10:00 /mi")
        #expect(Units(system: "metric").pace(metresPerSecond: 0) == "– /km")      // standing still
        #expect(Units(system: "metric").rate(metresPerSecond: 5, sport: .ride) == "18.0 km/h")
        #expect(Units.rateCaption(.walk, average: true) == "Avg pace")
    }
}

struct SportFamilyTests {
    @Test func thePingsListReachesTheWatchWithWhatItCanRecord() throws {
        let json = #"{"ok":true,"sports":[{"key":"swim","label":"Swims","icon":"🏊","sports":[{"sport":"Swim","label":"Swim"},{"sport":"PoolSwim","label":"Pool swim"}]},"#
            + #"{"key":"new","label":"New","icon":"🏅","sports":[{"sport":"Quidditch","label":"Quidditch"}]}]}"#
        let sent = try #require(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8)).sports)
        let got = try JSONDecoder().decode([SportFamily].self, from: JSONEncoder().encode(sent))
        #expect(got == sent && got.count == 2)
        let shown = SportFamily.recordable(got)
        #expect(shown.map(\.key) == ["swim"] && shown[0].sports.map(\.label) == ["Pool swim"])      // a plain Swim is neither pool nor open water
        #expect(shown[0].sports[0].recordAs == .poolSwim)
        #expect(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(#"{"ok":true}"#.utf8)).sports == nil)   // an older server
    }

    @Test func theBuiltInListIsWhatEveryServerTakes() {
        let sports = SportFamily.builtIn.flatMap(\.sports).compactMap(\.recordAs)
        #expect(Set(sports) == Set(Sport.phoneSports + [.poolSwim, .openWaterSwim]) && sports.count == 12)
    }

    @Test func aSwimGoesUpAsTheServerListsIt() throws {
        var s = RideSummary.session(start: start, elapsed: 1200, sport: .poolSwim, distance: 800)
        #expect(Uploader.sessionBody(summary: s, id: UUID(), name: "Swim").sport == "Swim")            // an older server knows only this
        s.listedSport = "PoolSwim"
        #expect(RideSummary(dictionary: s.dictionary) == s)
        #expect(try JSONDecoder().decode(RideSummary.self, from: JSONEncoder().encode(s)) == s)
        #expect(Uploader.sessionBody(summary: s, id: UUID(), name: "Swim").sport == "PoolSwim")
        #expect(Uploader.destination(summary: s, id: UUID(), name: "Swim").fields["sport"] == "PoolSwim")
    }
}

struct BikeTests {
    let bikes = [Bike(id: 1, name: "Roadie", kind: "road", isDefault: true), Bike(id: 2, name: "Zappy", kind: "ebike", isDefault: false)]

    @Test func picksTheLastChoiceThenTheDefault() {
        #expect(Bike.pick(2, from: bikes, for: .ride) == 2)
        #expect(Bike.pick(9, from: bikes, for: .ride) == 1)       // since deleted or archived on the server
        #expect(Bike.pick(nil, from: bikes, for: .ride) == 1)
        #expect(Bike.pick(nil, from: [Bike(id: 3, name: "Spare")], for: .ride) == nil)   // no default: no bike
    }

    @Test func startsOnTheSportsOwnDefault() {
        let bikes = [Bike(id: 1, name: "Roadie", isDefault: true), Bike(id: 2, name: "Zappy", defaultFor: ["Commute", "EBikeRide"]),
                     Bike(id: 3, name: "Turbo", defaultFor: ["VirtualRide"])]
        #expect(Bike.pick(nil, from: bikes, for: .ebike) == 2)
        #expect(Bike.pick(nil, from: bikes, for: .indoorRide) == 3)
        #expect(Bike.pick(nil, from: bikes, for: .ride) == 1)     // a plain ride: the default bike
        #expect(Bike.pick(1, from: bikes, for: .ebike) == 1)      // what was chosen for the sport comes first
    }

    @Test func decodesPingAndRoundTripsToTheWatch() throws {
        let json = #"{"ok":true,"units":"metric","bikes":[{"id":1,"name":"Roadie","kind":"road","is_default":true}]}"#
        let ping = try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8))
        #expect(ping.bikes == [bikes[0]])
        #expect(Bike(dictionary: bikes[1].dictionary) == bikes[1])
        let zappy = Bike(id: 2, name: "Zappy", kind: "ebike", isDefault: false, defaultFor: ["EBikeRide"])
        #expect(Bike(dictionary: zappy.dictionary) == zappy)
        let withDefaults = #"{"bikes":[{"id":2,"name":"Zappy","is_default":false,"default_for":["EBikeRide"]}]}"#
        #expect(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(withDefaults.utf8)).bikes?.first?.defaultFor == ["EBikeRide"])
        // An older server's ping has no bikes.
        #expect(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(#"{"ok":true}"#.utf8)).bikes == nil)
    }
}

struct KitTests {
    let kit = [Kit(id: 1, name: "Road shoes", kind: "shoes", defaultFor: ["Run", "VirtualRun", "Walk"]),
               Kit(id: 2, name: "Boots", kind: "shoes", defaultFor: ["Commute", "Hike"]), Kit(id: 3, name: "Wetsuit", kind: "wetsuit")]

    @Test func startsOnTheSportsItemThenTheLastChoice() {
        #expect(Kit.pick(nil, from: kit, for: .run) == 1)
        #expect(Kit.pick(nil, from: kit, for: .treadmill) == 1)   // the server worked out the runs' shoes for it
        #expect(Kit.pick(nil, from: kit, for: .hike) == 2)
        #expect(Kit.pick(nil, from: kit, for: .openWaterSwim) == nil)
        #expect(Kit.pick(3, from: kit, for: .openWaterSwim) == 3)
        #expect(Kit.pick(9, from: kit, for: .run) == 1)            // since retired
        let swims = [Kit(id: 5, name: "Goggles", defaultFor: ["Swim", "PoolSwim"]), Kit(id: 6, name: "Wetsuit", defaultFor: ["OpenWaterSwim"])]
        #expect(Kit.pick(nil, from: swims, for: .openWaterSwim) == 6 && Kit.pick(nil, from: swims, for: .poolSwim) == 5)
    }

    @Test func thePickerShowsWhereKitIsWorn() {
        #expect(Kit.picker(for: .run, kit: kit) && Kit.picker(for: .poolSwim, kit: kit))
        #expect(!Kit.picker(for: .ride, kit: kit) && !Kit.picker(for: .indoorRide, kit: kit))   // a ride has a bike
        #expect(!Kit.picker(for: .yoga, kit: kit))                                              // nothing for yoga
        #expect(Kit.picker(for: .yoga, kit: [Kit(id: 4, name: "Mat", defaultFor: ["Yoga"])]))
        #expect(!Kit.picker(for: .run, kit: []))
    }

    @Test func decodesPingAndRoundTripsToTheWatch() throws {
        let json = #"{"ok":true,"kit":[{"id":1,"name":"Road shoes","kind":"shoes","default_for":["Run","VirtualRun","Walk"]}]}"#
        #expect(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8)).kit == [kit[0]])
        #expect(Kit(dictionary: kit[1].dictionary) == kit[1] && Kit(dictionary: kit[2].dictionary) == kit[2])
        #expect(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(#"{"ok":true}"#.utf8)).kit == nil)   // a server before api 8
        #expect(Sport.openWaterSwim.gearKey == "Swim" && Sport.treadmill.gearKey == "VirtualRun")
    }

    @Test func eachSportRemembersItsOwnChoice() {
        let choices = RecordChoices(defaults: tempDefaults())
        choices.setBike(2, for: .ebike)
        choices.setKit(5, for: .run)
        #expect(choices.bike(for: .ebike) == 2 && choices.bike(for: .ride) == nil)
        #expect(choices.kit(for: .run) == 5 && choices.kit(for: .walk) == nil)
        choices.setKit(nil, for: .run)
        #expect(choices.kit(for: .run) == nil)
    }
}

struct SportStorageTests {
    @Test func summaryCarriesSportAndBikeToThePhone() throws {
        let s = RideSummary(start: start, distance: 5_000, movingTime: 1_500, elapsedTime: 1_600, elevationGain: 30, sport: .ebike, bikeId: 2)
        #expect(RideSummary(dictionary: s.dictionary) == s)
        #expect(try JSONDecoder().decode(RideSummary.self, from: JSONEncoder().encode(s)) == s)
        // On foot there's no bike, and a ride no kit.
        #expect(RideSummary(start: start, distance: 1, movingTime: 1, elapsedTime: 1, elevationGain: 0, sport: .walk, bikeId: 2).bikeId == nil)
        #expect(RideSummary(start: start, distance: 1, movingTime: 1, elapsedTime: 1, elevationGain: 0, sport: .ride, kitId: 2).kitId == nil)
    }

    @Test func summaryCarriesKitAndTheWatchsServerToThePhone() throws {
        let s = RideSummary(start: start, distance: 5_000, movingTime: 1_500, elapsedTime: 1_600, elevationGain: 30, sport: .run, kitId: 4,
                            server: URL(string: "https://old.example"))
        #expect(RideSummary(dictionary: s.dictionary) == s)
        #expect(try JSONDecoder().decode(RideSummary.self, from: JSONEncoder().encode(s)) == s)
        #expect(RideSummary(dictionary: ["start": 1.0, "distance": 2.0])?.server == nil)      // an older Watch app's: the phone's own server
    }

    @Test func recordingsSavedBeforeSportsAreRides() throws {
        let old = #"{"start":782000000,"distance":1000,"movingTime":200,"elapsedTime":210,"elevationGain":5}"#
        let s = try JSONDecoder().decode(RideSummary.self, from: Data(old.utf8))
        #expect(s.sport == .ride && s.bikeId == nil && s.distance == 1000)
        #expect(RideSummary(dictionary: ["start": 1.0, "distance": 2.0])?.sport == .ride)   // an older Watch app's metadata
    }

    @Test func journalKeepsTheSportAndBike() throws {
        let journal = tempJournal()
        defer { journal.clear() }
        let points = track(seconds: 3)
        journal.begin(start: points[0].time, sport: .run)
        for p in points { journal.append(p) }
        let r = try #require(journal.load())
        #expect(r.sport == .run && r.bikeId == nil && r.segments.map(\.count) == [3])

        journal.begin(start: points[0].time, sport: .ebike, bikeId: 7)
        for p in points { journal.append(p) }
        #expect(journal.load()?.bikeId == 7)

        journal.begin(start: points[0].time, sport: .run, kitId: 3)
        for p in points { journal.append(p) }
        let run = try #require(journal.load())
        #expect(run.kitId == 3 && RideJournal.summary(of: run).kitId == 3)
    }

    @Test func aJournalFromBeforeSportsIsARide() throws {
        let journal = tempJournal()
        defer { journal.clear() }
        let points = track(seconds: 2)
        let enc = JSONEncoder()
        enc.dateEncodingStrategy = .millisecondsSince1970
        var lines = [#"{"start":1760000000000}"#]
        for p in points { lines.append(#"{"p":"# + String(decoding: try enc.encode(p), as: UTF8.self) + "}") }
        try Data((lines.joined(separator: "\n") + "\n").utf8).write(to: journal.url)
        #expect(journal.load()?.sport == .ride)
    }

    @Test func onePointIsNothingToRecover() {
        let journal = tempJournal()
        defer { journal.clear() }
        journal.begin(start: start, sport: .walk)
        journal.append(track(seconds: 1)[0])
        #expect(journal.load() == nil)   // the server would refuse it (422) on every retry
    }

    @MainActor
    @Test func recoveredRideKeepsItsSport() throws {
        let journal = tempJournal()
        defer { journal.clear() }
        let points = track(seconds: 10)
        journal.begin(start: points[0].time, sport: .hike)
        for p in points { journal.append(p) }
        let recorder = PhoneRideRecorder(journal: journal, choices: RecordChoices(defaults: tempDefaults()))
        let (file, summary) = try recorder.saveRecovered { (gpx: Data?, s: RideSummary, _: UUID) throws(AppError) -> (Data?, RideSummary) in (gpx, s) }
        let gpx = try #require(file)
        #expect(summary.sport == .hike)
        #expect(String(decoding: gpx, as: UTF8.self).contains("<type>hiking</type>"))
        #expect(String(decoding: gpx, as: UTF8.self).contains("Hike</name>"))
    }

    @MainActor
    @Test func theSportChoiceIsRemembered() {
        let defaults = tempDefaults()
        let recorder = PhoneRideRecorder(journal: tempJournal(), choices: RecordChoices(defaults: defaults))
        #expect(recorder.sport == .ride)
        recorder.choose(sport: .ebike)
        recorder.choose(bike: 4)
        recorder.choose(sport: .walk)
        recorder.choose(kit: 6)
        #expect(recorder.chosenBike == nil && recorder.chosenKit == 6)
        let next = PhoneRideRecorder(journal: tempJournal(), choices: RecordChoices(defaults: defaults))
        #expect(next.sport == .walk && next.chosenKit == 6)
        next.choose(sport: .ebike)
        #expect(next.chosenBike == 4 && next.chosenKit == nil)
    }
}

struct UploadRoutingTests {
    private func saved(_ sport: Sport, bike: Int? = nil, kit: Int? = nil) -> SavedRide {
        SavedRide(id: UUID(), summary: RideSummary(start: start, distance: 1, movingTime: 1, elapsedTime: 1, elevationGain: 0,
                                                   sport: sport, bikeId: bike, kitId: kit),
                  source: .phone, status: .pending)
    }

    @Test func everythingWithATrackGoesToActivities() {
        let ride = saved(.ebike, bike: 2)
        let r = RideStore.destination(ride)
        #expect(r.path == "activities" && r.fields["sport"] == "EBikeRide" && r.fields["bike_id"] == "2")
        #expect(r.fields["client_id"] == ride.id.uuidString && r.fields["source"] == "ios")          // a ride is found again by it too
        #expect(RideStore.destination(saved(.ride)).fields["bike_id"] == nil)                          // the server gives it the default bike
        let walk = saved(.walk, bike: 2)
        let w = RideStore.destination(walk)
        #expect(w.path == "activities" && w.fields["sport"] == "Walk" && w.fields["bike_id"] == nil)   // a walk has no bike
        #expect(w.fields["client_id"] == walk.id.uuidString)                                           // a retry finds the first upload
        #expect(w.fields["name"]?.hasSuffix("Walk") == true)
        #expect(RideStore.destination(saved(.run, kit: 3)).fields["kit_id"] == "3")
        #expect(RideStore.destination(saved(.ride, kit: 3)).fields["kit_id"] == nil)                  // a ride's kit is its bike
        #expect(Uploader.sessionBody(summary: saved(.treadmill, kit: 3).summary, id: UUID(), name: "T").kit_id == 3)
    }

    @Test func refusedRecordingsAreNotRetried() {
        #expect(AppError.serverError(status: 422, message: "could not parse").isRejection)
        #expect(AppError.serverError(status: 413, message: nil).isRejection)
        #expect(!AppError.serverError(status: 500, message: nil).isRejection)
        #expect(!AppError.serverError(status: 409, message: "no rider").isRejection)
    }
}

struct TodayTitleTests {
    @Test func theServersDateIsALocalDay() {
        var newYork = Calendar(identifier: .gregorian)
        newYork.timeZone = TimeZone(identifier: "America/New_York")!
        // 20:00 on 17 October in New York is already the 18th in UTC.
        let evening = newYork.date(from: DateComponents(year: 2026, month: 10, day: 17, hour: 20))!
        #expect(TodayView.title(for: "2026-10-17", now: evening, calendar: newYork) == "Today")
        #expect(TodayView.title(for: "2026-10-16", now: evening, calendar: newYork).contains("16"))
        var tokyo = Calendar(identifier: .gregorian)
        tokyo.timeZone = TimeZone(identifier: "Asia/Tokyo")!
        let early = tokyo.date(from: DateComponents(year: 2026, month: 10, day: 18, hour: 1))!
        #expect(TodayView.title(for: "2026-10-18", now: early, calendar: tokyo) == "Today")
        #expect(TodayView.title(for: "nonsense", now: early, calendar: tokyo) == "Today")
    }
}

@MainActor
struct SwitchServerTests {
    @Test func aLinkThatFailsKeepsTheWorkingPairing() async {
        let current = Pairing(server: URL(string: "https://bike.example.com")!, token: "hw_TestOnlyNotARealToken0123456789abcdefghij")
        let store = MemoryPairingStore(current)
        let session = Session(store: store, defaults: tempDefaults())
        // Nothing listens on port 1, so the check fails and nothing is replaced.
        await #expect(throws: AppError.self) {
            try await session.pair(link: "headwind://pair?u=https%3A%2F%2F127.0.0.1%3A1&t=hw_AnotherTestToken0123456789abcdefghij")
        }
        #expect(session.pairing == current)
        #expect(store.pairing == current)
    }
}

struct TimedSessionTests {
    @MainActor
    @Test func aStrengthSessionIsATimerThatNeedsAMinute() throws {
        let recorder = PhoneRideRecorder(journal: tempJournal(), choices: RecordChoices(defaults: tempDefaults()))
        recorder.choose(sport: .strength)
        recorder.start()
        #expect(recorder.isRecording)
        #expect(throws: AppError.self) {
            try recorder.finish { (_: Data?, _: RideSummary, _: UUID) throws(AppError) -> Void in }
        }
        #expect(recorder.isRecording)     // too short: still going, nothing lost
        recorder.discard()
    }

    @Test func aSessionsJournalKeepsItsProgress() throws {
        let journal = tempJournal()
        defer { journal.clear() }
        journal.begin(start: start, sport: .poolSwim)
        journal.note(.init(at: start.addingTimeInterval(1800), active: 1750, distance: 1200, calories: 300, heartRate: 128))
        let r = try #require(journal.load())
        let s = RideJournal.summary(of: r)
        #expect(s.sport == .poolSwim && s.movingTime == 1750 && s.distance == 1200 && s.calories == 300 && s.averageHeartRate == 128)
    }

    @Test func aSessionGoesToActivitiesWithItsOffset() {
        let body = Uploader.sessionBody(summary: .session(start: start, elapsed: 3600, sport: .yoga, calories: 150), id: UUID(), name: "Yoga")
        #expect(body.sport == "Yoga" && body.duration_s == 3600 && body.distance_m == nil && body.calories == 150)
        #expect(ISO8601DateFormatter().date(from: body.start) == start)
    }

    /// The Watch hands this request to a background session and reads the reply with APIClient.reply, so it must be what upload sends.
    @Test func theWatchsBackgroundUploadIsTheSameRequest() throws {
        let client = APIClient(pairing: Pairing(server: URL(string: "https://bike.example.com")!, token: "abc"))
        let id = UUID()
        let ride = RideSummary.session(start: start, elapsed: 3600, sport: .ride, bikeId: 3)
        let gpx = try Uploader.request(summary: ride, id: id, name: "Ride", gpx: Data("<gpx/>".utf8), with: client)
        #expect(gpx.url?.absoluteString == "https://bike.example.com/api/v1/activities" && gpx.httpMethod == "POST")
        #expect(gpx.value(forHTTPHeaderField: "Authorization") == "Bearer abc")
        let body = String(decoding: try #require(gpx.httpBody), as: UTF8.self)
        #expect(body.contains("name=\"bike_id\"\r\n\r\n3\r\n") && body.contains("filename=\"Ride.gpx\"") && body.contains("<gpx/>"))

        let yoga = try Uploader.request(summary: .session(start: start, elapsed: 3600, sport: .yoga), id: id, name: "Yoga", gpx: nil, with: client)
        #expect(yoga.url?.lastPathComponent == "activities" && yoga.value(forHTTPHeaderField: "Content-Type") == "application/json")
        #expect(throws: (any Error).self) {
            try Uploader.request(summary: .session(start: start, elapsed: 10, sport: .yoga), id: id, name: "Yoga", gpx: nil, with: client)
        }
    }

    @Test func aBackgroundReplyReadsAsAForegroundOne() throws {
        let reply: UploadReply = try APIClient.reply(Data(#"{"status":"created","created":true,"id":"imp_7","duplicate":null}"#.utf8), status: 201)
        #expect(reply.isNew && reply.serverId == "imp_7")
        let again: UploadReply = try APIClient.reply(Data(#"{"status":"exists","created":false,"id":7,"duplicate":null}"#.utf8), status: 200)
        #expect(!again.isNew && again.serverId == "7")                    // a number id reads as text
        func failure(_ status: Int) -> AppError? {
            do throws(AppError) { _ = try APIClient.reply(Data(#"{"error":"bad"}"#.utf8), status: status, as: UploadReply.self) } catch { return error }
            return nil
        }
        if case .unauthorised? = failure(401) {} else { Issue.record("401 is unauthorised") }
        #expect(failure(422)?.isRejection == true && failure(503)?.isRejection == false)
    }

    @Test func powerAndCadenceGoInTheGPX() {
        let points = track(seconds: 3).map { var p = $0; p.power = 210; p.cadence = 88; p.hr = 140; return p }
        let gpx = String(decoding: GPXWriter.gpx(segments: [points], name: "x"), as: UTF8.self)
        #expect(gpx.contains("<power>210</power>") && gpx.contains("<gpxtpx:cad>88</gpxtpx:cad>") && gpx.contains("<gpxtpx:hr>140</gpxtpx:hr>"))
        var t = RideTracker()
        for p in points { t.add(p) }
        #expect(t.averagePower == 210 && t.averageCadence == 88)
    }

    @Test func swimsReadPer100Metres() {
        #expect(Units(system: "metric").swimPace(metresPerSecond: 100.0 / 112) == "1:52 /100m")
        #expect(Units(system: "metric").rate(metresPerSecond: 1, sport: .poolSwim).hasSuffix("/100m"))
        #expect(Units.rateCaption(.openWaterSwim) == "Pace")
    }
}

@MainActor
struct WatchRecordingTests {
    @Test func aWatchRideKeepsItsIdSoItsUploadedOnce() throws {
        let dir = FileManager.default.temporaryDirectory.appending(path: "store-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let store = RideStore(directory: dir)
        let id = UUID()
        let summary = RideSummary.session(start: start, elapsed: 1200, sport: .poolSwim, distance: 800)
        let first = try store.addSession(summary: summary, source: .watch, id: id)
        let again = try store.addSession(summary: summary, source: .watch, id: id)   // the Watch sent it twice
        #expect(first.id == id && again.id == id && store.rides.count == 1)
        #expect(store.gpxURL(for: first) == nil && !first.hasTrack)
        #expect(RideStore.destination(first).fields["client_id"] == id.uuidString)
    }

    @Test func waitingPhotosCanBeRemovedAndReorderedAndKeepThatOrder() async throws {
        let dir = FileManager.default.temporaryDirectory.appending(path: "store-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let store = RideStore(directory: dir)
        let session = Session(store: MemoryPairingStore(), defaults: tempDefaults())
        let ride = try store.addSession(summary: .session(start: start, elapsed: 1200, sport: .strength), source: .phone)
        for byte in [UInt8(1), 2, 3] { try await store.addPhoto(Data([byte]), to: ride, using: session) }   // not uploaded: they wait
        let names = try #require(store.rides.first?.pendingPhotos)
        #expect(names.count == 3)

        store.movePendingPhotos(of: ride, from: IndexSet(integer: 2), to: 0)
        #expect(store.rides.first?.pendingPhotos == [names[2], names[0], names[1]])
        store.removePendingPhoto(names[0], from: ride)
        #expect(store.rides.first?.pendingPhotos == [names[2], names[1]])
        #expect(!FileManager.default.fileExists(atPath: store.pendingPhotoURL(names[0], of: ride).path))
        #expect(try Data(contentsOf: store.pendingPhotoURL(names[2], of: ride)) == Data([3]))
        #expect(RideStore(directory: dir).rides.first?.pendingPhotos == [names[2], names[1]])      // and after a relaunch
    }
}

/// The user pairs the phone with a different server while a photo goes up: an activity with the same id there is another one.
@MainActor
@Suite(.serialized)
struct NewPairingTests {
    private let token = "hw_TestOnlyNotARealToken0123456789abcdefghij"
    private let home = URL(string: "https://home.photos.test")!
    private let next = URL(string: "https://next.photos.test")!

    init() {
        _ = URLProtocol.registerClass(SlowPhotoServer.self)
        SlowPhotoServer.reset()
    }

    private func until(_ done: () -> Bool) async throws {
        for _ in 0..<1000 where !done() { try await Task.sleep(for: .milliseconds(10)) }
        try #require(done())
    }

    @Test func theOtherPhotosWaitForTheirServer() async throws {
        let dir = FileManager.default.temporaryDirectory.appending(path: "store-\(UUID().uuidString)")
        defer { try? FileManager.default.removeItem(at: dir) }
        let store = RideStore(directory: dir), unpaired = Session(store: MemoryPairingStore(), defaults: tempDefaults())
        let session = Session(store: MemoryPairingStore(Pairing(server: home, token: token)), defaults: tempDefaults())
        store.serverForNewRides = { [home] in home }
        let ride = try store.addSession(summary: .session(start: start, elapsed: 1200, sport: .strength), source: .phone)
        for byte in [UInt8(1), 2] { try await store.addPhoto(Data([byte]), to: ride, using: unpaired) }
        let names = try #require(store.rides.first?.pendingPhotos)

        let upload = Task { await store.uploadPending(using: session) }
        try await until { SlowPhotoServer.asked.contains { $0.hasSuffix("/photos") } }
        try await session.pair(with: Pairing(server: next, token: token))
        SlowPhotoServer.release()
        await upload.value
        #expect(SlowPhotoServer.asked.filter { $0.hasSuffix("/photos") } == ["home.photos.test/api/v1/activities/7/photos"])
        #expect(store.rides.first?.pendingPhotos == [names[1]])
        #expect(FileManager.default.fileExists(atPath: store.pendingPhotoURL(names[1], of: ride).path(percentEncoded: false)))

        try await session.pair(with: Pairing(server: home, token: token))              // and back again
        await store.uploadPending(using: session)
        #expect(store.rides.first?.pendingPhotos?.isEmpty == true)
        #expect(!SlowPhotoServer.asked.contains { $0.hasPrefix("next.") && !$0.hasSuffix("/ping") })
    }

    @Test func whatIsForOneServerGoesToNoOther() async throws {
        let session = Session(store: MemoryPairingStore(Pairing(server: home, token: token)), defaults: tempDefaults())
        await #expect(throws: AppError.self) {
            try await session.call(on: next) { client async throws(AppError) in try await client.get("ping", as: PingInfo.self) }
        }
        #expect(SlowPhotoServer.asked.isEmpty)
    }

    @Test func aLateRefusalFromTheServerBeforeKeepsTheNewPairing() async throws {
        let session = Session(store: MemoryPairingStore(Pairing(server: home, token: token)), defaults: tempDefaults())
        let new = Pairing(server: next, token: token)
        await #expect(throws: AppError.self) {
            try await session.call { _ async throws(AppError) -> Bool in
                try await session.pair(with: new)
                throw AppError.unauthorised
            }
        }
        #expect(session.pairing == new && !session.wasRevoked)
    }
}

/// Answers for the made-up hosts only. A photo's reply waits for `release`.
private final class SlowPhotoServer: URLProtocol, @unchecked Sendable {
    nonisolated(unsafe) private static var requests: [String] = []
    nonisolated(unsafe) private static var released = false
    private static let lock = NSLock()

    static func reset() { lock.withLock { (requests, released) = ([], false) } }
    static func release() { lock.withLock { released = true } }
    static var asked: [String] { lock.withLock { requests } }

    override class func canInit(with request: URLRequest) -> Bool { request.url?.host()?.hasSuffix(".photos.test") == true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func stopLoading() {}

    override func startLoading() {
        let url = request.url!, path = url.path()
        Self.lock.withLock { Self.requests.append((url.host() ?? "") + path) }
        guard path.hasSuffix("/photos") else {
            return reply(path.hasSuffix("/ping") ? #"{"ok": true, "api": \#(APIClient.minimumAPI)}"# : #"{"status": "created", "id": 7}"#)
        }
        DispatchQueue.global().async {
            for _ in 0..<1000 where !Self.lock.withLock({ Self.released }) { usleep(10_000) }
            self.reply(#"{"ok": true}"#)
        }
    }

    private func reply(_ body: String) {
        let head = HTTPURLResponse(url: request.url!, statusCode: 200, httpVersion: nil, headerFields: ["Content-Type": "application/json"])!
        client?.urlProtocol(self, didReceive: head, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: Data(body.utf8))
        client?.urlProtocolDidFinishLoading(self)
    }
}

@MainActor
struct RideServerTests {
    let home = URL(string: "https://bike.example.com")!
    /// Nothing listens on port 1, so an upload there fails at once.
    let other = URL(string: "https://127.0.0.1:1")!
    let token = "hw_TestOnlyNotARealToken0123456789abcdefghij"

    private func store() -> (RideStore, URL) {
        let dir = FileManager.default.temporaryDirectory.appending(path: "store-\(UUID().uuidString)")
        return (RideStore(directory: dir), dir)
    }

    @Test func aRecordingBelongsToTheServerItWasMadeUnder() throws {
        let (store, dir) = store()
        defer { try? FileManager.default.removeItem(at: dir) }
        store.serverForNewRides = { [home] in home }
        let ride = try store.addSession(summary: .session(start: start, elapsed: 1200, sport: .strength), source: .phone)
        #expect(ride.server == home)
        #expect(ride.belongs(to: URL(string: "https://Bike.Example.com")!))
        #expect(!ride.belongs(to: other) && !ride.belongs(to: nil))
        #expect(store.waitingCount(for: home) == 1 && store.waitingCount(for: other) == 0)
        #expect(RideStore(directory: dir).rides.first?.server == home)     // and after a relaunch

        let older = SavedRide(id: UUID(), summary: ride.summary, source: .phone, status: .pending)   // from before rides kept their server
        #expect(older.belongs(to: other) && !older.belongs(to: nil))
    }

    @Test func aWatchRecordingKeepsTheServerItWasMadeFor() throws {
        let (store, dir) = store()
        defer { try? FileManager.default.removeItem(at: dir) }
        store.serverForNewRides = { [other] in other }              // the phone has moved since the Watch saved it
        var summary = RideSummary.session(start: start, elapsed: 1200, sport: .strength)
        summary.server = home
        let ride = try store.addSession(summary: summary, source: .watch)
        #expect(ride.server == home && store.waitingCount(for: other) == 0)
        let unstamped = try store.addSession(summary: .session(start: start, elapsed: 900, sport: .yoga), source: .watch)
        #expect(unstamped.server == other)                         // from an older Watch app: the phone's server now
    }

    @Test func pairingWithAnotherServerDoesntSendItsRidesThere() async throws {
        let (store, dir) = store()
        defer { try? FileManager.default.removeItem(at: dir) }
        store.serverForNewRides = { [home] in home }
        let ride = try store.addSession(summary: .session(start: start, elapsed: 1200, sport: .strength), source: .phone)
        let session = Session(store: MemoryPairingStore(Pairing(server: other, token: token)), defaults: tempDefaults())

        await store.uploadPending(using: session)
        #expect(store.rides.first?.status == .pending && store.rides.first?.server == home)    // not tried: it's waiting for home

        await store.send(ride, toCurrentServerUsing: session)       // the user says it can go to this one
        #expect(store.rides.first?.server == other)
        #expect(store.rides.first?.status == .failed)               // tried there (and nothing listens)
    }

    @Test func theLastServerOutlivesAnUnpair() {
        let defaults = tempDefaults()
        let session = Session(store: MemoryPairingStore(Pairing(server: home, token: token)), defaults: defaults)
        session.unpair()
        #expect(session.pairing == nil && session.lastServer == home)
        #expect(Session(store: MemoryPairingStore(), defaults: defaults).lastServer == home)   // and after a relaunch
    }

    @Test func aPairingLinkWaitsToBeConfirmed() {
        let session = Session(store: MemoryPairingStore(), defaults: tempDefaults())
        session.handle(url: URL(string: "headwind://pair?u=https%3A%2F%2Fbike.example.com&t=\(token)")!)
        #expect(session.pairing == nil && session.pendingLink != nil)
    }
}

struct HealthSleepTests {
    @Test func overlappingSleepIsCountedOnceAndDatedToTheMorning() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "Europe/London")!
        let d = { (day: Int, h: Int, m: Int) in cal.date(from: DateComponents(year: 2026, month: 10, day: day, hour: h, minute: m))! }
        // The Watch and a sleep app both recorded the same night, overlapping; then a nap the next afternoon.
        let nights = HealthSync.nights([(d(19, 23, 0), d(20, 3, 0)), (d(20, 2, 0), d(20, 6, 30)), (d(20, 14, 0), d(20, 14, 30))], calendar: cal)
        #expect(nights == [HealthDay(date: "2026-10-20", metric: "sleep_hours", value: 8.0)])
        #expect(HealthSync.clientID(UUID(uuidString: "E621E1F8-C36C-495A-93FC-0C247A3E6E5F")!) == "ah_e621e1f8-c36c-495a-93fc-0c247a3e6e5f")
    }

    @Test func stagesComeFromOneSourceTheWatchFirst() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "Europe/London")!
        let d = { (day: Int, h: Int, m: Int) in cal.date(from: DateComponents(year: 2026, month: 10, day: day, hour: h, minute: m))! }
        let inBed = HKCategoryValueSleepAnalysis.inBed.rawValue, asleep = HKCategoryValueSleepAnalysis.asleepUnspecified.rawValue,
            awake = HKCategoryValueSleepAnalysis.awake.rawValue, core = HKCategoryValueSleepAnalysis.asleepCore.rawValue,
            deep = HKCategoryValueSleepAnalysis.asleepDeep.rawValue, rem = HKCategoryValueSleepAnalysis.asleepREM.rawValue
        let watch = { (s: Date, e: Date, v: Int) in SleepSample(start: s, end: e, value: v, source: "watch", watch: true) }
        let other = { (source: String, s: Date, e: Date, v: Int) in SleepSample(start: s, end: e, value: v, source: source, watch: false) }
        let samples = [
            // 20th: the Watch's stages win over a sleep app's, though the app has more; the iPhone's bedtime isn't the Watch's time in bed.
            watch(d(19, 23, 0), d(20, 1, 0), core), watch(d(20, 1, 0), d(20, 2, 0), deep), watch(d(20, 2, 0), d(20, 2, 15), awake),
            watch(d(20, 2, 15), d(20, 3, 15), rem), watch(d(20, 3, 15), d(20, 6, 30), core),
            other("app", d(19, 23, 0), d(20, 7, 0), deep), other("iphone", d(19, 22, 0), d(20, 7, 30), inBed),
            // 21st: only "asleep" from the iPhone, so no stages.
            other("iphone", d(20, 23, 0), d(21, 7, 0), asleep),
            // 22nd: no Watch, so the source with more staged sleep.
            other("a", d(21, 23, 0), d(22, 3, 0), core), other("b", d(21, 23, 0), d(22, 1, 0), deep), other("b", d(22, 1, 0), d(22, 5, 0), core),
        ]
        let days = HealthSync.stages(samples, calendar: cal)
        let night = { (date: String) in Dictionary(uniqueKeysWithValues: days.filter { $0.date == date }.map { ($0.metric, $0.value) }) }
        #expect(night("2026-10-20") == ["sleep_deep": 1, "sleep_rem": 1, "sleep_core": 5.25, "sleep_awake": 0.25, "sleep_in_bed": 7.5])
        #expect(night("2026-10-21").isEmpty)
        #expect(night("2026-10-22") == ["sleep_deep": 2, "sleep_rem": 0, "sleep_core": 4, "sleep_awake": 0, "sleep_in_bed": 6])
    }
}

/// The figures of the night (HealthMetric.vitals, and the HRV of the night).
struct HealthNightTests {
    private let cal: Calendar = {
        var c = Calendar(identifier: .gregorian)
        c.timeZone = TimeZone(identifier: "Europe/London")!
        return c
    }()

    private func d(_ day: Int, _ h: Int, _ m: Int = 0) -> Date {
        cal.date(from: DateComponents(year: 2026, month: 10, day: day, hour: h, minute: m))!
    }

    @Test func aStageThatEndsBeforeMidnightCountsForTheMorning() {
        // As the Watch writes it: a sample for each stage. Two nights, both from 22:00 to 06:00, and a nap.
        let night = { (day: Int) in [(self.d(day - 1, 22), self.d(day - 1, 23, 30)), (self.d(day - 1, 23, 30), self.d(day, 2)), (self.d(day, 2, 20), self.d(day, 6))] }
        let days = HealthSync.nights(night(20) + night(21) + [(d(20, 14), d(20, 14, 30))], calendar: cal)
        #expect(days == [HealthDay(date: "2026-10-20", metric: "sleep_hours", value: 8.17), HealthDay(date: "2026-10-21", metric: "sleep_hours", value: 7.67)])

        let core = HKCategoryValueSleepAnalysis.asleepCore.rawValue, deep = HKCategoryValueSleepAnalysis.asleepDeep.rawValue
        let stages = HealthSync.stages([SleepSample(start: d(19, 22), end: d(19, 23), value: deep, source: "watch", watch: true),
                                        SleepSample(start: d(19, 23), end: d(20, 6), value: core, source: "watch", watch: true)], calendar: cal)
        #expect(Set(stages.map(\.date)) == ["2026-10-20"])
        #expect(stages.first { $0.metric == "sleep_deep" }?.value == 1 && stages.first { $0.metric == "sleep_in_bed" }?.value == 8)
    }

    @Test func theNightIsTheLongestBlockAndNoNap() {
        let windows = HealthSync.nightWindows([(d(19, 22, 30), d(20, 1)), (d(20, 1, 30), d(20, 6)), (d(20, 13), d(20, 14)), (d(21, 13), d(21, 14))], calendar: cal)
        #expect(windows == ["2026-10-20": DateInterval(start: d(19, 22, 30), end: d(20, 6))])
    }

    @Test func onlyReadingsInTheNightCount() {
        let nights = ["2026-10-20": DateInterval(start: d(19, 23), end: d(20, 6)), "2026-10-21": DateInterval(start: d(20, 23), end: d(21, 6)),
                      "2026-10-22": DateInterval(start: d(21, 23), end: d(22, 6))]
        let readings = [(d(20, 3), 60.0), (d(19, 23, 30), 41.0), (d(20, 12), 20.0), (d(21, 1), 50.0), (d(21, 9), 10.0)]
        #expect(HealthSync.averages(readings, in: nights, metric: "hrv_sdnn_night")
            == [HealthDay(date: "2026-10-20", metric: "hrv_sdnn_night", value: 50.5), HealthDay(date: "2026-10-21", metric: "hrv_sdnn_night", value: 50)])
    }

    @Test func theWristTemperatureIsTheChangeFromTheUsual() {
        var nights = ["2026-09-01": 30.0]                                   // more than 30 days before: not in the usual
        for (i, t) in [34.0, 34.2, 34.1, 34.3, 34.2].enumerated() { nights["2026-10-1\(i)"] = t }
        nights["2026-10-15"] = 34.7
        #expect(HealthSync.wristChanges(nights, calendar: cal) == [HealthDay(date: "2026-10-15", metric: "wrist_temp_delta", value: 0.5)])
    }

    @Test func eachFigureAsksForWhatItReads() {
        #expect(HealthMetric.hrv.objectTypes.contains(HKCategoryType(.sleepAnalysis)))
        for type in HealthMetric.vitals.observedTypes { #expect(HealthMetric.vitals.objectTypes.contains(type)) }
        #expect(HealthMetric.vitals.features == [.recovery])
    }

    @MainActor @Test func anUpdateSendsTheHistoryAgainOneTime() {
        let defaults = tempDefaults()
        defaults.set(Date(), forKey: "health-synced-through")
        _ = HealthSync(defaults: defaults)
        #expect(defaults.object(forKey: "health-synced-through") == nil)
        defaults.set(Date(), forKey: "health-synced-through")
        _ = HealthSync(defaults: defaults)
        #expect(defaults.object(forKey: "health-synced-through") != nil)
    }
}

struct RecoveryTests {
    private func recovery(_ json: String) throws -> Overview.Recovery {
        try JSONDecoder.headwind.decode(Overview.Recovery.self, from: Data(json.utf8))
    }

    @Test func readinessShowsWithoutABodyBattery() throws {
        let r = try recovery(#"{"date": "2026-12-22", "readiness": 63, "readiness_word": "Usual", "readiness_reasons": ["You slept 5 h 32, and your usual is 6 h 48"], "body_battery": null, "vitals": [{"key": "respiration", "label": "Breathing rate", "unit": "breaths/min", "value": 17.1, "text": "17.1 breaths/min", "low": 12.1, "high": 16.2, "unusual": "high"}]}"#)
        #expect(r.shownReadiness == 63 && r.readinessWord == "Usual" && r.readinessReasons?.count == 1)
        #expect(r.vitals?.first?.text == "17.1 breaths/min" && r.vitals?.first?.unusual == "high")
        #expect(try recovery(#"{"readiness": 63, "bodyBattery": 80}"#).shownReadiness == nil)
        #expect(try recovery(#"{"restingHR": 50}"#).shownReadiness == nil)              // an older server
    }

    @Test func theVerdictOnAWeighIn() throws {
        let page = #"{"raw": [], "trend": [], "verdict": {"date": "2026-12-22", "headline": "Down 0.6 kg: a normal swing, and not a trend yet.", "reasons": [], "trend": null}}"#
        let h = try JSONDecoder.headwind.decode(WeightHistory.self, from: Data(page.utf8))
        #expect(h.verdict?.headline.hasPrefix("Down 0.6 kg") == true && h.verdict?.reasons == [])
        #expect(try JSONDecoder.headwind.decode(WeightHistory.self, from: Data(#"{"raw": [], "trend": [], "verdict": null}"#.utf8)).verdict == nil)
    }
}

struct HealthRouteTests {
    @Test func aRouteThatGoesSomewhereIsSent() {
        #expect(HealthSync.isRoute(track(seconds: 120)))
    }

    @Test func oneStaleLocationRepeatedIsNoRoute() {
        // Some apps save the last known location with a workout, several times over at one instant: the server would make an empty activity of it.
        let spot = RidePoint(time: start, lat: 51.5, lon: -0.1)
        #expect(!HealthSync.isRoute([spot, spot, spot]))
        #expect(!HealthSync.isRoute([]))
    }

    @Test func tooShortOrStandingStillIsNoRoute() {
        #expect(!HealthSync.isRoute(track(seconds: 30)))
        let still = (0..<600).map { RidePoint(time: start.addingTimeInterval(Double($0)), lat: 51.5, lon: -0.1) }
        #expect(!HealthSync.isRoute(still))
    }
}

struct LateRouteTests {
    private let now = Date(timeIntervalSince1970: 1_790_000_000)

    private func workout(_ id: String = "ah_a", source: String = "com.apple.health.workout", sport: Sport? = .ride, daysAgo: Double = 1,
                         duration: TimeInterval = 3600) -> WorkoutFacts {
        WorkoutFacts(id: id, source: source, sport: sport, end: now.addingTimeInterval(-daysAgo * 86_400), duration: duration)
    }

    private func worth(_ w: WorkoutFacts, settled: Set<String> = []) -> Bool { HealthSync.worthARouteCheck(w, settled: settled, now: now) }

    @Test func aRecentOutdoorWorkoutOfAnySportIsLookedAtAgain() {
        for sport in [Sport.ride, .run, .walk, .hike, .openWaterSwim] { #expect(worth(workout(sport: sport))) }
        #expect(worth(workout(daysAgo: 0)) && worth(workout(daysAgo: 29.9)))
    }

    @Test func oneThatNeverGetsARouteIsLeftAloneInTheEnd() {
        #expect(!worth(workout(daysAgo: 30.1)))
        #expect(!worth(workout(daysAgo: 400)))
    }

    @Test func indoorAndUnsupportedWorkoutsNeverAre() {
        for sport in [Sport.indoorRide, .treadmill, .poolSwim, .strength, .hiit, .yoga] { #expect(!worth(workout(sport: sport))) }
        #expect(!worth(workout(sport: nil)))
    }

    @Test func norAreHeadwindsOwnTooShortOnesOrThoseSettled() {
        #expect(!worth(workout(source: HealthSync.ownBundlePrefix + ".watchkitapp")))
        #expect(!worth(workout(duration: 30)))
        #expect(!worth(workout("ah_a"), settled: ["ah_a"]) && worth(workout("ah_b"), settled: ["ah_a"]))
    }

    @Test func theServersAnswerSettlesThoseItHasATrackForOrDeleted() throws {
        let had = try JSONDecoder.headwind.decode(SentWorkouts.self, from: Data(#"{"known": ["ah_track", "ah_none"], "no_track": ["ah_none"]}"#.utf8))
        #expect(had.trackless == ["ah_none"])
        #expect(HealthSync.settledRoutes(had) == ["ah_track"])      // and one it wasn't sent yet is neither
    }

    @Test func anOlderServerSettlesNothing() throws {
        let had = try JSONDecoder.headwind.decode(SentWorkouts.self, from: Data(#"{"known": ["ah_a"]}"#.utf8))
        #expect(had.known == ["ah_a"] && had.trackless == nil && HealthSync.settledRoutes(had).isEmpty)
    }

    @Test func routesAreObservedWithWorkoutsAndNothingElse() {
        #expect(HealthMetric.workouts.observedTypes == [HKObjectType.workoutType(), HKSeriesType.workoutRoute()])
        #expect(HealthMetric.steps.observedTypes == [HKQuantityType(.stepCount)])
        for type in HealthMetric.workouts.observedTypes { #expect(HealthMetric.workouts.objectTypes.contains(type)) }     // asked for already
    }

    @Test func theLastLookSaysHowManyGotTheirRoute() {
        #expect(WorkoutCheck(sources: ["Strava": 3], sent: 1, already: 1, routes: 1).summary
                == "Strava 3: 1 sent, 1 got a route that came later, 1 already on the server")
    }
}

struct WorkoutCheckTests {
    @Test func saysWhatCameFromWhere() {
        let check = WorkoutCheck(full: false, own: 4, sources: ["Strava": 3, "Peloton": 1], sent: 2, unsupported: 1, tooShort: 1)
        #expect(check.summary == "Strava 3, Peloton 1: 2 sent, 1 of a sport that Headwind does not have, 1 shorter than one minute")
        #expect(check.warning(backfillDays: 90) == nil)
    }

    @Test func aFullLookWithNothingFromOtherAppsWarns() {
        let check = WorkoutCheck(full: true, own: 12)
        #expect(check.summary == "None from other apps (12 of Headwind's own)")
        #expect(check.warning(backfillDays: 1095)?.hasPrefix("Apple Health gave Headwind no workouts from other apps in the last 3 years.") == true)
        #expect(WorkoutCheck(full: false).warning(backfillDays: 90) == nil)
    }

    @Test func saysHowManyTheServerHadAlready() {
        let check = WorkoutCheck(sources: ["Strava": 5], sent: 1, already: 4)
        #expect(check.summary == "Strava 5: 1 sent, 4 already on the server")
    }

    @Test func aRefusalWarns() {
        let check = WorkoutCheck(sources: ["Strava": 1], refused: 1, refusal: "Unreadable GPX")
        #expect(check.summary == "Strava 1: 1 not accepted by the server")
        #expect(check.warning(backfillDays: 90) == "Your server did not accept 1 workout from Apple Health: Unreadable GPX")
    }
}

struct ActivityPathTests {
    @Test func everyActivityIsAtActivities() {
        #expect(ActivityPath.list == "activities")
        #expect(ActivityPath.of("123") == "activities/123")
        #expect(ActivityPath.of("123") + "/photos" == "activities/123/photos")
        #expect(ActivityPath.page("123") == "activities/123")
    }

    @Test func aListItemNeedsNoKind() throws {
        let page = try JSONDecoder.headwind.decode(ActivityPage.self, from: Data(#"{"total":1,"offset":0,"items":[{"id":"9","date":"2026-11-20T08:00:00"}]}"#.utf8))
        #expect(page.items.first?.id == "9")
    }
}
