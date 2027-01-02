import MapKit
import PhotosUI
import SwiftUI
import UniformTypeIdentifiers

extension ActivityDetail.Photo {
    /// Where it's pinned on the activity's map, or nil for nowhere.
    var coordinate: CLLocationCoordinate2D? {
        guard let lat, let lng else { return nil }
        return CLLocationCoordinate2D(latitude: lat, longitude: lng)
    }
}

/// A photo's pin on an activity's map: its thumbnail in a white ring, as the web's .map-photo, with a ▶ over a video's; the ▶ alone for one with no thumbnail. A friend's
/// photo that isn't available now has none.
struct PhotoPin: View {
    var photo: ActivityDetail.Photo
    var size: CGFloat = 34
    @State private var missing = false

    var body: some View {
        Group {
            if let thumb = photo.thumbUrl {
                AuthedImage(path: thumb, friend: photo.isFriends) { missing = photo.isFriends && !$0 }
            } else {
                Image(systemName: "play.fill")
                    .font(.system(size: size * 0.45))
                    .foregroundStyle(.white)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                    .background(Color.accentColor)
            }
        }
            .frame(width: size, height: size)
            .overlay {
                if photo.isVideo, photo.thumbUrl != nil {
                    Image(systemName: "play.circle.fill")
                        .font(.system(size: size * 0.6))
                        .symbolRenderingMode(.palette)
                        .foregroundStyle(.white, .black.opacity(0.5))
                }
            }
            .clipShape(Circle())
            .overlay(Circle().stroke(.white, lineWidth: 2))
            .shadow(radius: 2)
            .accessibilityLabel(photo.spoken)
            .accessibilityAddTraits(.isButton)
            .opacity(missing ? 0 : 1)               // still there, to come back when a refresh finds it
            .allowsHitTesting(!missing)
            .accessibilityHidden(missing)
    }
}

/// The server's reply to every photo change (add, delete, order, caption): the activity's photos as they now are, and its videos when asked for.
struct PhotoList: Decodable, Sendable {
    /// Asks for the videos among the photos (api 21); an older server ignores it.
    static let withVideos = [URLQueryItem(name: "videos", value: "1")]

    var photos: [ActivityDetail.Photo]
}

/// One picture on its way to the server: a tile in the grid until it's there. A failed one stays, to be tried again or removed.
private struct PhotoUpload: Identifiable {
    enum State: Equatable { case preparing, waiting, sending, failed(String) }

    let id = UUID()
    var item: PhotosPickerItem?
    /// One that the app offered (SuggestedPhotosView), in place of `item`.
    var suggested: SuggestedPhoto?
    var jpeg: Data?
    var preview: UIImage?
    var state: State = .preparing
    /// The one that has the activity: the photo goes to no other.
    var server: URL?
    /// The server's client_id, the same on every try, so a retry after a dropped reply isn't added twice.
    var clientID: String
}

/// An activity's photos (POST/DELETE/PATCH /api/v1/activities/<id>/photos…). Added from the library (PhotosPicker, no permission needed) or the
/// camera, each with a tile of its own while it uploads, one at a time in the order picked. A video goes up in the background (VideoUploads). Select mode deletes several at once and drags to
/// reorder; the first photo is the activity's cover. Photos on the phone from the time of the activity are offered (PhotoSuggestions), if that is on. A caption is set on the full-screen photo. Videos are among them, each a frame with a ▶
/// that plays in the viewer, and are captioned, ordered, placed and deleted the same.
struct PhotosCard: View {
    /// e.g. "activities/123/photos"
    var path: String
    @Binding var photos: [ActivityDetail.Photo]
    /// False on a friend's activity: the photos are only looked at, with nothing to add, order, caption or delete.
    var editable = true
    /// The activity's track, to place a photo on by hand (PlacePhotoSheet); nil for none (no track, or a Zwift world's).
    var track: [[Double]]?
    /// The time of the activity, to find the photos on the phone from it; nil for none to offer.
    var span: ActivityDetail.PhotoSpan?
    @Environment(Session.self) private var session
    @Environment(VideoUploads.self) private var videoUploads
    @Environment(PhotoSuggestions.self) private var suggestions
    @Environment(\.scenePhase) private var phase
    /// What the library has from `span`.
    @State private var onPhone: [SuggestedPhoto] = []
    /// Videos being read from the library, which can take a while: not offered meanwhile.
    @State private var reading: Set<String> = []
    @State private var uploads: [PhotoUpload] = []
    @State private var sending = false
    @State private var picked: [PhotosPickerItem] = []
    @State private var camera = false
    @State private var selecting = false
    @State private var selected: Set<Int> = []
    @State private var toDelete: [ActivityDetail.Photo] = []
    @State private var dragging: ActivityDetail.Photo?
    /// The order before this drag, to compare with once it ends and to put back if the server refuses.
    @State private var orderBefore: [ActivityDetail.Photo]?
    @State private var viewing: ActivityDetail.Photo?
    @State private var captioning: ActivityDetail.Photo?
    @State private var captionText = ""
    @State private var placing: ActivityDetail.Photo?
    @State private var placeNext: ActivityDetail.Photo?
    @State private var error: AppError?
    /// A friend's photos that aren't available now: nothing to open.
    @State private var missing: Set<Int> = []

    private var activity: String { path.hasSuffix("/photos") ? String(path.dropLast(7)) : path }
    /// Those on their way to this activity.
    private var videos: [WaitingVideo] { editable ? videoUploads.of(activity) : [] }
    /// The photos on the phone to offer: not those that are on the activity, or on their way.
    private var suggested: [SuggestedPhoto] {
        guard editable, suggestions.offers(for: activity) else { return [] }
        let going = Set(uploads.compactMap { $0.suggested?.id ?? $0.item?.itemIdentifier }).union(reading)
        return PhotoSuggestions.missing(onPhone, have: photos.compactMap(\.takenMs) + videos.compactMap(\.place.takenMs)).filter { !going.contains($0.id) }
    }
    private var canAddVideos: Bool { session.info?.canAddVideos == true }

    private let columns = [GridItem(.adaptive(minimum: 90), spacing: 6)]

    var body: some View {
        Card(title: photos.contains(where: \.isVideo) ? "Photos and videos" : "Photos") {
            if photos.isEmpty && uploads.isEmpty && videos.isEmpty {
                Text(editable ? "No photos yet." : "No photos.").foregroundStyle(.secondary)
            }
            grid
            if !reading.isEmpty { ProgressView("Reading from your photos…").font(.caption) }
            if editable {
                if !selecting, !suggested.isEmpty {
                    SuggestedPhotosView(photos: suggested, add: add) { suggestions.dismiss(activity) }
                }
                if selecting { selectBar } else { addBar }
            }
        }
        .onChange(of: picked) { _, items in
            guard !items.isEmpty else { return }
            picked = []
            add(items)
        }
        .task(id: Looked(span: span, active: editable && suggestions.active, front: phase == .active)) {
            guard phase == .active else { return }              // a photo taken meanwhile shows when the app is back in front
            guard let span, editable, suggestions.active else {
                onPhone = []
                return
            }
            onPhone = await PhotoSuggestions.library(span)
        }
        .onChange(of: videoUploads.arrived) { _, new in
            if let new, new.activity == activity { photos = new.photos }
        }
        .fullScreenCover(isPresented: $camera) {
            CameraPicker { image in
                camera = false
                if let image { add(image) }
            }
            .ignoresSafeArea()
        }
        .sheet(item: $viewing, onDismiss: {
            if let next = placeNext {
                placeNext = nil
                placing = next
            }
        }) { photo in
            viewer(photo)
        }
        .sheet(item: $placing) { photo in
            if let track {
                PlacePhotoSheet(track: track, photo: photo, others: photos.filter { $0.id != photo.id }) { place in savePlace(photo, place) }
            }
        }
        .modifier(CaptionEditor(captioning: captionHere(viewer: false), text: $captionText, save: saveCaption))
        .confirmationDialog(deleteTitle, isPresented: confirmingDelete, titleVisibility: .visible) {
            Button("Delete", role: .destructive) { deleteConfirmed() }
        } message: {
            Text(toDelete.count == 1 ? "This removes it from the server. You cannot undo this." : "This removes them from the server. You cannot undo this.")
        }
        .alert("There was an error", isPresented: showingError, presenting: error) { _ in
            Button("OK", role: .cancel) {}
        } message: { e in
            Text(e.localizedDescription)
        }
    }

    private func viewer(_ photo: ActivityDetail.Photo) -> some View {
        let current: ActivityDetail.Photo = photos.first { $0.id == photo.id } ?? photo
        var caption: ((ActivityDetail.Photo) -> Void)?, delete: ((ActivityDetail.Photo) -> Void)?, place: ((ActivityDetail.Photo) -> Void)?
        if editable { caption = editCaption; delete = deleteFromViewer }
        if editable && track != nil { place = placeFromViewer }
        return PhotoViewer(photo: current, caption: caption, delete: delete, place: place)
            .modifier(CaptionEditor(captioning: captionHere(viewer: true), text: $captionText, save: saveCaption))
    }

    /// The caption alert shows over the full-screen photo when that's open, otherwise over the card: never both.
    private func captionHere(viewer: Bool) -> Binding<ActivityDetail.Photo?> {
        (viewing != nil) == viewer ? $captioning : .constant(nil)
    }

    private var deleteTitle: String { toDelete.count == 1 ? "Delete this \(toDelete[0].noun)?" : "Delete \(toDelete.count) \(ActivityDetail.Photo.nouns(toDelete))?" }
    private var confirmingDelete: Binding<Bool> { Binding(get: { !toDelete.isEmpty }, set: { if !$0 { toDelete = [] } }) }
    private var showingError: Binding<Bool> { Binding(get: { error != nil }, set: { if !$0 { error = nil } }) }

    private func editCaption(_ photo: ActivityDetail.Photo) {
        captionText = photo.caption ?? ""
        captioning = photo
    }

    /// The viewer goes first and the map opens once it's down (its sheet's onDismiss): two sheets can't be up at once.
    private func placeFromViewer(_ photo: ActivityDetail.Photo) {
        placeNext = photo
        viewing = nil
    }

    private func deleteFromViewer(_ photo: ActivityDetail.Photo) {
        viewing = nil
        Task { await delete([photo]) }
    }

    private func deleteConfirmed() {
        let these = toDelete
        Task { await delete(these) }
    }

    private var grid: some View {
        LazyVGrid(columns: columns, spacing: 6) {
            ForEach(photos) { photo in
                tile(photo)
            }
            ForEach(uploads) { upload in
                UploadTile(noun: "Photo", preview: upload.preview, state: upload.state, retry: { retry(upload) }) { uploads.removeAll { $0.id == upload.id } }
            }
            ForEach(videos) { video in
                VideoUploadTile(video: video)
            }
        }
        .onDrop(of: [.text], delegate: ReorderDrop(target: nil, photos: $photos, dragging: $dragging, commit: commitOrder))
    }

    @ViewBuilder
    private var selectBar: some View {
        Text("Tap \(ActivityDetail.Photo.nouns(photos)) to select them. To move one, hold it and drag it. The first one is the cover.")
            .font(.caption)
            .foregroundStyle(.secondary)
        HStack {
            Button(selected.isEmpty ? "Delete" : "Delete (\(selected.count))", systemImage: "trash", role: .destructive) {
                toDelete = photos.filter { selected.contains($0.id) }
            }
            .disabled(selected.isEmpty)
            Spacer()
            Button("Done") { endSelecting() }.bold()
        }
    }

    private var addBar: some View {
        HStack(spacing: 20) {
            PhotosPicker(selection: $picked, maxSelectionCount: 10, matching: canAddVideos ? .any(of: [.images, .videos]) : .images,
                         preferredItemEncoding: canAddVideos ? .current : .automatic, photoLibrary: .shared()) { [canAddVideos] in
                Label(canAddVideos ? "Add photos or videos" : "Add photos", systemImage: "photo.badge.plus")
            }
            if CameraPicker.isAvailable {
                Button { camera = true } label: { Label("Camera", systemImage: "camera") }
            }
            Spacer()
            if !photos.isEmpty {
                Button("Select") { selecting = true }
                    .disabled(!uploads.isEmpty || videos.contains { $0.state == .sending })     // an order sent mid-upload would miss the new one and be refused
            }
        }
    }

    @ViewBuilder
    private func tile(_ photo: ActivityDetail.Photo) -> some View {
        let thumb = PhotoThumb(photo: photo, missing: missing.contains(photo.id)) { shown in
            if shown || !photo.isFriends { missing.remove(photo.id) } else { missing.insert(photo.id) }
        }
        if selecting {
            let on = selected.contains(photo.id)
            Button {
                if on { selected.remove(photo.id) } else { selected.insert(photo.id) }
            } label: {
                thumb
                    .opacity(dragging?.id == photo.id ? 0.4 : 1)
                    .overlay(alignment: .topTrailing) {
                        Image(systemName: on ? "checkmark.circle.fill" : "circle")
                            .font(.title3)
                            .symbolRenderingMode(.palette)
                            .foregroundStyle(.white, on ? Color.accentColor : .black.opacity(0.3))
                            .padding(4)
                    }
            }
            .buttonStyle(.plain)
            .accessibilityLabel(photo.spoken)
            .accessibilityIdentifier("\(photo.noun)-tile")
            .accessibilityAddTraits(on ? .isSelected : [])
            .onDrag {
                if orderBefore == nil { orderBefore = photos }
                dragging = photo
                return NSItemProvider(object: String(photo.id) as NSString)
            }
            .onDrop(of: [.text], delegate: ReorderDrop(target: photo, photos: $photos, dragging: $dragging, commit: commitOrder))
        } else {
            Button { viewing = photo } label: { thumb }
                .buttonStyle(.plain)
                .disabled(missing.contains(photo.id))
                .contextMenu {
                    if editable {
                        Button(photo.caption == nil ? "Add caption" : "Edit caption", systemImage: "text.below.photo") { editCaption(photo) }
                        if track != nil {
                            Button(photo.coordinate == nil ? "Place on the map" : "Move on the map", systemImage: "mappin.and.ellipse") { placing = photo }
                        }
                        Button("Delete \(photo.noun)", systemImage: "trash", role: .destructive) { toDelete = [photo] }
                    }
                }
                .accessibilityLabel(missing.contains(photo.id) ? "\(photo.spoken): not available now" : photo.spoken)
                .accessibilityIdentifier("\(photo.noun)-tile")
        }
    }

    // MARK: - Adding

    /// A tile for each picked picture at once; each is shrunk to a JPEG in turn, then they go up in the order picked.
    private func add(_ items: [PhotosPickerItem]) {
        let picked = items.filter(\.isVideo)
        reading.formUnion(picked.compactMap(\.itemIdentifier))
        let server = session.pairing?.server
        if !picked.isEmpty { Task { for item in picked { await addVideo(item, on: server) } } }
        let added = items.filter { !$0.isVideo }.map { PhotoUpload(item: $0, server: server, clientID: $0.itemIdentifier ?? UUID().uuidString) }
        uploads += added
        Task {
            for upload in added { await prepare(upload.id) }
        }
    }

    /// What was selected of those the app offered.
    private func add(_ these: [SuggestedPhoto]) {
        let server = session.pairing?.server
        let added = these.filter { !$0.isVideo }.map { PhotoUpload(suggested: $0, server: server, clientID: $0.id) }
        uploads += added
        Task {
            for upload in added { await prepare(upload.id) }
        }
        let picked = these.filter(\.isVideo)
        reading.formUnion(picked.map(\.id))
        Task {
            for video in picked {
                if let file = await PhotoSuggestions.video(of: video) {
                    do throws(AppError) {
                        try videoUploads.add(file, to: activity, on: server, place: video.place)
                    } catch {
                        self.error = error
                    }
                } else {
                    error = VideoPrep.unreadable
                }
                reading.remove(video.id)
            }
        }
    }

    private func addVideo(_ item: PhotosPickerItem, on server: URL?) async {
        defer { if let id = item.itemIdentifier { reading.remove(id) } }
        guard let video = try? await item.loadTransferable(type: PickedVideo.self) else {
            error = VideoPrep.unreadable
            return
        }
        do throws(AppError) {
            // With its time from the library, it isn't offered while it is made smaller
            try videoUploads.add(video.file, to: activity, on: server, place: onPhone.first { $0.id == item.itemIdentifier }?.place ?? VideoPlace())
        } catch {
            self.error = error
        }
    }

    private func add(_ image: UIImage) {
        guard let jpeg = PhotoPrep.jpeg(from: image, metadata: PhotoPrep.taken()) else {
            error = .validationError(message: "Headwind could not read that picture.")
            return
        }
        uploads.append(PhotoUpload(jpeg: jpeg, preview: UIImage(data: jpeg), state: .waiting, server: session.pairing?.server, clientID: UUID().uuidString))
        Task { await pump() }
    }

    private func prepare(_ id: UUID) async {
        guard let upload = uploads.first(where: { $0.id == id }) else { return }
        let jpeg: Data?
        if let photo = upload.suggested {
            jpeg = await PhotoSuggestions.picture(of: photo).flatMap { PhotoPrep.jpeg(from: $0) }      // its place goes beside it
        } else if let item = upload.item {
            let raw = try? await item.loadTransferable(type: Data.self)
            jpeg = raw.flatMap { PhotoPrep.jpeg(from: $0, keepingPlace: true) }
        } else {
            return
        }
        guard let i = uploads.firstIndex(where: { $0.id == id }) else { return }    // removed meanwhile
        uploads[i].jpeg = jpeg
        uploads[i].preview = jpeg.flatMap { UIImage(data: $0) }
        uploads[i].state = jpeg == nil ? .failed("Headwind could not read that picture.") : .waiting
        await pump()
    }

    /// Send the waiting tiles one at a time, oldest first. A failure marks that tile and moves on; a tile still being prepared holds the
    /// rest back so they reach the server in the order picked.
    private func pump() async {
        guard !sending else { return }
        sending = true
        defer { sending = false }
        while let i = uploads.firstIndex(where: { if case .failed = $0.state { false } else { true } }) {
            guard uploads[i].state == .waiting, let jpeg = uploads[i].jpeg else { return }    // preparing: prepare() calls again
            let id = uploads[i].id, fields = (uploads[i].suggested?.place.fields ?? [:]).merging(["client_id": uploads[i].clientID]) { $1 }
            uploads[i].state = .sending
            do throws(AppError) {
                let reply = try await session.call(on: uploads[i].server) { client async throws(AppError) in
                    try await client.upload(path, query: PhotoList.withVideos, file: jpeg, filename: "photo.jpg", mimeType: "image/jpeg", fields: fields,
                                            as: PhotoList.self)
                }
                photos = reply.photos
                uploads.removeAll { $0.id == id }
            } catch {
                if let j = uploads.firstIndex(where: { $0.id == id }) { uploads[j].state = .failed(error.localizedDescription) }
            }
        }
    }

    private func retry(_ upload: PhotoUpload) {
        guard let i = uploads.firstIndex(where: { $0.id == upload.id }) else { return }
        if uploads[i].jpeg != nil {
            uploads[i].state = .waiting
            Task { await pump() }
        } else if uploads[i].item != nil || uploads[i].suggested != nil {
            uploads[i].state = .preparing
            Task { await prepare(upload.id) }
        }
    }

    // MARK: - Deleting, ordering, captions

    /// One request per photo; a failure stops there and says so, and the grid shows what the server has.
    private func delete(_ these: [ActivityDetail.Photo]) async {
        for photo in these {
            do throws(AppError) {
                let reply = try await session.call { client async throws(AppError) in
                    try await client.delete("\(path)/\(photo.id)", query: PhotoList.withVideos, as: PhotoList.self)
                }
                photos = reply.photos
                selected.remove(photo.id)
            } catch {
                if !error.isNotFound {      // already gone is what was wanted
                    self.error = error
                    return
                }
                photos.removeAll { $0.id == photo.id }
            }
        }
        if photos.isEmpty { endSelecting() }
    }

    /// The new order, once a drag ends (or on Done, for a drag dropped outside the grid), if it changed. Put back if the server refuses.
    private func commitOrder() {
        guard let before = orderBefore else { return }
        orderBefore = nil
        dragging = nil
        let ids = photos.map(\.id)
        guard ids != before.map(\.id) else { return }
        Task {
            do throws(AppError) {
                let reply = try await session.call { client async throws(AppError) in
                    try await client.post("\(path)/order", query: PhotoList.withVideos, json: ["ids": ids], as: PhotoList.self)
                }
                photos = reply.photos
            } catch {
                photos = before
                self.error = error
            }
        }
    }

    private func endSelecting() {
        commitOrder()
        selecting = false
        selected = []
    }

    /// Where the athlete put it on the map, or nil to take it off (PATCH {lat, lng}).
    private func savePlace(_ photo: ActivityDetail.Photo, _ place: CLLocationCoordinate2D?) {
        Task {
            do throws(AppError) {
                let reply = try await session.call { client async throws(AppError) in
                    try await client.patch("\(path)/\(photo.id)", query: PhotoList.withVideos, json: PlaceBody(lat: place?.latitude, lng: place?.longitude),
                                           as: PhotoList.self)
                }
                photos = reply.photos
            } catch {
                self.error = error
            }
        }
    }

    private func saveCaption(_ photo: ActivityDetail.Photo, _ text: String) {
        Task {
            do throws(AppError) {
                let reply = try await session.call { client async throws(AppError) in
                    try await client.patch("\(path)/\(photo.id)", query: PhotoList.withVideos, json: ["caption": text], as: PhotoList.self)
                }
                photos = reply.photos
            } catch {
                self.error = error
            }
        }
    }
}

/// When to look in the phone's library again.
private struct Looked: Equatable {
    var span: ActivityDetail.PhotoSpan?
    var active: Bool
    var front: Bool
}

/// PATCH's body for a place: both null takes the photo off the map, so nil is written as null rather than left out.
private struct PlaceBody: Encodable {
    var lat: Double?
    var lng: Double?

    func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(lat, forKey: .lat)
        try c.encode(lng, forKey: .lng)
    }

    private enum CodingKeys: String, CodingKey { case lat, lng }
}

/// Put a photo on the activity's map by hand, as 📍 on the web's activity page does: the track, the other photos' pins, and a tap where it
/// was taken. Save sends it; Take off the map clears it.
struct PlacePhotoSheet: View {
    var track: [[Double]]
    var photo: ActivityDetail.Photo
    var others: [ActivityDetail.Photo] = []
    var save: (CLLocationCoordinate2D?) -> Void
    @Environment(\.dismiss) private var dismiss
    @State private var chosen: CLLocationCoordinate2D?

    private var coordinates: [CLLocationCoordinate2D] {
        track.compactMap { $0.count >= 2 ? CLLocationCoordinate2D(latitude: $0[0], longitude: $0[1]) : nil }
    }

    var body: some View {
        NavigationStack {
            MapReader { proxy in
                Map(initialPosition: .automatic, interactionModes: [.pan, .zoom]) {
                    MapPolyline(coordinates: coordinates)
                        .stroke(Color.accentColor, style: StrokeStyle(lineWidth: 4, lineCap: .round, lineJoin: .round))
                    ForEach(others.filter { $0.coordinate != nil }) { other in
                        Annotation(other.caption ?? "", coordinate: other.coordinate!, anchor: .center) { PhotoPin(photo: other, size: 26).opacity(0.6) }
                    }
                    if let at = chosen ?? photo.coordinate {
                        Annotation(photo.caption ?? "", coordinate: at, anchor: .center) { PhotoPin(photo: photo) }
                    }
                }
                .mapStyle(.standard(elevation: .flat, pointsOfInterest: .excludingAll))
                .onTapGesture { point in
                    if let at = proxy.convert(point, from: .local) { chosen = at }
                }
            }
            .safeAreaInset(edge: .top) {
                Text("Tap the map where \(photo.caption.map { "“\($0)”" } ?? "this \(photo.noun)") was taken.")
                    .font(.subheadline)
                    .frame(maxWidth: .infinity)
                    .padding(8)
                    .background(.thinMaterial)
            }
            .navigationTitle(photo.coordinate == nil ? "Place on the map" : "Move on the map")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Save") {
                        save(chosen)
                        dismiss()
                    }
                    .disabled(chosen == nil)
                }
                if photo.coordinate != nil {
                    ToolbarItem(placement: .bottomBar) {
                        Button("Remove it from the map", systemImage: "mappin.slash", role: .destructive) {
                            save(nil)
                            dismiss()
                        }
                    }
                }
            }
        }
    }
}

/// A video on its way up (VideoUploads): a frame of it, with how much is there.
private struct VideoUploadTile: View {
    var video: WaitingVideo
    @Environment(VideoUploads.self) private var uploads
    @State private var frame: UIImage?

    var body: some View {
        UploadTile(noun: "Video", preview: frame, state: state, progress: uploads.progress[video.id], why: video.message,
                   retry: { uploads.retry(video) }, remove: { uploads.remove(video) })
            .task(id: video.state == .preparing) { if frame == nil { frame = await VideoPrep.frame(of: uploads.file(video)) } }
    }

    private var state: PhotoUpload.State {
        switch video.state {
        case .preparing: .preparing
        case .waiting: .waiting
        case .sending: .sending
        case .failed: .failed(video.message ?? "")
        }
    }
}

/// A picture on its way up: its preview, dimmed with a spinner while it waits or sends; a failed one says why, with Try again and Remove.
private struct UploadTile: View {
    var noun: String
    var preview: UIImage?
    var state: PhotoUpload.State
    /// From 0 to 1, for one that shows it.
    var progress: Double?
    /// Why one that waits did not go up yet.
    var why: String?
    var retry: () -> Void
    var remove: () -> Void

    var body: some View {
        ZStack {
            if let preview {
                Image(uiImage: preview).resizable().scaledToFill()
            } else {
                Color(.secondarySystemFill)
            }
            if case .failed = state {
                Color.black.opacity(0.45)
                Image(systemName: "exclamationmark.arrow.circlepath").font(.title2).foregroundStyle(.white)
            } else {
                Color.black.opacity(0.3)
                if state == .sending, let progress {
                    ProgressView(value: progress) { Text(progress, format: .percent.precision(.fractionLength(0))).font(.caption) }
                        .tint(.white).foregroundStyle(.white).padding(10)
                } else {
                    ProgressView().tint(.white)
                }
            }
        }
        .frame(minWidth: 90, minHeight: 90)
        .frame(maxWidth: .infinity)
        .aspectRatio(1, contentMode: .fit)
        .clipped()
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .contentShape(Rectangle())
        .onTapGesture { if case .failed = state { retry() } }
        .contextMenu {
            if case .failed(let why) = state {
                Text(why)
                Button("Try again", systemImage: "arrow.clockwise", action: retry)
                Button("Remove", systemImage: "xmark", role: .destructive, action: remove)
            } else if noun == "Video" {
                if let why { Text(why) }
                Button("Remove", systemImage: "xmark", role: .destructive, action: remove)
            }
        }
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(label)
        .accessibilityAction(named: "Try again") { retry() }
    }

    private var label: String {
        switch state {
        case .preparing, .waiting: "\(noun) waiting to upload"
        case .sending: "\(noun) uploading"
        case .failed(let why): "\(noun) not uploaded: \(why). Tap to try again."
        }
    }
}

/// Moves the dragged photo to where it's held over (`target`), live, and sends the new order when it's dropped: on a tile, or anywhere on the
/// grid (target nil).
private struct ReorderDrop: DropDelegate {
    var target: ActivityDetail.Photo?
    @Binding var photos: [ActivityDetail.Photo]
    @Binding var dragging: ActivityDetail.Photo?
    var commit: () -> Void

    func dropEntered(info: DropInfo) {
        guard let target, let dragging, dragging.id != target.id,
              let from = photos.firstIndex(where: { $0.id == dragging.id }), let to = photos.firstIndex(where: { $0.id == target.id }) else { return }
        withAnimation(.snappy) { photos.move(fromOffsets: IndexSet(integer: from), toOffset: to > from ? to + 1 : to) }
    }

    func dropUpdated(info: DropInfo) -> DropProposal? { DropProposal(operation: .move) }

    func validateDrop(info: DropInfo) -> Bool { dragging != nil }

    func performDrop(info: DropInfo) -> Bool {
        commit()
        return true
    }
}

/// A photo's or video's square tile, on an activity's page and in the gallery: its thumbnail, with a ▶ over a video's (a frame that the app reads from the video itself, if the server has none).
struct PhotoThumb: View {
    var photo: ActivityDetail.Photo
    /// It couldn't be had, so the words that say so get a background.
    var missing = false
    var onLoad: (Bool) -> Void = { _ in }

    var body: some View {
        Group {
            if let path = photo.thumbUrl { AuthedImage(path: path, friend: photo.isFriends, onLoad: onLoad) } else { VideoFrame(path: photo.url) }
        }
        .frame(minWidth: 90, minHeight: 90)
        .frame(maxWidth: .infinity)
        .aspectRatio(1, contentMode: .fit)
        .clipped()
        .contentShape(Rectangle())                      // what is cut off a wide photo takes no taps meant for the tile next to it
        .background(photo.isVideo || missing ? Color(.tertiarySystemFill) : .clear)
        .clipShape(RoundedRectangle(cornerRadius: 8))
        .overlay {
            if photo.isVideo {
                Image(systemName: "play.circle.fill")
                    .font(.title)
                    .symbolRenderingMode(.palette)
                    .foregroundStyle(.white, .black.opacity(0.5))
            }
        }
    }
}

/// The full-size photo, or the video playing, with its caption under it, and Caption, Place on the map and Delete in the toolbar.
struct PhotoViewer: View {
    var photo: ActivityDetail.Photo
    /// In the gallery: the activity it's from, named below it with its date, and what opens that.
    var activity: ActivityItem?
    var openActivity: (() -> Void)?
    /// nil for a photo that's only looked at (a friend's activity, or opened from its pin on the map): no caption or Delete buttons.
    var caption: ((ActivityDetail.Photo) -> Void)?
    var delete: ((ActivityDetail.Photo) -> Void)?
    /// nil where it can't be placed (no track to place it on).
    var place: ((ActivityDetail.Photo) -> Void)?
    @Environment(\.dismiss) private var dismiss
    @State private var confirm = false

    var body: some View {
        NavigationStack {
            VStack(spacing: 12) {
                Group {
                    if photo.isVideo { AuthedVideo(path: photo.url) } else { AuthedImage(path: photo.url, contentMode: .fit, friend: photo.isFriends) }
                }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                if let text = photo.caption {
                    Text(text)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 16)
                }
                if let activity, let openActivity {
                    Button(action: openActivity) {
                        HStack {
                            Label(activity.title, systemImage: ActivitySport.systemImage(activity.sport)).lineLimit(1)
                            Spacer(minLength: 8)
                            Text(ActivityDates.short(activity.date)).foregroundStyle(Color.secondary)     // .secondary is a pale tint in a button
                            Image(systemName: "chevron.right").font(.caption.weight(.semibold)).foregroundStyle(Color(.tertiaryLabel))
                        }
                        .contentShape(Rectangle())
                    }
                    .padding(.horizontal, 16)
                    .accessibilityHint("Opens the activity")
                    .accessibilityIdentifier("open-activity")
                }
            }
            .padding(.bottom, 12)
            .navigationTitle(photo.isVideo ? "Video" : "Photo")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) { Button("Done") { dismiss() } }
                if let caption, delete != nil {
                    ToolbarItemGroup(placement: .bottomBar) {
                        Button(photo.caption == nil ? "Add caption" : "Edit caption", systemImage: "text.below.photo") { caption(photo) }
                        Spacer()
                        if let place {
                            Button(photo.coordinate == nil ? "Place on the map" : "Move on the map", systemImage: "mappin.and.ellipse") { place(photo) }
                            Spacer()
                        }
                        Button("Delete", systemImage: "trash", role: .destructive) { confirm = true }
                    }
                }
            }
            .confirmationDialog("Delete this \(photo.noun)?", isPresented: $confirm, titleVisibility: .visible) {
                Button("Delete", role: .destructive) { delete?(photo) }
            } message: {
                Text("This removes it from the server. You cannot undo this.")
            }
        }
    }
}

/// An alert with a text field for a photo's caption; an empty one clears it.
private struct CaptionEditor: ViewModifier {
    @Binding var captioning: ActivityDetail.Photo?
    @Binding var text: String
    var save: (ActivityDetail.Photo, String) -> Void

    func body(content: Content) -> some View {
        content.alert("Caption", isPresented: Binding(get: { captioning != nil }, set: { if !$0 { captioning = nil } }), presenting: captioning) { photo in
            TextField("Caption", text: $text)
            Button("Save") { save(photo, String(text.prefix(200))) }
            Button("Cancel", role: .cancel) {}
        } message: { photo in
            Text("This shows below the \(photo.noun). For no caption, leave it empty.")
        }
    }
}
