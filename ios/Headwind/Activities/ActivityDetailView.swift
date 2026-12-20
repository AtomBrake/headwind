import Charts
import MapKit
import SwiftUI

/// One activity from the server (GET /api/v1/activities/<id>): its map (a Zwift world's for a virtual ride), the numbers that suit its sport, the Commute
/// switch, its charts, the other times on the same route (SameRouteCard) and its photos (PhotosCard, which adds, deletes, orders and captions them).
/// Its findings (FindingCard): a climb that looks wrong against the map is asked about at the top, and one fixed from the map can be undone
/// under the charts; an answer loads the activity again, so the stats and charts follow.
/// Who it was done with (WithCard): "With Sam", from the tracks on the server, each opening theirs.
/// A friend's is only shown: no Delete, no Commute switch, no findings and no photo editing, as on the web.
struct ActivityDetailView: View {
    var item: ActivityItem
    var onDelete: (String) -> Void
    @Environment(Session.self) private var session
    @State private var detail: ActivityDetail?
    @State private var sameRoute: SameRoute?
    @State private var error: AppError?
    @State private var actionError: AppError?
    @State private var confirmDelete = false
    /// A photo opened from its pin on the map.
    @State private var mapPhoto: ActivityDetail.Photo?

    var body: some View {
        Loaded(value: detail, error: error, retry: load) { d in
            ScrollView {
                VStack(spacing: 16) {
                    if !own { FriendNote(detail: d, item: item) }
                    if let people = d.with, !people.isEmpty {                   // who it was done with, under the title on the web
                        WithCard(activityId: item.id, people: people, sport: d.sport, date: d.date ?? item.date)
                    }
                    ForEach((d.findings ?? []).filter(\.waiting)) { finding in       // a question, at the top as on the web
                        FindingCard(finding: finding, path: path, units: session.units) { _ in await load() }
                    }
                    if let track = d.track, track.count > 1 {
                        Group {
                            let pinned = (d.photos ?? []).filter { $0.coordinate != nil }
                            if let world = d.zwiftWorld {
                                ZwiftTrackMap(track: track, world: world, photos: pinned) { mapPhoto = $0 }
                            } else {
                                TrackMap(track: track, colour: PersonColour.color(d.trackColour), others: d.with ?? [], photos: pinned) { mapPhoto = $0 }
                            }
                        }
                            .frame(height: 260)
                            .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                    }
                    CardColumns {
                        Card(title: d.label ?? d.sport) {
                            StatsGrid(detail: d, units: session.units)
                            if own {
                                Divider()
                                Toggle("Commute", isOn: Binding(get: { detail?.commute ?? false }, set: { on in Task { await setCommute(on) } }))
                                    .font(.subheadline)
                                    .accessibilityIdentifier("commute-toggle")
                            }
                        }
                        if let w = d.weather, w.summary != nil || w.tempC != nil {
                            Card(title: "Weather") {
                                Text([w.summary, w.tempC.map { session.units.metric ? "\(Units.whole($0)) °C" : "\(Units.whole($0 * 9 / 5 + 32)) °F" },
                                      w.windKph.map { session.units.metric ? "wind \(Units.whole($0)) km/h" : "wind \(Units.whole($0 / 1.609)) mph" }]
                                    .compactMap { $0 }.joined(separator: " · "))
                            }
                        }
                        ForEach(charts(d), id: \.title) { chart in
                            Card(title: chart.title) { SeriesChart(points: chart.points, tint: chart.tint) }
                        }
                        ForEach((d.findings ?? []).filter { !$0.waiting }) { finding in   // answered, to undo: under the charts it changed
                            FindingCard(finding: finding, path: path, units: session.units) { _ in await load() }
                        }
                        if let efforts = d.segments, !efforts.isEmpty {
                            Card(title: "Segments") {
                                SegmentsList(efforts: efforts, rate: d.segmentRate, units: session.units, server: session.pairing?.server,
                                             inApp: session.info?.hasSegmentScreen == true)
                            }
                        }
                        if let sameRoute {
                            SameRouteCard(route: sameRoute) { Task { await loadSameRoute() } }
                        }
                        if own || !(d.photos ?? []).isEmpty {
                            PhotosCard(path: path + "/photos",
                                       photos: Binding(get: { detail?.photos ?? [] }, set: { detail?.photos = $0 }), editable: own,
                                       track: d.zwiftWorld == nil && (d.track?.count ?? 0) > 1 ? d.track : nil)
                        }
                        if let notes = [d.description, d.notes].compactMap({ $0?.isEmpty == false ? $0 : nil }).first {
                            Card(title: "Notes") { Text(notes) }
                        }
                    }
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .refreshable { await load() }
        }
        .navigationTitle(detail?.name ?? item.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if let server = session.pairing?.server {
                        Link(destination: server.appending(path: ActivityPath.page(item.id))) { Label("Open in Safari", systemImage: "safari") }
                    }
                    if own {
                        Button("Delete", systemImage: "trash", role: .destructive) { confirmDelete = true }
                    }
                } label: {
                    Label("More", systemImage: "ellipsis.circle")
                }
            }
        }
        .safeAreaInset(edge: .top) {
            Text(ActivityDates.long(detail?.date ?? item.date) + (detail?.city.map { " · \($0)" } ?? ""))
                .font(.caption)
                .foregroundStyle(.secondary)
                .frame(maxWidth: .infinity)
                .padding(.vertical, 4)
                .background(.bar)
        }
        .confirmationDialog("Delete this activity from Headwind?", isPresented: $confirmDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { Task { await deleteActivity() } }
        } message: {
            Text("It's removed from the server for good, and a Garmin sync won't bring it back.")
        }
        .alert("Something went wrong", isPresented: Binding(get: { actionError != nil }, set: { if !$0 { actionError = nil } }),
               presenting: actionError) { _ in
            Button("OK", role: .cancel) {}
        } message: { e in
            Text(e.localizedDescription)
        }
        .sheet(item: $mapPhoto) { photo in PhotoViewer(photo: photo) }      // to look at: changes are in the Photos card
        .task { await load() }
    }

    /// False for a friend's: the list said so, and the detail confirms it.
    private var own: Bool { detail?.own ?? item.isOwn }

    private struct ChartSpec {
        var title: String
        var points: [ActivityDetail.Point]
        var tint: Color
    }

    private func charts(_ d: ActivityDetail) -> [ChartSpec] {
        var out: [ChartSpec] = []
        let units = session.units
        if let e = d.series?.elevation, !e.isEmpty {
            out.append(ChartSpec(title: "Elevation · \(units.metric ? "m" : "ft")",
                                 points: e.map { .init(d: $0.d, v: units.metric ? $0.v : $0.v * 3.28084) }, tint: .green))
        }
        if let s = d.series?.speed, !s.isEmpty, ActivitySport.group(d.sport) == "ride" {
            out.append(ChartSpec(title: "Speed · \(units.metric ? "km/h" : "mph")",
                                 points: s.map { .init(d: $0.d, v: $0.v * (units.metric ? 3.6 : 2.236936)) }, tint: .blue))
        }
        if let h = d.series?.heartrate, !h.isEmpty { out.append(ChartSpec(title: "Heart rate · bpm", points: h, tint: .red)) }
        if let w = d.series?.watts, !w.isEmpty { out.append(ChartSpec(title: "Power · W", points: w, tint: .orange)) }
        return out
    }

    /// Where it is in the phone API (/activities/<id>, or /rides/<kind>/<id> on an older server).
    private var path: String { ActivityPath.of(item.id) }

    private func load() async {
        do throws(AppError) {
            detail = try await session.load(path, as: ActivityDetail.self)
            error = nil
            Task { await loadSameRoute() }
        } catch {
            self.error = error
        }
    }

    /// After the activity, as the web page does: it can take a moment.
    private func loadSameRoute() async {
        sameRoute = await SameRouteCard.load(item.id, using: session)
    }

    /// Tick or untick Commute (POST .../commute), shown at once and put back if the server refuses. The server may then pick the bike or kit
    /// again, as the web does for one it gave automatically.
    private func setCommute(_ on: Bool) async {
        let before = detail?.commute
        detail?.commute = on
        do throws(AppError) {
            _ = try await session.call { client async throws(AppError) in
                try await client.post(path + "/commute", json: ["commute": on], as: Ignored.self)
            }
        } catch {
            detail?.commute = before
            actionError = error
        }
    }

    private func deleteActivity() async {
        do throws(AppError) {
            _ = try await session.call { client async throws(AppError) in
                try await client.delete(path, as: Ignored.self)
            }
            onDelete(item.id)
        } catch {
            actionError = error
        }
    }
}

/// "Sam's ride, synced from their instance on …", as the web's activity page says it.
private struct FriendNote: View {
    var detail: ActivityDetail
    var item: ActivityItem

    var body: some View {
        let whose = detail.rider ?? item.rider ?? "A friend"
        let what = ActivitySport.group(detail.sport) == "ride" ? "ride" : "activity"
        let when = ActivityDates.synced(detail.synced)
        Card(title: nil) {
            Label {
                VStack(alignment: .leading, spacing: 4) {
                    Text("\(whose)'s \(what), synced from their instance\(when.isEmpty ? "" : " on \(when)").").font(.subheadline)
                    Text("It's shown as they recorded it: changes are made there and arrive with the next sync.")
                        .font(.caption)
                        .foregroundStyle(.secondary)
                }
            } icon: {
                Image(systemName: "person.2").foregroundStyle(Color.accentColor)
            }
        }
    }
}

/// The numbers that suit the sport: distance and speed or pace where there's a distance, climbing on land, power where there was a meter.
private struct StatsGrid: View {
    var detail: ActivityDetail
    var units: Units

    private struct Item: Identifiable {
        var value: String
        var caption: String
        var id: String { caption }
    }

    private var items: [Item] {
        let d = detail
        let sport = Sport(rawValue: d.sport ?? "")
        let group = ActivitySport.group(d.sport)
        var out: [Item] = []
        if let m = d.distanceM, m > 0 {
            out.append(Item(value: sport.map { units.distance(metres: m, sport: $0) } ?? units.distance(metres: m), caption: "Distance"))
        }
        if let t = d.movingS, t > 0 { out.append(Item(value: Units.duration(seconds: t), caption: "Moving time")) }
        if let v = d.avgSpeedMps, v > 0, let m = d.distanceM, m > 0 {
            let style = group == "foot" ? "pace" : group == "swim" ? "swim" : "speed"
            if let rate = units.rate(metresPerSecond: v, style: style) { out.append(Item(value: rate, caption: style == "speed" ? "Avg speed" : "Avg pace")) }
        }
        if (group == "ride" || group == "foot"), let e = d.elevM, e > 0 { out.append(Item(value: units.elevation(metres: e), caption: "Climbing")) }
        if let hr = d.avgHr, hr > 0 { out.append(Item(value: "\(Units.whole(hr)) bpm", caption: "Avg heart rate")) }
        if let w = d.avgWatts, w > 0 { out.append(Item(value: "\(Units.whole(w)) W", caption: "Avg power")) }
        if let c = d.cadence, c > 0 { out.append(Item(value: "\(Units.whole(c)) rpm", caption: "Cadence")) }
        if let k = d.calories, k > 0 { out.append(Item(value: Units.whole(k), caption: "Calories")) }
        if let s = d.steps, s > 0 { out.append(Item(value: Units.whole(s), caption: "Steps")) }
        return out
    }

    var body: some View {
        // Not lazy: ten at most, and a lazy grid leaves out the ones below the screen, so VoiceOver and the UI tests couldn't find them
        let all = items
        Grid(alignment: .leading, horizontalSpacing: 8, verticalSpacing: 14) {
            ForEach(Array(stride(from: 0, to: all.count, by: 2)), id: \.self) { i in
                GridRow {
                    ForEach(all[i..<min(i + 2, all.count)]) { item in
                        Stat(value: item.value, caption: item.caption)
                            .accessibilityElement(children: .combine)
                            .accessibilityIdentifier("stat-\(item.caption)")      // "255 m, Climbing", for the UI tests
                    }
                }
            }
        }
    }
}

/// The web page's segment table: each effort in the order done, its lap when done more than once, PR, its speed or pace, and its change since the
/// effort before; under it the other riders' fastest that day. A row pushes the segment's screen (SegmentView), so Back comes back here; from a
/// server before GET /api/v1/segments/<id> it opens the segment's web page instead.
private struct SegmentsList: View {
    var efforts: [ActivityDetail.SegmentEffort]
    var rate: String?
    var units: Units
    var server: URL?
    var inApp: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 0) {
            ForEach(Array(efforts.enumerated()), id: \.element.id) { i, e in
                if i > 0 { Divider().padding(.vertical, 10) }
                if inApp {
                    NavigationLink { SegmentView(id: e.segmentId, name: e.name) } label: { row(e) }
                        .buttonStyle(.plain)
                        .accessibilityIdentifier("segment-row")
                } else if let server {
                    Link(destination: server.appending(path: "segments/\(e.segmentId)")) { row(e) }
                        .buttonStyle(.plain)
                } else {
                    row(e)
                }
            }
        }
    }

    private func row(_ e: ActivityDetail.SegmentEffort) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Text(e.name).font(.subheadline.weight(.medium)).lineLimit(2)
                if let lap = e.lap { Text("lap \(lap)").font(.caption).foregroundStyle(.secondary) }
                if e.pr == true { PRBadge() }
                Spacer(minLength: 8)
                Text((e.approx == true ? "≈ " : "") + Units.clock(seconds: e.elapsedS))
                    .font(.subheadline.weight(.semibold))
                    .monospacedDigit()
                    .foregroundStyle(e.pr == true ? Color.accentColor : .primary)
            }
            HStack(spacing: 8) {
                Text(details(e)).font(.caption).foregroundStyle(.secondary)
                Spacer(minLength: 8)
                TrendLabel(trend: e.trend)
            }
            ForEach(Array((e.rivals ?? []).enumerated()), id: \.offset) { _, r in
                HStack(spacing: 6) {
                    Image(systemName: "person.fill").font(.caption2).foregroundStyle(.secondary)
                    Text(r.name).font(.caption)
                    if r.pr == true { PRBadge() }
                    Spacer(minLength: 8)
                    // As on the web: green when they were faster than this effort, red when slower
                    Text(Units.clock(seconds: r.elapsedS))
                        .font(.caption.weight(.semibold))
                        .monospacedDigit()
                        .foregroundStyle(r.elapsedS < e.elapsedS ? .green : r.elapsedS > e.elapsedS ? .red : .secondary)
                    TrendLabel(trend: r.trend)
                }
            }
        }
        .contentShape(Rectangle())
    }

    /// "18.4 km/h · 1.2 km"
    private func details(_ e: ActivityDetail.SegmentEffort) -> String {
        [e.avgSpeedMps.flatMap { $0 > 0 ? units.rate(metresPerSecond: $0, style: rate) : nil },
         e.distanceM.flatMap { $0 > 0 ? units.distance(metres: $0) : nil }]
            .compactMap { $0 }.joined(separator: " · ")
    }
}

/// ↑ 0:10 in green when faster than the effort before, ↓ in red when slower, a dash when the same or there's none.
private struct TrendLabel: View {
    var trend: ActivityDetail.Trend?

    var body: some View {
        switch trend?.dir {
        case "up": Text("↑ " + Units.clock(seconds: trend?.deltaS ?? 0)).foregroundStyle(.green).font(.caption.weight(.semibold)).monospacedDigit()
        case "down": Text("↓ " + Units.clock(seconds: trend?.deltaS ?? 0)).foregroundStyle(.red).font(.caption.weight(.semibold)).monospacedDigit()
        default: Text("—").foregroundStyle(.secondary).font(.caption)
        }
    }
}

struct PRBadge: View {
    var body: some View {
        Text("PR")
            .font(.caption2.weight(.bold))
            .foregroundStyle(.white)
            .padding(.horizontal, 5)
            .padding(.vertical, 1)
            .background(Color.accentColor, in: RoundedRectangle(cornerRadius: 4, style: .continuous))
    }
}

private struct TrackMap: View {
    var track: [[Double]]
    /// Its athlete's colour (PersonColour): the accent for the phone's own.
    var colour: Color = .accentColor
    /// Who it was done with: each one's track as beads in their colour over this one, which shows through where they were together.
    var others: [ActivityDetail.Companion] = []
    /// The photos placed on the map (services/photos.place), each a pin of its thumbnail that opens it.
    var photos: [ActivityDetail.Photo] = []
    var open: (ActivityDetail.Photo) -> Void = { _ in }

    private var coordinates: [CLLocationCoordinate2D] {
        track.compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) : nil }
    }

    var body: some View {
        Map(initialPosition: .automatic, interactionModes: [.pan, .zoom]) {
            MapPolyline(coordinates: coordinates)
                .stroke(colour, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
            ForEach(others.filter { ($0.track?.count ?? 0) > 1 }) { w in
                MapPolyline(coordinates: (w.track ?? []).compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) : nil })
                    .stroke(PersonColour.color(w.colour), style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round, dash: [1, 9]))
            }
            ForEach(photos) { photo in
                if let at = photo.coordinate {
                    Annotation(photo.caption ?? "", coordinate: at, anchor: .center) {
                        PhotoPin(photo: photo).onTapGesture { open(photo) }
                    }
                    .annotationTitles(.hidden)
                }
            }
        }
        .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
    }
}

/// A virtual ride over its Zwift world's map alone, as the web's ride page draws it: no real place around it (Watopia is open sea), the map
/// covering the world's box exactly in Web Mercator (Leaflet's imageOverlay), opened fitted to the track and kept to the world. Pinch to zoom,
/// drag to pan, double-tap to fit the track again. A world with no usable box falls back to the plain map.
private struct ZwiftTrackMap: View {
    var track: [[Double]]
    var world: ActivityDetail.ZwiftWorld
    var photos: [ActivityDetail.Photo] = []
    var open: (ActivityDetail.Photo) -> Void = { _ in }
    @State private var zoom: CGFloat = 1
    @State private var center: CGPoint?          // in projected degrees; nil is the track's middle
    @GestureState private var pinch: CGFloat = 1
    @GestureState private var drag: CGSize = .zero

    private static let inset: CGFloat = 20
    private static let maxZoom: CGFloat = 8

    /// Web Mercator in degrees, y growing southwards as the screen's does.
    private static func project(_ lat: Double, _ lng: Double) -> CGPoint {
        CGPoint(x: lng, y: -log(tan(.pi / 4 + lat * .pi / 360)) * 180 / .pi)
    }

    private var worldRect: CGRect? {
        guard world.bounds.count == 2, world.bounds.allSatisfy({ $0.count == 2 }) else { return nil }
        let sw = Self.project(world.bounds[0][0], world.bounds[0][1]), ne = Self.project(world.bounds[1][0], world.bounds[1][1])
        let rect = CGRect(x: sw.x, y: ne.y, width: ne.x - sw.x, height: sw.y - ne.y)
        return rect.width > 0 && rect.height > 0 ? rect : nil
    }

    var body: some View {
        if let worldRect {
            GeometryReader { geo in map(size: geo.size, worldRect: worldRect) }
        } else {
            TrackMap(track: track, photos: photos, open: open)
        }
    }

    private func map(size: CGSize, worldRect: CGRect) -> some View {
        let points = track.compactMap { $0.count >= 2 ? Self.project($0[0], $0[1]) : nil }
        let xs = points.map(\.x), ys = points.map(\.y)
        let trackRect = CGRect(x: xs.min() ?? worldRect.minX, y: ys.min() ?? worldRect.minY,
                               width: max((xs.max() ?? worldRect.maxX) - (xs.min() ?? worldRect.minX), 0.002),
                               height: max((ys.max() ?? worldRect.maxY) - (ys.min() ?? worldRect.minY), 0.002))
        let fitTrack = min((size.width - 2 * Self.inset) / trackRect.width, (size.height - 2 * Self.inset) / trackRect.height)
        let fitWorld = min(size.width / worldRect.width, size.height / worldRect.height)
        let minZoom = min(1, fitWorld / fitTrack)
        func clampZoom(_ z: CGFloat) -> CGFloat { min(max(z, minZoom), Self.maxZoom) }
        func clampCenter(_ c: CGPoint) -> CGPoint {
            CGPoint(x: min(max(c.x, worldRect.minX), worldRect.maxX), y: min(max(c.y, worldRect.minY), worldRect.maxY))
        }
        let scale = fitTrack * clampZoom(zoom * pinch)
        let start = center ?? CGPoint(x: trackRect.midX, y: trackRect.midY)
        func dragged(_ by: CGSize) -> CGPoint { clampCenter(CGPoint(x: start.x - by.width / scale, y: start.y - by.height / scale)) }
        let middle = dragged(drag)
        func screen(_ p: CGPoint) -> CGPoint {
            CGPoint(x: size.width / 2 + (p.x - middle.x) * scale, y: size.height / 2 + (p.y - middle.y) * scale)
        }

        return ZStack {
            Color(.secondarySystemBackground)
            AuthedImage(path: world.url, contentMode: nil, maxPixels: 3072)
                .frame(width: worldRect.width * scale, height: worldRect.height * scale)
                .position(screen(CGPoint(x: worldRect.midX, y: worldRect.midY)))
            Path { $0.addLines(points.map(screen)) }
                .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
            ForEach(photos) { photo in
                if let lat = photo.lat, let lng = photo.lng {
                    PhotoPin(photo: photo)
                        .position(screen(Self.project(lat, lng)))
                        .onTapGesture { open(photo) }
                }
            }
        }
        .frame(width: size.width, height: size.height)
        .clipped()
        .contentShape(Rectangle())
        .gesture(SimultaneousGesture(
            MagnifyGesture()
                .updating($pinch) { value, state, _ in state = value.magnification }
                .onEnded { value in zoom = clampZoom(zoom * value.magnification) },
            DragGesture()
                .updating($drag) { value, state, _ in state = value.translation }
                .onEnded { value in center = dragged(value.translation) }
        ))
        .onTapGesture(count: 2) {
            zoom = 1
            center = nil
        }
        .overlay(alignment: .bottomTrailing) {
            Text([world.name, world.credit].compactMap { $0 }.joined(separator: " · "))
                .font(.caption2)
                .padding(.horizontal, 6)
                .padding(.vertical, 2)
                .background(.thinMaterial, in: Capsule())
                .padding(6)
        }
    }
}

private struct SeriesChart: View {
    var points: [ActivityDetail.Point]
    var tint: Color

    var body: some View {
        Chart(points) { p in
            AreaMark(x: .value("Distance", p.d), y: .value("Value", p.v))
                .foregroundStyle(tint.opacity(0.18))
            LineMark(x: .value("Distance", p.d), y: .value("Value", p.v))
                .foregroundStyle(tint)
        }
        .chartXAxis(.hidden)
        .frame(height: 140)
    }
}
