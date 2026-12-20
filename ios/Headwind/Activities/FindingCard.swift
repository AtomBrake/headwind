import SwiftUI

/// One of an activity's findings (GET /api/v1/activities/<id>'s `findings`, api 9) as the web activity page shows it: a question while it waits
/// ("This climb looks wrong", in the warning colours, at the top), else a card to undo the answer further down. Its title, text and buttons
/// come from the server, so a kind this app doesn't know yet still shows and can be answered; a climb adds the recorded and the map's climbs
/// and the stretches where the recording left the ground (templates/_elevation.html). A button posts
/// .../findings/<kind>/<answer>, asking first when the server gives a `confirm`; `onAnswered` then loads the activity again, so the stats and
/// charts show the heights now in use.
struct FindingCard: View {
    var finding: Finding
    /// The activity's path in the API (ActivityPath.of).
    var path: String
    var units: Units
    var onAnswered: (FindingReply) async -> Void
    @Environment(Session.self) private var session
    @State private var asking: Finding.Answer?
    @State private var sending = false
    @State private var error: AppError?

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text(finding.title).font(.subheadline.weight(.semibold))
                .foregroundStyle(finding.waiting ? .primary : .secondary)
            if let climb = finding.climb { ClimbPart(climb: climb, waiting: finding.waiting, units: units) }
            if let text = finding.text, !text.isEmpty {
                Text(text).font(.caption).foregroundStyle(.secondary)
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
        .alert("Something went wrong", isPresented: Binding(get: { error != nil }, set: { if !$0 { error = nil } }), presenting: error) { _ in
            Button("OK", role: .cancel) {}
        } message: { e in
            Text(e.localizedDescription)
        }
    }

    @ViewBuilder private var buttons: some View {
        ForEach(Array(finding.answers.enumerated()), id: \.element.id) { i, answer in
            let tap = { if answer.confirm == nil { Task { await send(answer) } } else { asking = answer } }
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

    private func send(_ answer: Finding.Answer) async {
        sending = true
        defer { sending = false }
        do throws(AppError) {
            let reply = try await session.call { client async throws(AppError) in
                try await client.post(path + "/findings/\(finding.kind)/\(answer.id)", json: [String: String](), as: FindingReply.self)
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

    var body: some View {
        HStack(alignment: .top, spacing: 24) {
            Stat(value: climb.recordedM.map { units.elevation(metres: $0) } ?? "none", caption: "Recorded climb")
            if let map = climb.mapM { Stat(value: "≈ " + units.elevation(metres: map), caption: "The map's") }
            if waiting, let patched = climb.patchedM, !climb.stretches.isEmpty {
                Stat(value: "≈ " + units.elevation(metres: patched), caption: "Stretches fixed")
            }
        }
        if waiting, let words = FindingWords.stretches(climb, units: units) {
            Text(words).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
        }
    }
}

/// The words the web card uses for a climb's stretches, here to be tested.
enum FindingWords {
    /// "The recording leaves the ground from 7.9 to 9.1 km (up to 300 m above it). Replacing only that stretch with the ground's heights, and
    /// keeping the rest as recorded, makes the climb about 240 m." nil with no stretches.
    static func stretches(_ climb: Finding.Climb, units: Units) -> String? {
        guard !climb.stretches.isEmpty else { return nil }
        let parts = climb.stretches.map { s in
            "from \(number(s.startM, units: units)) to \(units.distance(metres: s.endM)) (up to \(units.elevation(metres: abs(s.peakM))) "
                + "\(s.peakM > 0 ? "above" : "below") it)"
        }
        let listed = parts.count == 1 ? parts[0] : parts.dropLast().joined(separator: ", ") + " and " + parts[parts.count - 1]
        var out = "The recording leaves the ground \(listed)."
        if let patched = climb.patchedM {
            out += " Replacing only \(climb.stretches.count == 1 ? "that stretch" : "those stretches") with the ground's heights, and keeping "
                + "the rest as recorded, makes the climb about \(units.elevation(metres: patched))."
        }
        return out
    }

    /// A distance's number alone, as the first of "from 7.9 to 9.1 km".
    private static func number(_ m: Double, units: Units) -> String {
        (units.metric ? m / 1000 : m / 1609.344).formatted(.number.precision(.fractionLength(1)))
    }
}
