import MapKit
import SwiftUI

/// GET /api/v1/activities/<id>/crop (api 25, services/crop.page): an activity's recording, thinned, to choose where to cut it. Each list has one
/// value for each second in `t`.
struct CropPage: Decodable, Equatable {
    /// Seconds into the recording.
    var t: [Double]
    /// [lat, lng], nil where there was no fix; nil altogether with no track, or in a Zwift world.
    var ll: [[Double]?]?
    /// Metres along.
    var d: [Double?]?
    /// Metres per second.
    var v: [Double?]?
    var hr: [Double?]?
    var first: Double
    var last: Double
    var start: Double
    var end: Double
    /// The least that a crop must keep, in seconds.
    var minS: Double
    /// The time of day at second 0, in seconds.
    var clockS: Double
}

/// Where an activity is cut: its two ends, in seconds into the recording, and what they keep, as static/js/crop.js works it out.
struct CropEnds: Equatable {
    enum End: String, CaseIterable, Identifiable {
        case start, end
        var id: String { rawValue }
    }

    let page: CropPage
    private(set) var start: Double
    private(set) var end: Double

    init(_ page: CropPage) {
        self.page = page
        start = page.start
        end = page.end
    }

    subscript(_ which: End) -> Double { which == .start ? start : end }

    /// Move one end, to a whole second. The other stays, with the least that can be kept between them.
    mutating func move(_ which: End, to s: Double) {
        let s = s.rounded()
        if which == .start { start = max(page.first, min(s, end - page.minS)) } else { end = min(page.last, max(s, start + page.minS)) }
    }

    var cutsSomething: Bool { start > page.first || end < page.last }

    /// The time of day at a second of the recording: "09:01:00".
    func clock(_ s: Double) -> String {
        let c = ((Int(page.clockS + s.rounded()) % 86400) + 86400) % 86400
        return String(format: "%02d:%02d:%02d", c / 3600, c % 3600 / 60, c % 60)
    }

    /// The first point at or after a second.
    private func index(from s: Double) -> Int {
        var lo = 0, hi = page.t.count
        while lo < hi {
            let mid = (lo + hi) / 2
            if page.t[mid] < s { lo = mid + 1 } else { hi = mid }
        }
        return lo
    }

    /// Metres along at a second, between the points on each side of it.
    func along(_ s: Double) -> Double? {
        guard let d = page.d, !d.isEmpty else { return nil }
        let i = min(index(from: s), d.count - 1)
        guard i > 0, let a = d[i - 1], let b = d[i], page.t[i] > page.t[i - 1] else { return d[i] ?? 0 }
        return a + (b - a) * min(1, max(0, (s - page.t[i - 1]) / (page.t[i] - page.t[i - 1])))
    }

    /// "Cuts off the first 1:00 and the last 0:25. Keeps 2.2 km in 23:59."
    func summary(distance: (Double) -> String) -> String {
        var cut: [String] = []
        if start > page.first { cut.append("the first " + Units.clock(seconds: start - page.first)) }
        if end < page.last { cut.append("the last " + Units.clock(seconds: page.last - end)) }
        var kept = Units.clock(seconds: end - start)
        if let a = along(start), let b = along(end) { kept = distance(max(0, b - a)) + " in " + kept }
        return cut.isEmpty ? "Nothing to cut off yet: \(kept)." : "Cuts off \(cut.joined(separator: " and ")). Keeps \(kept)."
    }

    // MARK: On the map

    private func point(_ i: Int) -> CLLocationCoordinate2D? {
        guard let ll = page.ll, ll.indices.contains(i), let p = ll[i], p.count >= 2 else { return nil }
        return CLLocationCoordinate2D(latitude: p[0], longitude: p[1])
    }

    /// Where the athlete was at a second: on the line between the fixes on each side of it.
    func place(_ s: Double) -> CLLocationCoordinate2D? {
        let i = index(from: s)
        let after = (i..<max(i, page.t.count)).first { point($0) != nil }
        let before = (0..<min(i, page.t.count)).last { point($0) != nil }
        guard let b = after, let to = point(b) else { return before.flatMap(point) }
        guard let a = before, let from = point(a), page.t[b] > page.t[a] else { return to }
        let share = min(1, max(0, (s - page.t[a]) / (page.t[b] - page.t[a])))
        return CLLocationCoordinate2D(latitude: from.latitude + (to.latitude - from.latitude) * share,
                                      longitude: from.longitude + (to.longitude - from.longitude) * share)
    }

    /// The track from one second to another, its ends included.
    func line(_ from: Double, _ to: Double) -> [CLLocationCoordinate2D] {
        guard to > from else { return [] }
        let inside = page.t.indices.filter { page.t[$0] > from && page.t[$0] < to }.compactMap(point)
        return [place(from)].compactMap { $0 } + inside + [place(to)].compactMap { $0 }
    }

    /// The second to move an end to when it is dragged to a place on the map: the nearest point of the track. Where the track passes there more
    /// than once (out and back on one road, laps), the pass nearest in time to where the end is now, so that the end does not jump to another.
    /// `reach`: how many metres farther than the nearest a pass can be and still count.
    func second(for which: End, near at: CLLocationCoordinate2D, reach: Double) -> Double? {
        let perLng = cos(at.latitude * .pi / 180)
        let away = page.t.indices.map { i -> Double in
            guard let p = point(i) else { return .infinity }
            return hypot(p.latitude - at.latitude, (p.longitude - at.longitude) * perLng) * 111_195
        }
        guard let nearest = away.min(), nearest.isFinite else { return nil }
        let now = self[which]
        var best: (gap: Double, second: Double)?
        var i = 0
        while i < away.count {
            guard away[i] <= nearest + reach else { i += 1; continue }
            var j = i, closest = i
            while j < away.count, away[j] <= nearest + reach {
                if away[j] < away[closest] { closest = j }
                j += 1
            }
            let gap = now < page.t[i] ? page.t[i] - now : max(0, now - page.t[j - 1])
            if best == nil || gap < best!.gap { best = (gap, page.t[closest]) }
            i = j
        }
        return best?.second
    }
}

/// Cut the start or the end off an activity, as the web's Crop page: two ends to drag on the map and on the chart, with buttons for an exact
/// second. What is cut off is dashed on the map and shaded on the chart. The server works out the new figures and keeps the full recording: Undo
/// is in the activity's Changes card.
struct CropView: View {
    /// The activity's path in the API (ActivityPath.of).
    var path: String
    var sport: String?
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @State private var ends: CropEnds?
    @State private var error: AppError?
    @State private var problem: AppError?
    @State private var sending = false

    private struct Cut: Encodable { var start: Double, end: Double, last: Double }

    var body: some View {
        NavigationStack {
            Loaded(value: ends, error: error, retry: load) { now in
                ScrollView {
                    VStack(alignment: .leading, spacing: 16) {
                        let move = { (which: CropEnds.End, s: Double) in ends?.move(which, to: s); return }
                        if now.place(now.start) != nil {
                            CropMap(ends: now, move: move)
                                .frame(height: 280)
                                .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                        }
                        if let values = now.page.v ?? now.page.hr {
                            Card(title: now.page.v == nil ? "Heart rate · bpm" : "Speed · \(session.units.metric ? "km/h" : "mph")") {
                                CropChart(ends: now, values: values, fromZero: now.page.v != nil, move: move)
                            }
                        }
                        Text(now.summary(distance: distance))
                            .font(.headline)
                            .fixedSize(horizontal: false, vertical: true)
                            .accessibilityIdentifier("crop-keeps")
                        Card(title: nil) {
                            CropEndRow(title: "Starts at", which: .start, ends: now, move: move)
                            Divider()
                            CropEndRow(title: "Finishes at", which: .end, ends: now, move: move)
                        }
                        Text("Drag the two ends to the correct start and finish. Headwind calculates the figures, laps, best times and segments again from the part that stays. It keeps the full recording, thus you can undo this in Changes.")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                    .padding(16)
                    .disabled(sending)
                }
                .background(Color(.systemGroupedBackground))
            }
            .navigationTitle("Crop")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() }.disabled(sending) }
                ToolbarItem(placement: .confirmationAction) {
                    if sending {
                        ProgressView()
                    } else {
                        Button("Crop") { Task { await crop() } }
                            .disabled(ends?.cutsSomething != true)
                            .accessibilityIdentifier("crop-go")
                    }
                }
            }
            .alert("Headwind did not crop the activity", isPresented: Binding(get: { problem != nil }, set: { if !$0 { problem = nil } }),
                   presenting: problem) { _ in
                Button("OK", role: .cancel) {}
            } message: { Text($0.localizedDescription) }
            .task { if ends == nil { await load() } }
        }
        .interactiveDismissDisabled()               // a drag of an end must not close it
    }

    private func distance(_ m: Double) -> String {
        Sport(rawValue: sport ?? "").map { session.units.distance(metres: m, sport: $0) } ?? session.units.distance(metres: m)
    }

    private func load() async {
        do throws(AppError) {
            ends = CropEnds(try await session.load(path + "/crop", as: CropPage.self))
            error = nil
        } catch {
            self.error = error
        }
    }

    private func crop() async {
        guard let ends else { return }
        sending = true
        defer { sending = false }
        // last: the server refuses a second crop after a lost reply, which would cut into what is left
        let body = Cut(start: ends.start, end: ends.end, last: ends.page.last)
        do throws(AppError) {
            _ = try await session.call { client async throws(AppError) in
                try await client.post(path + "/crop", json: body, timeout: 120, as: Ignored.self)
            }
            dismiss()
        } catch {
            problem = error
        }
    }
}

private extension CropEnds.End {
    var colour: Color { self == .start ? .green : .red }
    var name: String { self == .start ? "Start" : "Finish" }
}

/// One end's time of day, with buttons to move it by a second or ten.
private struct CropEndRow: View {
    var title: String
    var which: CropEnds.End
    var ends: CropEnds
    var move: (CropEnds.End, Double) -> Void

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(spacing: 8) {
                Circle().fill(which.colour).frame(width: 10, height: 10)
                Text(title)
                Spacer(minLength: 8)
                Text(ends.clock(ends[which])).font(.body.weight(.semibold)).monospacedDigit()
                    .accessibilityIdentifier("crop-\(which.rawValue)-at")
            }
            HStack(spacing: 8) {
                nudge(-10)
                nudge(-1)
                nudge(1)
                nudge(10)
            }
        }
    }

    private func nudge(_ by: Double) -> some View {
        let n = Int(abs(by))
        return Button { move(which, ends[which] + by) } label: {
            Text("\(by < 0 ? "−" : "+")\(n) s").monospacedDigit().lineLimit(1).minimumScaleFactor(0.7).frame(maxWidth: .infinity)
        }
        .buttonStyle(.bordered)
        .accessibilityLabel("\(title): \(n) \(n == 1 ? "second" : "seconds") \(by < 0 ? "earlier" : "later")")
        .accessibilityIdentifier("crop-\(which.rawValue)\(by < 0 ? "-" : "+")\(n)")
    }
}

/// VoiceOver moves an end by ten seconds with a swipe up or down.
private struct AdjustableEnd: ViewModifier {
    var which: CropEnds.End
    var on: String
    var ends: CropEnds
    var move: (CropEnds.End, Double) -> Void

    func body(content: Content) -> some View {
        content
            .accessibilityElement(children: .ignore)
            .accessibilityLabel("\(which.name) on the \(on)")
            .accessibilityValue(ends.clock(ends[which]))
            .accessibilityAdjustableAction { direction in
                switch direction {
                case .increment: move(which, ends[which] + 10)
                case .decrement: move(which, ends[which] - 10)
                @unknown default: break
                }
            }
            .accessibilityIdentifier("crop-\(on)-\(which.rawValue)")
    }
}

/// The track, what is cut off dashed, and a dot at each end. The dots are over the map and not in it, so that a drag of one does not move the map.
private struct CropMap: View {
    var ends: CropEnds
    var move: (CropEnds.End, Double) -> Void
    /// Where the map is: the dots are placed again when it moves.
    @State private var seen: MKMapRect?
    /// From the finger to the middle of the dot, so that it does not jump under the finger.
    @State private var grip: CGSize?

    private static let space = "crop-map"
    private static let dash = StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round, dash: [6, 7])

    var body: some View {
        MapReader { proxy in
            Map(initialPosition: .automatic, interactionModes: [.pan, .zoom]) {
                ForEach([[ends.page.first, ends.start], [ends.end, ends.page.last]], id: \.self) { part in
                    let line = ends.line(part[0], part[1])
                    if line.count > 1 {
                        MapPolyline(coordinates: line).stroke(.black.opacity(0.55), style: StrokeStyle(lineWidth: 6, lineCap: .round, lineJoin: .round))
                        MapPolyline(coordinates: line).stroke(.white, style: Self.dash)
                    }
                }
                MapPolyline(coordinates: ends.line(ends.start, ends.end))
                    .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
            }
            .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
            .onMapCameraChange(frequency: .continuous) { seen = $0.rect }
            .overlay { if seen != nil { ForEach(CropEnds.End.allCases) { dot($0, proxy) } } }
            .coordinateSpace(.named(Self.space))
        }
    }

    @ViewBuilder private func dot(_ which: CropEnds.End, _ proxy: MapProxy) -> some View {
        if let at = ends.place(ends[which]), let p = proxy.convert(at, to: .named(Self.space)) {
            Circle()
                .fill(which.colour)
                .overlay { Circle().strokeBorder(.white, lineWidth: 3) }
                .shadow(radius: 2)
                .frame(width: 24, height: 24)
                .frame(width: 44, height: 44)
                .contentShape(Circle())
                .modifier(AdjustableEnd(which: which, on: "map", ends: ends, move: move))
                .position(p)
                .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .named(Self.space))
                    .onChanged { value in
                        let held = grip ?? CGSize(width: p.x - value.startLocation.x, height: p.y - value.startLocation.y)
                        grip = held
                        drag(which, to: CGPoint(x: value.location.x + held.width, y: value.location.y + held.height), proxy)
                    }
                    .onEnded { _ in grip = nil })
        }
    }

    private func drag(_ which: CropEnds.End, to p: CGPoint, _ proxy: MapProxy) {
        guard let at = proxy.convert(p, from: .named(Self.space)),
              let beside = proxy.convert(CGPoint(x: p.x + 16, y: p.y), from: .named(Self.space)) else { return }
        let reach = MKMapPoint(at).distance(to: MKMapPoint(beside))
        if let s = ends.second(for: which, near: at, reach: reach) { move(which, s) }
    }
}

/// The speed (or heart rate) over the time, with what is cut off shaded and a handle at each end.
private struct CropChart: View {
    var ends: CropEnds
    var values: [Double?]
    var fromZero: Bool
    var move: (CropEnds.End, Double) -> Void
    /// Where the end was when the drag began.
    @State private var from: Double?

    private static let height: CGFloat = 130
    /// Room for a handle at each edge.
    private static let side: CGFloat = 14
    private static let touch: CGFloat = 44

    var body: some View {
        VStack(spacing: 4) {
            GeometryReader { geo in
                let width = max(1, geo.size.width - 2 * Self.side)
                let span = max(1, ends.page.last - ends.page.first)
                let x = { (s: Double) in Self.side + CGFloat((s - ends.page.first) / span) * width }
                ZStack(alignment: .topLeading) {
                    CropLine(t: ends.page.t, values: values, first: ends.page.first, span: span, fromZero: fromZero)
                        .equatable()
                        .padding(.horizontal, Self.side)
                    shade(x(ends.page.first), x(ends.start))
                    shade(x(ends.end), x(ends.page.last))
                    let close = x(ends.end) - x(ends.start) < Self.touch         // side by side: the top half is the start's
                    ForEach(CropEnds.End.allCases) { handle($0, at: x(ends[$0]), half: close, perPoint: span / Double(width)) }
                }
            }
            .frame(height: Self.height)
            HStack {
                Text(ends.clock(ends.page.first).prefix(5))
                Spacer()
                Text(ends.clock(ends.page.last).prefix(5))
            }
            .font(.caption)
            .monospacedDigit()
            .foregroundStyle(.secondary)
        }
    }

    private func shade(_ a: CGFloat, _ b: CGFloat) -> some View {
        Rectangle().fill(Color.secondary.opacity(0.35)).frame(width: max(0, b - a), height: Self.height).offset(x: a).allowsHitTesting(false)
    }

    private func handle(_ which: CropEnds.End, at x: CGFloat, half: Bool, perPoint: Double) -> some View {
        let tall = half ? Self.height / 2 : Self.height
        return ZStack {
            Rectangle().fill(which.colour).frame(width: 2, height: Self.height)
            Circle().fill(which.colour)
                .overlay { Circle().strokeBorder(.white, lineWidth: 3) }
                .shadow(radius: 2)
                .frame(width: 24, height: 24)
                .offset(y: which == .start ? -Self.height / 4 : Self.height / 4)
        }
        .frame(width: Self.touch, height: Self.height)
        .contentShape(Rectangle().size(width: Self.touch, height: tall).offset(y: half && which == .end ? tall : 0))
        .gesture(DragGesture(minimumDistance: 1, coordinateSpace: .global)
            .onChanged { value in
                let began = from ?? ends[which]
                from = began
                move(which, began + Double(value.translation.width) * perPoint)
            }
            .onEnded { _ in from = nil })
        .modifier(AdjustableEnd(which: which, on: "chart", ends: ends, move: move))
        .offset(x: x - Self.touch / 2)
    }
}

/// The chart's line. It stays the same during a drag, thus it is not drawn again.
private struct CropLine: View, Equatable {
    var t: [Double]
    var values: [Double?]
    var first: Double
    var span: Double
    var fromZero: Bool

    var body: some View {
        Canvas { context, size in
            let known = values.compactMap { $0 }
            guard let top = known.max(), let low = known.min() else { return }
            let bottom = fromZero ? 0 : low
            let range = max(top - bottom, 0.1)
            var line = Path()
            var drawing = false
            for (s, value) in zip(t, values) {
                guard let value else { drawing = false; continue }
                let p = CGPoint(x: (s - first) / span * size.width, y: size.height - 2 - (value - bottom) / range * (size.height - 4))
                if drawing { line.addLine(to: p) } else { line.move(to: p) }
                drawing = true
            }
            context.stroke(line, with: .color(.accentColor), style: StrokeStyle(lineWidth: 1.5, lineJoin: .round))
        }
        .accessibilityHidden(true)
    }
}
