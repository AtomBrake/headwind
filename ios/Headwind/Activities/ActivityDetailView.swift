import Charts
import MapKit
import SwiftUI

/// One activity from the server (GET /api/v1/activities/<id>): its map (a Zwift world's for a virtual ride), the numbers that suit its sport, the Commute
/// switch, its charts, the other times on the same route (SameRouteCard) and its photos and videos (PhotosCard, which adds photos, and deletes, orders and captions both).
/// Its findings (FindingCard): what the checks ask about is at the top, and where it is can be picked out on the map and the charts. What was
/// changed can be undone under the charts (ChangesCard). An answer or an undo loads the activity again, so the stats and charts follow.
/// The menu has the crop of its start or end (CropView), and the coach's analysis is last (AnalysisCard).
/// Who it was done with (WithCard): "With Sam", from the tracks on the server, each opening theirs.
/// A friend's is only shown: no Delete, no Commute switch and no findings, as on the web, and their photos (api 23) to look at only.
struct ActivityDetailView: View {
    var item: ActivityItem
    var onDelete: (String) -> Void
    @Environment(Session.self) private var session
    @State private var detail: ActivityDetail?
    @State private var sameRoute: SameRoute?
    @State private var error: AppError?
    @State private var actionError: AppError?
    @State private var confirmDelete = false
    /// The Share sheet, open: links anyone can open to the way this went, and its GPX file.
    @State private var sharing: ShareTarget?
    /// The Crop screen, open.
    @State private var cropping = false
    /// A photo opened from its pin on the map.
    @State private var mapPhoto: ActivityDetail.Photo?
    /// Where a finding is, picked out on the map and the charts.
    @State private var picked: Finding.Place?
    /// The recording kept in place of this one, when a date set in To check showed it to be a copy of another.
    @State private var keptId: String?
    @State private var loads = 0
    /// The place in the recording that a finger on a chart showed last: on each chart and on the map.
    @State private var point = ChartPoint()

    var body: some View {
        Loaded(value: detail, error: error, retry: load) { d in
            ScrollViewReader { scroller in
            ScrollView {
                VStack(spacing: 16) {
                    if !own { FriendNote(detail: d, item: item) }
                    if let people = d.with, !people.isEmpty {                   // who it was done with, under the title on the web
                        WithCard(activityId: id, people: people, sport: d.sport, date: d.date ?? item.date)
                    }
                    ForEach((d.findings ?? []).filter(\.waiting)) { finding in       // a question, at the top as on the web
                        FindingCard(finding: finding, path: path, units: session.units, picked: $picked) { await answered($0) }
                    }
                    if let track = d.track, track.count > 1 {
                        Group {
                            let pinned = (d.photos ?? []).filter { $0.coordinate != nil }
                            if let world = d.zwiftWorld {
                                ZwiftTrackMap(track: track, world: world, photos: pinned, picked: picked?.line ?? [], spot: { point.at.flatMap(d.spot) }) { mapPhoto = $0 }
                            } else {
                                TrackMap(track: track, colour: PersonColour.color(d.trackColour), others: d.with ?? [], photos: pinned, picked: picked?.line ?? [],
                                         spot: { point.at.flatMap(d.spot) }) { mapPhoto = $0 }
                            }
                        }
                            .frame(height: 260)
                            .clipShape(RoundedRectangle(cornerRadius: 16, style: .continuous))
                            .overlay(alignment: .topLeading) { if let picked { PickedLabel(place: picked) { self.picked = nil } } }
                            .id("map")
                    }
                    CardColumns {
                        Card(title: d.label ?? d.sport) {
                            StatsGrid(detail: d, units: session.units)
                            if let route = d.zwiftRoute {
                                Divider()
                                LabeledContent("Zwift route", value: route.text)
                                    .font(.subheadline)
                                    .accessibilityElement(children: .combine)
                                    .accessibilityIdentifier("zwift-route")
                            }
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
                        ForEach(Array(charts(d).enumerated()), id: \.element.title) { i, chart in
                            Card(title: chart.title) {
                                SeriesChart(points: chart.points, tint: chart.tint, units: session.units, decimals: chart.decimals, hint: i == 0, point: point, picked: picked)
                            }
                                .id(i == 0 ? "charts" : chart.title)
                        }
                        if let changes = d.changes {                    // the history, with Undo, under the charts it changed
                            if !changes.isEmpty { ChangesCard(changes: changes, path: path) { await answered($0) } }
                        } else {                                        // a server before api 17: the answered findings, to undo
                            ForEach((d.findings ?? []).filter { !$0.waiting }) { finding in
                                FindingCard(finding: finding, path: path, units: session.units, picked: $picked) { await answered($0) }
                            }
                        }
                        if let efforts = d.segments, !efforts.isEmpty {
                            Card(title: "Segments") {
                                SegmentsList(efforts: efforts, rate: d.segmentRate, units: session.units, server: session.pairing?.server,
                                             inApp: session.info?.hasSegmentScreen == true)
                            }
                        }
                        if let sameRoute {
                            SameRouteCard(route: sameRoute, friend: own ? nil : d.rider ?? item.rider ?? "A friend") { Task { await loadSameRoute() } }
                        }
                        if own || !(d.photos ?? []).isEmpty {
                            PhotosCard(path: path + "/photos",
                                       photos: Binding(get: { detail?.photos ?? [] }, set: { detail?.photos = $0 }), editable: own,
                                       track: d.zwiftWorld == nil && (d.track?.count ?? 0) > 1 ? d.track : nil, span: d.photoSpan)
                        }
                        if let notes = [d.description, d.notes].compactMap({ $0?.isEmpty == false ? $0 : nil }).first {
                            Card(title: "Notes") { Text(notes) }
                        }
                        if own, session.isOn(.coach) {
                            AnalysisCard(path: path, text: d.analysis(coachOn: true), analysing: d.analysing == true) { detail?.kudos = $0 }
                        }
                    }
                }
                .padding(16)
            }
            .background(Color(.systemGroupedBackground))
            .refreshable { await load() }
            .onChange(of: picked) {
                if picked != nil { withAnimation { scroller.scrollTo(hasMap(d) ? "map" : "charts", anchor: .top) } }
            }
            }
        }
        .navigationTitle(detail?.name ?? item.title)
        .navigationBarTitleDisplayMode(.inline)
        .toolbar {
            if own, detail?.canShare == true {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Share", systemImage: "square.and.arrow.up") { sharing = .activity(id) }
                        .accessibilityIdentifier("share-track")
                }
            }
            ToolbarItem(placement: .topBarTrailing) {
                Menu {
                    if let server = session.pairing?.server {
                        Link(destination: server.appending(path: ActivityPath.page(id))) { Label("Open in Safari", systemImage: "safari") }
                    }
                    if own, detail?.canCrop == true {
                        Button("Crop the start or end", systemImage: "scissors") { cropping = true }
                            .accessibilityIdentifier("crop-open")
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
            Text("It goes to Recently deleted on the server for 30 days, and you can restore it from there. A Garmin sync does not bring it back.")
        }
        .alert("There was an error", isPresented: Binding(get: { actionError != nil }, set: { if !$0 { actionError = nil } }),
               presenting: actionError) { _ in
            Button("OK", role: .cancel) {}
        } message: { e in
            Text(e.localizedDescription)
        }
        .sheet(item: $sharing) { ShareTrackSheet(target: $0) }
        .sheet(isPresented: $cropping, onDismiss: { Task { await reload() } }) { CropView(path: path, sport: detail?.sport) }
        .sheet(item: $mapPhoto) { photo in PhotoViewer(photo: photo) }      // to look at: changes are in the Photos card
        .task { await load() }
        .environment(\.photoLoads, loads)
    }

    /// False for a friend's: the list said so, and the detail confirms it.
    private var own: Bool { detail?.own ?? item.isOwn }

    private struct ChartSpec {
        var title: String
        var points: [ActivityDetail.Point]
        var tint: Color
        /// Of the value at the point.
        var decimals = 0
    }

    private func charts(_ d: ActivityDetail) -> [ChartSpec] {
        var out: [ChartSpec] = []
        let units = session.units
        if let e = d.series?.elevation, !e.isEmpty {
            out.append(ChartSpec(title: "Elevation · \(units.metric ? "m" : "ft")",
                                 points: e.map { .init(d: $0.d, v: units.metric ? $0.v : $0.v * 3.28084, i: $0.i) }, tint: .green))
        }
        // For anything but a ride too while it's asked about a speed that can't be right, so there's a chart to see it on
        let doubted = (d.findings ?? []).contains { $0.kind == "looks_wrong" && $0.waiting && $0.show?.isEmpty == false }
        if let s = d.series?.speed, !s.isEmpty, ActivitySport.group(d.sport) == "ride" || doubted {
            out.append(ChartSpec(title: "Speed · \(units.metric ? "km/h" : "mph")",
                                 points: s.map { .init(d: $0.d, v: $0.v * (units.metric ? 3.6 : 2.236936), i: $0.i) }, tint: .blue, decimals: 1))
        }
        if let h = d.series?.heartrate, !h.isEmpty { out.append(ChartSpec(title: "Heart rate · bpm", points: h, tint: .red)) }
        if let w = d.series?.watts, !w.isEmpty { out.append(ChartSpec(title: "Power · W", points: w, tint: .orange)) }
        return out
    }

    /// Where it is in the phone API (/activities/<id>, or /rides/<kind>/<id> on an older server).
    private var path: String { ActivityPath.of(id) }

    private var id: String { keptId ?? item.id }

    private func hasMap(_ d: ActivityDetail) -> Bool { (d.track?.count ?? 0) > 1 }

    /// After an answer or an undo.
    private func answered(_ reply: FindingReply) async {
        picked = nil
        point.at = nil
        if reply.id != id { keptId = reply.id }
        await load()
    }

    /// After the Crop screen, also after Cancel: a crop whose reply was lost is on the server.
    private func reload() async {
        picked = nil
        point.at = nil
        await load()
    }

    private func load() async {
        do throws(AppError) {
            // inputs: this app can give an answer's input that has no default, the date to set (api 13)
            detail = try await session.load(path, query: [URLQueryItem(name: "inputs", value: "1")] + PhotoList.withVideos, as: ActivityDetail.self)
            loads += 1
            error = nil
            Task { await loadSameRoute() }
        } catch {
            self.error = error
        }
    }

    /// After the activity, as the web page does: it can take a moment.
    private func loadSameRoute() async {
        sameRoute = await SameRouteCard.load(id, using: session)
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
                    Text("You see the activity as they recorded it. They make changes there, and the next sync brings them here.")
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
        if let f = d.runningForm {
            if let v = f.strideM { out.append(Item(value: "\(v.formatted(.number.precision(.fractionLength(2)))) m", caption: "Stride length")) }
            if let v = f.contactMs { out.append(Item(value: "\(Units.whole(v)) ms", caption: "Ground contact time")) }
            if let v = f.oscillationCm { out.append(Item(value: "\(v.formatted(.number.precision(.fractionLength(1)))) cm", caption: "Vertical oscillation")) }
        }
        return out
    }

    var body: some View {
        // Not lazy: thirteen at most, and a lazy grid leaves out the ones below the screen, so VoiceOver and the UI tests couldn't find them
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
                        .foregroundStyle(r.elapsedS < e.elapsedS ? .good : r.elapsedS > e.elapsedS ? .red : .secondary)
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
        case "up": Text("↑ " + Units.clock(seconds: trend?.deltaS ?? 0)).foregroundStyle(.good).font(.caption.weight(.semibold)).monospacedDigit()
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
    /// A finding's part of the track (Finding.Place.line), over the rest, with the map moved to it; empty for none.
    var picked: [[Double]] = []
    /// The point that the charts show.
    var spot: () -> [Double]? = { nil }
    var open: (ActivityDetail.Photo) -> Void = { _ in }
    @State private var camera: MapCameraPosition = .automatic

    private var coordinates: [CLLocationCoordinate2D] { Self.coordinates(track) }

    private static func coordinates(_ line: [[Double]]) -> [CLLocationCoordinate2D] {
        line.compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) : nil }
    }

    /// The picked part with room around it, and never closer than about 300 m across.
    private static func around(_ line: [[Double]]) -> MapCameraPosition {
        let points = coordinates(line).map(MKMapPoint.init)
        guard let first = points.first else { return .automatic }
        let box = points.reduce(MKMapRect(origin: first, size: .init())) { $0.union(MKMapRect(origin: $1, size: .init())) }
        let least = 300 * MKMapPointsPerMeterAtLatitude(first.coordinate.latitude)
        let w = max(box.width * 1.5, least), h = max(box.height * 1.5, least)
        return .rect(MKMapRect(x: box.midX - w / 2, y: box.midY - h / 2, width: w, height: h))
    }

    var body: some View {
        let dot = Self.coordinates([spot() ?? []]).first
        Map(position: $camera, interactionModes: [.pan, .zoom]) {
            MapPolyline(coordinates: coordinates)
                .stroke(colour, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
            ForEach(others.filter { ($0.track?.count ?? 0) > 1 }) { w in
                MapPolyline(coordinates: (w.track ?? []).compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) : nil })
                    .stroke(PersonColour.color(w.colour), style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round, dash: [1, 9]))
            }
            if let first = Self.coordinates(picked).first {
                MapPolyline(coordinates: Self.coordinates(picked))
                    .stroke(.background, style: StrokeStyle(lineWidth: 9, lineCap: .round, lineJoin: .round))
                MapPolyline(coordinates: Self.coordinates(picked))
                    .stroke(.purple, style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round))
                Annotation("", coordinate: first, anchor: .center) { PickedDot() }.annotationTitles(.hidden)
            }
            ForEach(photos) { photo in
                if let at = photo.coordinate {
                    Annotation(photo.caption ?? "", coordinate: at, anchor: .center) {
                        PhotoPin(photo: photo).onTapGesture { open(photo) }
                    }
                    .annotationTitles(.hidden)
                }
            }
            if let dot {
                Annotation("", coordinate: dot, anchor: .center) { PointDot() }.annotationTitles(.hidden)
            }
        }
        .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
        .onChange(of: picked) { withAnimation { camera = picked.isEmpty ? .automatic : Self.around(picked) } }
    }
}

/// Where a picked part starts: a single reading has no line to see.
private struct PickedDot: View {
    var body: some View {
        Circle().fill(.purple).frame(width: 13, height: 13).overlay { Circle().strokeBorder(.background, lineWidth: 2) }
    }
}

/// What's picked out, over the map's corner, with a button to clear it.
private struct PickedLabel: View {
    var place: Finding.Place
    var clear: () -> Void

    var body: some View {
        Button(action: clear) {
            Label(place.label, systemImage: "xmark.circle.fill")
                .font(.caption.weight(.medium))
                .lineLimit(1)
                .padding(.horizontal, 10)
                .padding(.vertical, 6)
                .background(.regularMaterial, in: Capsule())
        }
        .buttonStyle(.plain)
        .padding(8)
        .accessibilityLabel("Showing \(place.label). Clear")
        .accessibilityIdentifier("picked-clear")
    }
}

/// A virtual ride over its Zwift world's map alone, as the web's ride page draws it: no real place around it (Watopia is open sea), the map
/// covering the world's box exactly in Web Mercator (Leaflet's imageOverlay), opened fitted to the track and kept to the world. Pinch to zoom,
/// drag to pan, double-tap to fit the track again. A world with no usable box falls back to the plain map.
private struct ZwiftTrackMap: View {
    var track: [[Double]]
    var world: ActivityDetail.ZwiftWorld
    var photos: [ActivityDetail.Photo] = []
    /// A finding's part of the track, as TrackMap's.
    var picked: [[Double]] = []
    var spot: () -> [Double]? = { nil }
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
            TrackMap(track: track, photos: photos, picked: picked, spot: spot, open: open)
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
            let part = picked.compactMap { $0.count >= 2 ? Self.project($0[0], $0[1]) : nil }
            if let first = part.first {
                Path { $0.addLines(part.map(screen)) }
                    .stroke(.background, style: StrokeStyle(lineWidth: 9, lineCap: .round, lineJoin: .round))
                Path { $0.addLines(part.map(screen)) }
                    .stroke(.purple, style: StrokeStyle(lineWidth: 5, lineCap: .round, lineJoin: .round))
                PickedDot().position(screen(first))
            }
            ForEach(photos) { photo in
                if let lat = photo.lat, let lng = photo.lng {
                    PhotoPin(photo: photo)
                        .position(screen(Self.project(lat, lng)))
                        .onTapGesture { open(photo) }
                }
            }
            if let at = spot(), at.count >= 2 { PointDot().position(screen(Self.project(at[0], at[1]))) }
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

/// One figure along the activity. A finger on it sets the point, and each chart of the activity shows its own value there.
private struct SeriesChart: View {
    var points: [ActivityDetail.Point]
    var tint: Color
    var units: Units
    var decimals: Int
    /// Say what a finger does, before the first touch.
    var hint: Bool
    var point: ChartPoint
    /// A finding's part of it, shaded behind the line.
    var picked: Finding.Place?
    /// Where the finger is, along the chart; nil after it leaves. The point stays, so that you can scroll to the other charts and the map.
    @State private var finger: Double?

    var body: some View {
        let now = point.at.flatMap { ChartPlace.on(points, $0) }
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 8) {
                if let now {
                    Text(now.v.formatted(.number.precision(.fractionLength(0...decimals)))).monospacedDigit().foregroundStyle(.primary)
                    if ChartPlace.hasDistance(points) { Text("at \(SegmentStats.distance(metres: now.d, units: units))") }
                } else if point.at != nil {
                    Text("–")
                } else if hint {
                    Text("Drag along a chart to read a point.")
                }
            }
            .font(.caption2)
            .foregroundStyle(.secondary)
            .frame(minHeight: 14)
            .accessibilityElement(children: .combine)
            .accessibilityIdentifier("chart-reading")
            Chart {
                if let picked, let span = ChartSpan.of(picked, in: points) {
                    RectangleMark(xStart: .value("From", span.lowerBound), xEnd: .value("To", span.upperBound))
                        .foregroundStyle(.purple.opacity(0.22))
                }
                // By place, not by distance: standing still, several readings are at the same one
                ForEach(Array(points.enumerated()), id: \.offset) { _, p in
                    AreaMark(x: .value("Distance", p.d), y: .value("Value", p.v))
                        .foregroundStyle(tint.opacity(0.18))
                    LineMark(x: .value("Distance", p.d), y: .value("Value", p.v))
                        .foregroundStyle(tint)
                }
                if let now {
                    RuleMark(x: .value("Distance", now.d)).foregroundStyle(Color.secondary.opacity(0.6))
                    PointMark(x: .value("Distance", now.d), y: .value("Value", now.v)).foregroundStyle(tint)
                }
            }
            .chartXSelection(value: $finger)
            .chartXAxis(.hidden)
            .frame(height: 140)
            .accessibilityIdentifier("activity-chart")
        }
        .onChange(of: finger) {
            if let finger, let k = ChartPlace.nearest(points.map(\.d), to: finger) { point.at = points[k].place }
        }
    }
}

/// The part of a chart to shade for a place, kept inside it.
enum ChartSpan {
    /// At least 1.5% of the chart wide, so that one bad reading is still seen. Nil where the chart doesn't reach.
    static func of(_ place: Finding.Place, in points: [ActivityDetail.Point]) -> ClosedRange<Double>? {
        guard let first = points.first?.d, let last = points.last?.d, last > first, place.fromD <= last, place.toD >= first else { return nil }
        let least = (last - first) * 0.015
        var from = max(first, place.fromD), to = min(last, max(place.toD, place.fromD))
        if to - from < least {
            let middle = min(max((from + to) / 2, first + least / 2), last - least / 2)
            from = middle - least / 2
            to = middle + least / 2
        }
        return from...to
    }
}
