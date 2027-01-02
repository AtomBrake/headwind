import Foundation
import Testing
@testable import Headwind

struct PairLinkTests {
    @Test func theCaseOfAPathIsPartOfTheAddress() throws {
        func same(_ a: String, _ b: String) throws -> Bool { try #require(URL(string: a)).isSameServer(as: #require(URL(string: b))) }
        #expect(try same("https://example.com/Sam", "HTTPS://Example.com/Sam"))
        #expect(try !same("https://example.com/Sam", "https://example.com/sam"))
        #expect(try !same("https://example.com/Sam", "https://example.com"))
        #expect(try !same("https://example.com", "http://example.com") && !same("https://example.com", "https://example.com:8443"))
    }

    let token = "hw_TestOnlyNotARealToken0123456789abcdefghij"

    /// The message of the AppError `body` throws, or nil if it succeeds.
    private func failure(_ body: () throws(AppError) -> Pairing) -> String? {
        do throws(AppError) {
            _ = try body()
            return nil
        } catch {
            return error.localizedDescription
        }
    }

    private func offered(_ link: String) throws(AppError) -> Pairing {
        _ = try PairLink.offer(link)
        return Pairing(server: URL(string: "https://a.example")!, token: "")
    }

    @Test func readsALinkWithAOneTimeCode() throws {
        let code = "hwp_TestOnlyNotARealCode0123456789abcdefghij"
        let offer = try PairLink.offer("headwind://pair?u=https%3A%2F%2Fbike.example.com&c=\(code)")
        #expect(offer == PairOffer(server: try #require(URL(string: "https://bike.example.com")), key: .code(code)))
        for wrong in ["hwp_short", token] {
            #expect(failure { () throws(AppError) in try offered("headwind://pair?u=https%3A%2F%2Fa.example&c=\(wrong)") } == AppError.notAPairingLink.localizedDescription)
        }
        #expect(failure { () throws(AppError) in try offered("headwind://pair?u=http%3A%2F%2Fa.example&c=\(code)") } == AppError.insecureServer.localizedDescription)
    }

    /// For an older app: the page makes this link only when asked to.
    @Test func parsesTheLinkWithAToken() throws {
        // routes/phones.py: f"headwind://pair?u={quote(url, safe='')}&t={token}"
        let p = try PairLink.offer("headwind://pair?u=https%3A%2F%2Fbike.example.com%2Fhw&t=\(token)")
        #expect(p.server.absoluteString == "https://bike.example.com/hw")
        #expect(p.key == .token(token))
    }

    @Test func trimsWhitespaceAndTrailingSlashes() throws {
        let p = try PairLink.make(server: "  https://bike.example.com//\n", token: " \(token) ")
        #expect(p.server.absoluteString == "https://bike.example.com")
        #expect(p.token == token)
    }

    @Test func rejectsOtherLinks() {
        #expect(failure { () throws(AppError) in try offered("https://bike.example.com") } == AppError.notAPairingLink.localizedDescription)
        #expect(failure { () throws(AppError) in try offered("headwind://open?u=x") } == AppError.notAPairingLink.localizedDescription)
    }

    @Test func rejectsPlainHTTPExceptLocalDebug() throws {
        #expect(failure { () throws(AppError) in try PairLink.make(server: "http://bike.example.com", token: token) } == AppError.insecureServer.localizedDescription)
        #expect(failure { () throws(AppError) in try PairLink.make(server: "http://192.168.1.20:5001", token: token) } == AppError.insecureServer.localizedDescription)
        #expect(throws: (any Error).self) { try PairLink.make(server: "ftp://localhost", token: token) }
        if PairLink.allowsLocalHTTP {
            #expect(try PairLink.make(server: "http://localhost:5001", token: token).server.port == 5001)
        }
    }

    @Test func rejectsMissingOrMalformedTokens() {
        #expect(failure { () throws(AppError) in try PairLink.make(server: "https://a.example", token: "") } == AppError.badToken.localizedDescription)
        #expect(failure { () throws(AppError) in try PairLink.make(server: "https://a.example", token: "abc_123456789012345678901") } == AppError.badToken.localizedDescription)
        #expect(failure { () throws(AppError) in try offered("headwind://pair?u=https%3A%2F%2Fa.example") } == AppError.badToken.localizedDescription)
        #expect(failure { () throws(AppError) in try PairLink.make(server: "", token: token) } == AppError.missingServer.localizedDescription)
    }
}

struct DecodingTests {
    private func fixture(_ name: String) throws -> Data {
        let url = try #require(Bundle(for: BundleMarker.self).url(forResource: name, withExtension: "json"))
        return try Data(contentsOf: url)
    }

    @Test func decodesPing() throws {
        let ping = try JSONDecoder.headwind.decode(PingInfo.self, from: fixture("ping"))
        #expect(ping.api == 3 && !Session.tooOld(ping))
        #expect(ping.units == "metric")
        #expect(ping.calorieAdjustPct == 0)
        #expect(ping.serverUrl == "https://headwind.example.com")
    }

    @Test func favouriteSportsAreTheActivityListsFilters() throws {
        let ping = try JSONDecoder.headwind.decode(PingInfo.self, from: fixture("ping"))
        let favs = try #require(ping.favouriteSports)
        #expect(favs.map(\.id) == ["group:ride", "sport:Run"])
        #expect(favs.compactMap { ActivityFilter.query($0.id) } == [URLQueryItem(name: "group", value: "ride"), URLQueryItem(name: "sport", value: "Run")])
        #expect(favs[0].title == "\u{1F6B4} Rides")
        // Kept between launches as Session keeps the ping, with the plain coder
        let kept = try JSONDecoder().decode(PingInfo.self, from: JSONEncoder().encode(ping))
        #expect(kept.favouriteSports == favs)
        // Every sport, and nothing from a malformed filter
        #expect(ActivityFilter.query("") == nil && ActivityFilter.query("group:") == nil && ActivityFilter.query("only:Run") == nil)
        // An older server sends none
        #expect(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(#"{"api": 6}"#.utf8)).favouriteSports == nil)
    }

    @Test func decodesContactsWithAndWithoutSafetyAlerts() throws {
        let now = Data(#"""
            {"contacts": [{"id": 1, "name": "Sam", "email": "sam@example.com", "live_links": true, "safety_alerts": false}],
             "email": {"ready": true, "error": null, "settings_url": "/settings#email"},
             "safety": {"after_min": 30, "choices": [15, 20, 30, 45, 60, 90]}}
            """#.utf8)
        let list = try JSONDecoder.headwind.decode(ContactList.self, from: now)
        #expect(list.contacts[0].safetyAlerts == false && list.contacts[0].liveLinks)
        #expect(list.safety == SafetySetting(afterMin: 30, choices: [15, 20, 30, 45, 60, 90]))
        // A server from before safety alerts: no toggle for them, and no time to choose
        let old = Data(#"""
            {"contacts": [{"id": 1, "name": "Sam", "email": "sam@example.com", "live_links": true}], "email": {"ready": false}}
            """#.utf8)
        let before = try JSONDecoder.headwind.decode(ContactList.self, from: old)
        #expect(before.contacts[0].safetyAlerts == nil && before.safety == nil)
        // What the toggles send
        let body = try JSONSerialization.jsonObject(with: JSONEncoder().encode(ContactChange(safety_alerts: true))) as? [String: Bool]
        #expect(body == ["safety_alerts": true])
    }

    @Test func decodesToday() throws {
        let today = try JSONDecoder.headwind.decode(Today.self, from: fixture("today"))
        #expect(today.goals?.cal == 2400)
        #expect(today.eaten?.calories == 1005)
        #expect(today.waterMl == 1250)
        #expect(today.waterGoalMl == 2500)
        #expect(today.burnSource == "BMR (resting)")
        #expect(today.steps?.goal == 9000)
        #expect(today.weight?.unit == "stlb")
        #expect(today.entries?.count == 3)
        #expect(today.entries?.first?.foodName == "Porridge oats")
        #expect(today.entries?.first?.mealType == "breakfast")
    }

    @Test func decodesTodaysGoalsAndChallenges() throws {
        let today = try JSONDecoder.headwind.decode(Today.self, from: fixture("today"))
        let goals = try #require(today.activityGoals)
        #expect(goals.map(\.title) == ["100.0 mi of distance (rides) a week", "3 activities a week"])
        #expect(goals[0].status == "behind" && goals[0].toGoText == "38.9 mi" && goals[0].daysLeft == 3 && !goals[0].reached)
        #expect(goals[1].reached && goals[1].streak == 2)
        #expect(goals.map(\.caption) == ["38.9 mi to go · 3 days left", "Reached · 3 weeks in a row"])
        var moving = goals[1]
        moving.rolling = true
        moving.streak = 0
        #expect(moving.caption == "Currently met")
        moving.status = "behind"
        moving.toGoText = "2 activities"
        moving.daysLeft = 1
        #expect(moving.caption == "2 activities to go")
        let challenges = try #require(today.challenges)
        #expect(challenges[0].standing == "2nd of 3 · 149.8 mi")
        #expect(challenges[0].leaderLine == "Sam leads · 171.2 mi")
        #expect(challenges[1].standing == "Invitation from Alex" && challenges[1].leaderLine == nil)
        #expect(today.goals?.cal == 2400)                    // the nutrition goals keep their own key
    }

    @Test func aTieIsInTheServersWords() throws {
        let c = try JSONDecoder.headwind.decode(ChallengeStanding.self, from: Data(#"""
            {"id": 5, "name": "e", "place": 1, "of": 2, "text": "18 pts", "leader": null, "leader_is_me": false,
             "lead_line": "You are tied with Sam for first place · 18 pts"}
            """#.utf8))
        #expect(c.standing == "1st of 2 · 18 pts")
        #expect(c.leaderLine == "You are tied with Sam for first place · 18 pts")
    }

    @Test func ordinals() {
        #expect([1, 2, 3, 4, 11, 12, 13, 21, 22, 103, 111].map(ChallengeStanding.ordinal)
                == ["1st", "2nd", "3rd", "4th", "11th", "12th", "13th", "21st", "22nd", "103rd", "111th"])
    }

    @Test func aServerBeforeAPI4SendsNoGoals() throws {
        let today = try JSONDecoder.headwind.decode(Today.self, from: Data(#"{"date":"2026-11-29"}"#.utf8))
        #expect(today.activityGoals == nil && today.challenges == nil)
    }

    @Test func decodesTheWeightTrend() throws {
        let json = #"""
        {"raw": [{"date": "2026-12-10", "kg": 88.5, "source": "garmin", "scale": true, "trendKg": 88.9, "changeKg": -0.5},
                 {"date": "2026-12-16", "kg": 88.8, "source": "manual", "scale": false, "trendKg": 88.7, "changeKg": null}],
         "trend": [{"date": "2026-12-16", "kg": 88.7}, {"date": "2026-12-17", "kg": 88.71}],
         "unit": "kg", "dietStartDate": null, "periodStart": "2026-11-17", "periodEnd": "2026-12-17",
         "summary": {"changeKg": -1.2, "periodDays": 30, "weeklyRateKg": -0.28}, "milestones": [{"kg": 85.0, "label": "-5kg"}],
         "goal_weight_kg": 80}
        """#
        let w = try JSONDecoder.headwind.decode(WeightHistory.self, from: Data(json.utf8))
        #expect(w.raw.count == 2 && w.raw[0].scale == true && w.raw[1].changeKg == nil)
        #expect(w.latestTrendKg == 88.71 && w.goalWeightKg == 80 && w.summary?.changeSinceDietStartKg == nil)
        #expect(w.milestones?.first?.label == "-5kg")
        let day = try #require(WeightHistory.day("2026-12-17"))
        #expect(Calendar.current.component(.day, from: day) == 17)       // midnight here, not the evening before west of Greenwich
    }

    @Test func theWeightTrendNeedsAPI5AndWeightOn() throws {
        let ping = { (json: String) in try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8)) }
        #expect(try ping(#"{"api": 5, "features_off": []}"#).hasWeightTrend)
        #expect(try !ping(#"{"api": 5, "features_off": ["weight"]}"#).hasWeightTrend)
        #expect(try !ping(#"{"api": 4}"#).hasWeightTrend)
    }

    @Test func aSwitchedOffFeatureIsOffAndAnOlderServerHasEverythingOn() throws {
        let ping = { (json: String) in try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8)) }
        let off = try ping(#"{"api": 5, "features_off": ["health", "live", "nutrition", "recovery", "steps", "weight"]}"#)
        #expect(!off.isOn(.nutrition) && !off.isOn(.live) && off.isOn(.gear) && off.isOn(.friends))
        #expect(try ping(#"{"api": 4}"#).isOn(.nutrition))
    }

    @Test func appleHealthFiguresGoWithTheirFeatures() {
        #expect(HealthMetric.activeEnergy.features == [.nutrition])
        #expect(HealthMetric.weight.features.contains(.nutrition) && HealthMetric.weight.features.contains(.weight))
        #expect(HealthMetric.workouts.features.isEmpty)
        // Every figure but workouts is one the server takes at /health/days
        #expect(HealthMetric.allCases.allSatisfy { $0.features.allSatisfy(HealthMetric.dayFeatures.contains) })
    }

    @Test func todayIsEmptyWithNothingButFood() throws {
        let decode = { (json: String) in try JSONDecoder.headwind.decode(Today.self, from: Data(json.utf8)) }
        #expect(try TodayView.isEmpty(decode(#"{"date": "2026-12-17", "entries": [], "activity_goals": null, "workouts": []}"#)))
        #expect(try !TodayView.isEmpty(decode(#"{"date": "2026-12-17", "weight": {"raw": 80.1}}"#)))
    }

    @Test func decodesOverview() throws {
        let o = try JSONDecoder.headwind.decode(Overview.self, from: fixture("overview"))
        #expect(o.groups.map(\.key) == ["ride", "foot", "Strength"])
        #expect(o.groups.first?.totals["all"]?.count == 60 && o.groups.first?.totals["week"]?.distanceM == 237082)
        #expect(o.groups.last?.hasDistance == false && o.groups.last?.style == "time")
        #expect(o.weeklyAll.count == 12)
        #expect(o.weeklyAll.last?.current == true && o.weeklyAll.first?.by["foot"]?.distanceM == 5200)
        #expect(o.recovery?.restingHR == 48)
        #expect(o.title(for: .week) == "Week")             // a server from before the rolling periods sends none: the app's own words
        #expect(o.caption(for: .week) == nil)
    }

    @Test func overviewSaysWhatTheServerCountsAsAWeek() throws {
        let json = #"{"groups":[],"weekly_all":[],"periods":{"#
            + #""week":{"label":"Past 7 days","short":"7 days","dates":"17–23 Nov","from":"2026-11-17","to":"2026-11-23","days":7,"mode":"rolling"},"#
            + #""month":{"label":"November","short":"Month","dates":"Nov 2026","from":"2026-11-01","to":"2026-11-30","days":30,"mode":"calendar"},"#
            + #""year":{"label":"2026","short":"Year","dates":"2026","from":"2026-01-01","to":"2026-12-31","days":365,"mode":"rolling"}}}"#
        let o = try JSONDecoder.headwind.decode(Overview.self, from: Data(json.utf8))
        #expect(o.title(for: .week) == "7 days")
        #expect(o.caption(for: .week) == "Past 7 days · 17–23 Nov")
        #expect(o.caption(for: .year) == "2026")
        #expect(o.title(for: .all) == "All time" && o.caption(for: .all) == nil)
    }

    @Test func aServerFromBeforeTheActivitiesPathsIsTooOld() throws {
        for (json, old) in [(#"{"ok":true,"api":2}"#, true), (#"{"ok":true}"#, true), (#"{"ok":true,"api":3}"#, false), (#"{"ok":true,"api":4}"#, false)] {
            #expect(Session.tooOld(try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8))) == old)
        }
        #expect(AppError.serverTooOld.localizedDescription.contains("0.7.47"))
    }

    @Test func overviewDecodesWithNoActivitiesYet() throws {
        let o = try JSONDecoder.headwind.decode(Overview.self, from: Data(#"{"rider":"New","recovery":null,"groups":[],"weekly_all":[]}"#.utf8))
        #expect(o.groups.isEmpty && o.weeklyAll.isEmpty && o.recovery == nil)
    }

    @Test func decodesAFreshInstallWithNothingSet() throws {
        // No goals, no weight, no Garmin: the server sends nulls and empty lists rather than omitting the screen.
        let json = """
        {"date":"2026-10-17","rider":"New","goals":{"cal":null,"protein":null,"water":null},"eaten":{"calories":0,"protein":0,"carbs":0,"fat":0,"fibre":0},
         "remaining":{"calories":null,"protein":null},"water_ml":0,"water_goal_ml":null,"burned":null,"burn_source":null,
         "steps":{"today":null,"goal":8000},"weight":{"raw":null,"trend":null,"unit":"kg"},"entries":[],"recent":[],"favourites":[],"workouts":[]}
        """
        let today = try JSONDecoder.headwind.decode(Today.self, from: Data(json.utf8))
        #expect(today.goals?.cal == nil)
        #expect(today.steps?.today == nil)
        #expect(today.entries?.isEmpty == true)
    }
}

/// The server's outside address from /ping, when it isn't the one this phone paired with (Session.movedServer).
@MainActor
struct ServerMoveTests {
    private let token = "hw_" + String(repeating: "a", count: 32)

    private func session(pairedWith server: String, pingSays serverUrl: String?, defaults: UserDefaults) throws -> Session {
        defaults.set(try JSONEncoder().encode(PingInfo(serverUrl: serverUrl)), forKey: "ping-info")
        return Session(store: MemoryPairingStore(Pairing(server: URL(string: server)!, token: token)), defaults: defaults)
    }

    private func freshDefaults() -> UserDefaults {
        let name = "ServerMoveTests-\(UUID().uuidString)"
        let d = UserDefaults(suiteName: name)!
        d.removePersistentDomain(forName: name)
        return d
    }

    @Test func offersTheNewAddress() throws {
        let s = try session(pairedWith: "https://192.168.1.5", pingSays: "https://headwind.example.com", defaults: freshDefaults())
        #expect(s.movedServer == URL(string: "https://headwind.example.com"))
    }

    @Test func notWhenItsTheSameOrThereIsNoneOrItIsntHTTPS() throws {
        #expect(try session(pairedWith: "https://Headwind.example.com", pingSays: "https://headwind.example.com/", defaults: freshDefaults()).movedServer == nil)
        #expect(try session(pairedWith: "https://headwind.example.com", pingSays: nil, defaults: freshDefaults()).movedServer == nil)
        #expect(try session(pairedWith: "https://headwind.example.com", pingSays: "http://192.168.1.5", defaults: freshDefaults()).movedServer == nil)
    }

    @Test func notNowIsRemembered() throws {
        let defaults = freshDefaults()
        let s = try session(pairedWith: "https://192.168.1.5", pingSays: "https://headwind.example.com", defaults: defaults)
        s.declineMove()
        #expect(s.movedServer == nil)
        #expect(try session(pairedWith: "https://192.168.1.5", pingSays: "https://headwind.example.com", defaults: defaults).movedServer == nil)
        #expect(try session(pairedWith: "https://192.168.1.5", pingSays: "https://other.example.com", defaults: defaults).movedServer != nil,
                "another new address is offered again")
    }
}

struct UnitsTests {
    @Test func distanceFollowsTheServerSetting() {
        #expect(Units(system: "metric").distance(metres: 42_195) == "42.2 km")
        #expect(Units(system: "imperial").distance(metres: 160_934.4) == "100 mi")
        #expect(Units(system: "imperial").elevation(metres: 100) == "328 ft")
    }

    @Test func weightInStonesAndPounds() {
        #expect(Units.weight(kg: 77.9, unit: "stlb") == "12 st 3.7 lb")
        #expect(Units.weight(kg: 77.9, unit: "kg") == "77.9 kg")
        #expect(Units.weight(kg: 63.5, unit: "stlb") == "10 st 0.0 lb")   // 13.99.. lb must not print as "9 st 14.0 lb"
    }

    @Test func weightChangesAndAxisLabels() {
        #expect(Units.weightChange(kg: -0.635, unit: "stlb") == "−1.4 lb")
        #expect(Units.weightChange(kg: 0.3, unit: "kg") == "+0.3 kg")
        #expect(Units.weightChange(kg: -0.01, unit: "kg") == "0.0 kg")      // no sign on a change that rounds to nothing
        #expect(Units.weightAxis(185.5, unit: "stlb") == "13st 3.5")
        #expect(Units.weightAxis(182, unit: "stlb") == "13st 0")
        #expect(Units.weightAxis(84, unit: "kg") == "84 kg")
    }

    @Test func durations() {
        #expect(Units.duration(seconds: 3 * 3600 + 5 * 60) == "3h 05m")
        #expect(Units.duration(seconds: 59 * 60) == "59m")
        #expect(Units.duration(seconds: 39) == "39s")
        #expect(Units.clock(seconds: 3727) == "1:02:07")
        #expect(Units.clock(seconds: 41) == "0:41")
    }
}

private final class BundleMarker {}

struct FriendLinkTests {
    let code = "hwfc_eyJ1IjoiaHR0cHM6Ly9zYW0uZXhhbXBsZSIsInQiOiJod2ZfYWJjIn0"

    @Test func readsTheCodeAndTheLinkInTheQR() {
        // services/feed_tokens.py: share_code, and share_link = "headwind://friend?c=" + code
        #expect(FriendLink.code(in: code) == code)
        #expect(FriendLink.code(in: "  \(code)\n") == code)
        #expect(FriendLink.code(in: "headwind://friend?c=\(code)") == code)
    }

    @Test func refusesWhatIsntOne() {
        #expect(FriendLink.code(in: "hwf_aFeedTokenNotACode0123456789") == nil)
        #expect(FriendLink.code(in: "headwind://pair?u=https%3A%2F%2Fa.example&t=hw_x") == nil)
        #expect(FriendLink.code(in: "headwind://friend?c=nonsense") == nil)
        #expect(FriendLink.code(in: "hwfc_") == nil)
    }

    @Test func aFriendLinkIsntTakenForPairing() async {
        let session = await Session(store: MemoryPairingStore())
        await session.handle(url: URL(string: "headwind://friend?c=\(code)")!)
        #expect(await session.pendingFriendCode == code)
        #expect(await session.pendingLink == nil)
    }

    /// As routes/api_v1.friend_token and friend_token_renew write it (tests/test_friend_codes.py).
    private func share(_ more: String = "") throws -> FriendShare {
        try JSONDecoder.headwind.decode(FriendShare.self, from: Data("""
        {"id": 6, "url": "https://h.example", "code": "\(code)", "link": "headwind://friend?c=\(code)"\(more)}
        """.utf8))
    }

    @Test func aCodeRunsOut() throws {
        let asked = Date(timeIntervalSince1970: 1_800_000_000)
        let made = MadeCode(name: "Sam", share: try share(#", "expires": "14:32", "expires_in": 900"#), asked: asked)
        #expect(made.ends == asked.addingTimeInterval(900))
        #expect(made.left(at: asked) == "15 min left" && made.left(at: asked.addingTimeInterval(1)) == "15 min left")
        #expect(made.left(at: asked.addingTimeInterval(840)) == "1 min left" && made.left(at: asked.addingTimeInterval(860)) == "40 s left")
        #expect(!made.hasRunOut(at: asked.addingTimeInterval(899)) && made.hasRunOut(at: asked.addingTimeInterval(900)))
        #expect(made.left(at: asked.addingTimeInterval(2000)) == "0 s left")
    }

    @Test func anOlderServersCodeDoesntRunOut() throws {
        let made = MadeCode(name: "Sam", share: try share(#", "token": "hwf_x""#), asked: .now)
        #expect(made.ends == nil && made.left() == nil && !made.hasRunOut(at: .distantFuture))
    }

    @Test func photosAndNewCodesNeedApi23WithFriendsOn() throws {
        func ping(_ json: String) throws -> PingInfo { try JSONDecoder.headwind.decode(PingInfo.self, from: Data(json.utf8)) }
        let new = try ping(#"{"ok": true, "api": 23}"#), old = try ping(#"{"ok": true, "api": 22}"#)
        let off = try ping(#"{"ok": true, "api": 23, "features_off": ["friends"]}"#)
        #expect(new.hasFriendPhotos && new.canRenewFriendCode)
        #expect(!old.hasFriendPhotos && !old.canRenewFriendCode && !off.hasFriendPhotos && !off.canRenewFriendCode)
    }

    @Test func theCodesRequestSaysWhetherPhotosAreShared() throws {
        let body = FriendTokenRequest(name: "Sam", rides: true, segments: true, foods: false, out_now: false, photos: true, since: nil, until: nil,
                                      server_url: "https://h.example")
        let sent = try JSONSerialization.jsonObject(with: JSONEncoder().encode(body)) as? [String: Any]
        #expect(sent?["photos"] as? Bool == true)
    }

    /// As routes/api_v1._friend_photo_list writes them (tests/test_friend_photos.py).
    @Test func aFriendsPhotosAreTold() throws {
        let photos = try JSONDecoder.headwind.decode(PhotoList.self, from: Data("""
        {"photos": [{"id": 5, "caption": "Top", "url": "/api/v1/activities/f1_ride/friend-photo/5", "video": false, "friend": true,
                     "thumb_url": "/api/v1/activities/f1_ride/friend-photo/5/thumb", "lat": 51.5, "lng": -0.1, "placed_by": null},
                    {"id": 6, "url": "/api/v1/photos/a.jpg", "thumb_url": "/api/v1/photos/a_t.jpg"}]}
        """.utf8)).photos
        #expect(photos.map(\.isFriends) == [true, false] && photos[0].thumbUrl == "/api/v1/activities/f1_ride/friend-photo/5/thumb")
        #expect(photos[0].coordinate != nil && photos[0].spoken == "Top")
    }

    @Test func quickRangesLeaveTheEndOpen() {
        var cal = Calendar(identifier: .gregorian)
        cal.timeZone = TimeZone(identifier: "Europe/London")!
        let now = cal.date(from: DateComponents(year: 2026, month: 10, day: 31, hour: 23, minute: 30))!
        let picked = cal.date(from: DateComponents(year: 2026, month: 3, day: 1, hour: 0, minute: 10))!
        #expect(ShareRange.all.window(since: picked, until: nil, now: now, calendar: cal) == (nil, nil))
        #expect(ShareRange.month.window(since: picked, until: nil, now: now, calendar: cal) == ("2026-09-30", nil))
        #expect(ShareRange.today.window(since: picked, until: nil, now: now, calendar: cal) == ("2026-10-31", nil))
        #expect(ShareRange.custom.window(since: picked, until: now, now: now, calendar: cal) == ("2026-03-01", "2026-10-31"))
    }
}
