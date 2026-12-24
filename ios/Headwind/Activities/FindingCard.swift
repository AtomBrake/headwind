import SwiftUI

/// One of an activity's findings (GET /api/v1/activities/<id>'s `findings`, api 9) as the web activity page shows it: a question while it waits
/// ("This climb looks wrong", in the warning colours, at the top), else a card to undo the answer further down. Its title, text and buttons
/// come from the server, so a kind this app doesn't know yet still shows and can be answered; a climb adds the recorded and the map's climbs
/// and the stretches where the recording left the ground (templates/_check_climb.html), and an uplift day its climbs to tick as lifts
/// (_check_uplift.html). Where the finding is can be picked out on the map and the charts (`picked`, as the web's Show on the map). A button
/// posts .../findings/<kind>/<answer>, with the answer's input when it takes one, asking first when the server gives a `confirm`; `onAnswered`
/// then loads the activity again, so the stats and charts show the heights now in use.
struct FindingCard: View {
    var finding: Finding
    /// The activity's path in the API (ActivityPath.of).
    var path: String
    var units: Units
    /// What's picked out on the map and the charts, of any of the activity's findings.
    @Binding var picked: Finding.Place?
    var onAnswered: (FindingReply) async -> Void
    @Environment(Session.self) private var session
    @State private var asking: Finding.Answer?
    @State private var sending = false
    @State private var error: AppError?
    /// The lifts ticked or unticked here, by their place in the answer's options; the rest are as the server suggests.
    @State private var ticks: [Int: Bool] = [:]
    @State private var dating: Finding.Answer?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(finding.title).font(.subheadline.weight(.semibold))
                .foregroundStyle(finding.waiting ? .primary : .secondary)
            if let climb = finding.climb { ClimbPart(climb: climb, waiting: finding.waiting, units: units, places: finding.show ?? []) }
            if let text = finding.text, !text.isEmpty {
                Text(text).font(.caption).foregroundStyle(.secondary)
            }
            if let lifts, !lifts.isEmpty {
                DisclosureGroup("Select the lifts yourself") { liftRows(lifts) }
                    .font(.subheadline)                     // no identifier of its own: it would replace its rows'
            } else if finding.waiting, let places = finding.show, !places.isEmpty {
                PlacePicker(places: places, picked: $picked)
            }
            if !finding.answers.isEmpty {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) { buttons }
                    VStack(alignment: .leading, spacing: 8) { buttons }
                }
                .disabled(sending)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(16)
        .background(finding.waiting ? Color.orange.opacity(0.12) : Color(.secondarySystemGroupedBackground),
                    in: RoundedRectangle(cornerRadius: 16, style: .continuous))
        .overlay {
            if finding.waiting {
                RoundedRectangle(cornerRadius: 16, style: .continuous).strokeBorder(Color.orange.opacity(0.45))
            }
        }
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("finding-\(finding.kind)")
        .confirmationDialog(asking?.confirm ?? "", isPresented: Binding(get: { asking != nil }, set: { if !$0 { asking = nil } }),
                            titleVisibility: .visible, presenting: asking) { answer in
            Button(answer.label) { Task { await send(answer) } }
        }
        .sheet(item: $dating) { answer in
            StartSheet(answer: answer) { when in Task { await send(answer, input: .datetime(when)) } }
        }
        .alert("There was an error", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } }), presenting: error) { _ in
            Button("OK", role: .cancel) {}
        } message: { e in
            Text(e.localizedDescription)
        }
    }

    @ViewBuilder private var buttons: some View {
        ForEach(Array(finding.answers.enumerated()), id: \.element.id) { i, answer in
            let tap = {
                if answer.input?.type == "datetime" { dating = answer } else if answer.confirm == nil { Task { await send(answer) } } else { asking = answer }
            }
            if i == 0 && finding.waiting {
                Button(answer.label, action: tap).buttonStyle(.borderedProminent)
                    .accessibilityIdentifier("finding-answer-\(answer.id)")
            } else {
                Button(answer.label, action: tap).buttonStyle(.bordered)
                    .accessibilityIdentifier("finding-answer-\(answer.id)")
            }
        }
        .font(.subheadline)
        .fixedSize()
    }

    /// The climbs to tick, of the answer that takes them.
    private var lifts: [Finding.Lift]? { finding.answers.lazy.compactMap { $0.input?.type == "lifts" ? $0.input?.options : nil }.first }

    private func isTicked(_ i: Int, _ lift: Finding.Lift) -> Bool { ticks[i] ?? lift.ticked ?? false }

    @ViewBuilder private func liftRows(_ lifts: [Finding.Lift]) -> some View {
        let places = finding.show ?? []
        VStack(alignment: .leading, spacing: 10) {
            ForEach(Array(lifts.enumerated()), id: \.offset) { i, lift in
                HStack(spacing: 10) {
                    Toggle(isOn: Binding(get: { isTicked(i, lift) }, set: { ticks[i] = $0 })) {
                        VStack(alignment: .leading, spacing: 1) {
                            Text(FindingWords.lift(lift, climb: climb(i, lift), units: units)).font(.subheadline).monospacedDigit()
                            Text(FindingWords.why(climb(i, lift)?.why, sport: ridden)).font(.caption).foregroundStyle(.secondary)
                        }
                    }
                    .accessibilityIdentifier("finding-lift-\(i)")
                    if places.count == lifts.count {
                        PlaceButton(place: places[i], picked: $picked) { Image(systemName: "map") }
                            .accessibilityLabel("Show this climb on the map")
                            .accessibilityIdentifier("finding-lift-map-\(i)")
                    }
                }
            }
        }
        .padding(.top, 8)
    }

    private func climb(_ i: Int, _ lift: Finding.Lift) -> Finding.Uplift.Climb? {
        guard let all = finding.uplift?.climbs, all.indices.contains(i), all[i].t0 == lift.t0 else { return nil }
        return all[i]
    }

    /// "climbed" on snow, "ridden" on a bike, for a climb that doesn't look like a lift.
    private var ridden: String { finding.uplift?.snow == true ? "climbed" : "ridden" }

    /// The input an answer is sent with: the lifts as ticked here. One with no input sends none.
    private func input(for answer: Finding.Answer) -> FindingAnswerBody.Input? {
        guard answer.input?.type == "lifts", let options = answer.input?.options else { return nil }
        return .lifts(options.enumerated().map { i, l in .init(t0: l.t0, t1: l.t1, ticked: isTicked(i, l)) })
    }

    private func send(_ answer: Finding.Answer, input given: FindingAnswerBody.Input? = nil) async {
        sending = true
        defer { sending = false }
        let body = FindingAnswerBody(input: given ?? input(for: answer))
        do throws(AppError) {
            let reply = try await session.call { client async throws(AppError) in
                try await client.post(path + "/findings/\(finding.kind)/\(answer.id)", json: body, as: FindingReply.self)
            }
            await onAnswered(reply)
        } catch {
            self.error = error
        }
    }
}

/// A climb's own part: the recorded and the map's climbs side by side, and where the recording left the ground.
private struct ClimbPart: View {
    var climb: Finding.Climb
    var waiting: Bool
    var units: Units
    var places: [Finding.Place]

    var body: some View {
        HStack(alignment: .top, spacing: 24) {
            Stat(value: climb.recordedM.map { units.elevation(metres: $0) } ?? "none", caption: "Recorded climb")
            if let map = climb.mapM { Stat(value: "≈ " + units.elevation(metres: map), caption: "The map's") }
            if waiting, let patched = climb.patchedM, !climb.stretches.isEmpty {
                Stat(value: "≈ " + units.elevation(metres: patched), caption: "Stretches fixed")
            }
        }
        if waiting, let words = FindingWords.stretches(climb, units: units, places: places) {
            Text(words).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// "Show on the map:" and a button for each place, as the web card has them; "on the charts" for an activity with no GPS.
private struct PlacePicker: View {
    var places: [Finding.Place]
    @Binding var picked: Finding.Place?

    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            Text(places.contains { !$0.line.isEmpty } ? "Show on the map" : "Show on the charts").font(.caption).foregroundStyle(.secondary)
            ForEach(Array(places.enumerated()), id: \.offset) { i, place in
                PlaceButton(place: place, picked: $picked) {
                    Label(place.label, systemImage: "map").font(.caption.weight(.medium)).multilineTextAlignment(.leading)
                }
                .accessibilityIdentifier("finding-show-\(i)")
            }
        }
    }
}

/// Picks a place out on the map and the charts; a second tap clears it.
private struct PlaceButton<Content: View>: View {
    var place: Finding.Place
    @Binding var picked: Finding.Place?
    @ViewBuilder var label: Content

    var body: some View {
        let on = picked == place
        Button { picked = on ? nil : place } label: { label }
            .buttonStyle(.bordered)
            .tint(on ? .purple : .accentColor)
            .accessibilityAddTraits(on ? .isSelected : [])
    }
}

/// The date and time an activity really started, for a device whose clock was wrong. Save waits until one is chosen.
private struct StartSheet: View {
    var answer: Finding.Answer
    var onSave: (String) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var when = Date.now
    @State private var chosen = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    // A day ahead at most, for one done east of here: the server refuses what can't be right
                    DatePicker(answer.input?.label ?? "Start", selection: $when, in: ...Date.now.addingTimeInterval(86400))
                        .datePickerStyle(.graphical)
                        .accessibilityIdentifier("finding-date")
                } header: {
                    Text(answer.input?.label ?? "Start")
                } footer: {
                    Text("Enter the local time at the place of the activity. The track, laps and charts move with it.")
                }
            }
            .onChange(of: when) { chosen = true }
            .navigationTitle(answer.label)
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        onSave(FindingWords.wallClock(when))
                        dismiss()
                    }
                    .disabled(!chosen)
                }
            }
        }
    }
}

/// The words the web cards use for a climb's stretches and an uplift day's climbs, and a date as the server takes it, here to be tested.
enum FindingWords {
    /// "+8:42 · 240 m up in 6:10"
    static func lift(_ lift: Finding.Lift, climb: Finding.Uplift.Climb?, units: Units) -> String {
        "+" + Units.clock(seconds: lift.t0) + (lift.gainM.map { " · \(units.elevation(metres: $0)) up" } ?? "")
            + (climb?.secs.map { " in " + Units.clock(seconds: $0) } ?? "")
    }

    /// Why a climb looks like a lift (templates/_uplift_lifts.html), or `sport`'s own word for one that doesn't.
    static func why(_ why: String?, sport: String) -> String {
        switch why {
        case "fast": "faster than a person \(sport == "climbed" ? "climbs" : "rides")"
        case "power": "needs more power than a rider has"
        case "resting": "heart rate lower than on the descents"
        case "no pedalling": "no pedalling"
        case "no fix": "climbed while the track almost did not move"
        default: sport
        }
    }

    /// "2026-10-20T18:30": the date as picked, with no zone.
    static func wallClock(_ date: Date) -> String {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd'T'HH:mm"
        return f.string(from: date)
    }

    /// "The recording leaves the ground from 7.9 to 9.1 km (302 m too high at the maximum, compared with the recording near it). If you use
    /// the ground's heights only for that stretch, and keep all other recorded heights, the climb is approximately 240 m." nil with no stretches.
    static func stretches(_ climb: Finding.Climb, units: Units, places: [Finding.Place] = []) -> String? {
        guard !climb.stretches.isEmpty else { return nil }
        let named = places.count == climb.stretches.count          // the server's words for each, so the text and the buttons agree
        let parts = climb.stretches.enumerated().map { i, s in
            "from \(named ? places[i].label : "\(number(s.startM, units: units)) to \(units.distance(metres: s.endM))") (\(units.elevation(metres: abs(s.peakM))) "
                + "too \(s.peakM > 0 ? "high" : "low") at the maximum, compared with the recording near it)"
        }
        let listed = parts.count == 1 ? parts[0] : parts.dropLast().joined(separator: ", ") + " and " + parts[parts.count - 1]
        var out = "The recording leaves the ground \(listed)."
        if let patched = climb.patchedM {
            out += " If you use the ground's heights only for \(climb.stretches.count == 1 ? "that stretch" : "those stretches"), and keep "
                + "all other recorded heights, the climb is approximately \(units.elevation(metres: patched))."
        }
        return out
    }

    /// A distance's number alone, as the first of "from 7.9 to 9.1 km".
    private static func number(_ m: Double, units: Units) -> String {
        (units.metric ? m / 1000 : m / 1609.344).formatted(.number.precision(.fractionLength(1)))
    }
}
