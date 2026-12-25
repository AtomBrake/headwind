import SwiftUI
import UIKit

/// Share, for a saved route or one of your own activities, as the web's dialog (templates/_share.html): make a link anyone can open, send or
/// switch off the ones there are, or send the GPX file itself. Opening it makes nothing: a link is only made by Make a link, below the words
/// that say who can open it and what they'll see.
struct ShareTrackSheet: View {
    var target: ShareTarget
    @Environment(Session.self) private var session
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @State private var info: ShareInfo?
    @State private var error: AppError?
    /// nil until the server has said what a new link is called to begin with, so loading again keeps what's been typed.
    @State private var name: String?
    @State private var days: Int?
    @State private var busy = false
    @State private var problem: String?
    @State private var ending: SharedLink?
    @State private var outgoing: Outgoing?
    @State private var copied: Int?

    var body: some View {
        NavigationStack {
            Loaded(value: info, error: error, retry: load) { info in
                Form {
                    if let problem {
                        Label(problem, systemImage: "exclamationmark.triangle").foregroundStyle(.caution)
                            .accessibilityIdentifier("share-problem")
                    }
                    about(info)
                    if info.hidden != true {
                        nameSection
                        makeSection(info)
                    }
                    if !info.links.isEmpty { linksSection(info.links) }
                    if info.hidden != true { fileSection }
                }
            }
            .navigationTitle(target.kind == .route ? "Share this route" : "Share the way this went")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar { ToolbarItem(placement: .cancellationAction) { Button("Close") { dismiss() } } }
            .task { await load() }
            // Back from Safari with an outside address or a privacy zone set there
            .onChange(of: scenePhase) { if scenePhase == .active { Task { await load() } } }
            .alert("Switch off the link?", isPresented: Binding(get: { ending != nil }, set: { if !$0 { ending = nil } }), presenting: ending) { link in
                Button("Switch off", role: .destructive) { Task { await switchOff(link) } }
                Button("Cancel", role: .cancel) {}
            } message: { link in
                Text("A person who opens “\(link.name)” will see that it has ended. You cannot undo this.")
            }
            .sheet(item: $outgoing) { OutgoingSheet(outgoing: $0).presentationDetents([.medium, .large]) }
        }
    }

    // MARK: Sections

    private func about(_ info: ShareInfo) -> some View {
        Section {
            if info.hidden == true {
                Text("All of it is in your privacy zones, thus there is nothing to share.")
                    .accessibilityIdentifier("share-hidden")
            } else {
                Label("Each person with the link can open it.", systemImage: "globe").font(.headline)
                    .accessibilityIdentifier("share-anyone")
                Text("They see the line on a map, the distance, climb and heights, and can download it as GPX. They do not need Headwind."
                     + (target.kind == .activity ? " The link shares nothing more about the activity: no date, times, heart rate or photos, and not your name." : ""))
                    .font(.callout)
                if info.cut == true {
                    Text("The link and the GPX file do not include the parts in your privacy zones.").font(.callout)
                        .accessibilityIdentifier("share-cut")
                } else {
                    Text("The link includes the full line. Make sure that it does not start or end at your home. Privacy zones remove such places.").font(.callout)
                        .accessibilityIdentifier("share-nothing-cut")
                    if let page = page(info.zonesUrl) { Link("Privacy zones", destination: page) }
                }
            }
        }
    }

    private var nameSection: some View {
        Section {
            TextField("Shared route", text: Binding(get: { name ?? "" }, set: { name = String($0.prefix(100)) }))
                .accessibilityIdentifier("share-name")
        } header: {
            Text("Name")
        } footer: {
            Text("Each person who opens the link sees this.")
        }
    }

    @ViewBuilder private func makeSection(_ info: ShareInfo) -> some View {
        Section {
            if let why = info.why {
                Label(why, systemImage: "exclamationmark.triangle")
                    .accessibilityIdentifier("share-why")
                if let page = page(info.settingsUrl) { Link("Set the outside address", destination: page) }
            } else {
                Picker("Link works", selection: $days) {
                    ForEach([nil] + (info.days ?? []).map(Optional.some), id: \.self) { Text(ShareWords.lasts($0)).tag($0) }
                }
                Button { Task { await make() } } label: {
                    HStack {
                        Label("Make a link", systemImage: "link")
                        if busy { Spacer(); ProgressView() }
                    }
                }
                .disabled(busy)
                .accessibilityIdentifier("share-make")
            }
        }
    }

    private func linksSection(_ links: [SharedLink]) -> some View {
        Section("Links that work now") {
            ForEach(links) { link in
                VStack(alignment: .leading, spacing: 8) {
                    Text(link.name).font(.headline)
                    Text(link.terms).font(.caption).foregroundStyle(.secondary)
                    HStack {
                        if let url = link.url {
                            Button("Send") { outgoing = .init(item: url, subject: link.name) }
                                .accessibilityIdentifier("share-send-\(link.id)")
                            Button(copied == link.id ? "Copied" : "Copy") {
                                UIPasteboard.general.url = url
                                copied = link.id
                            }
                        }
                        Spacer(minLength: 0)
                        Button("Switch off", role: .destructive) { ending = link }
                            .accessibilityIdentifier("share-off-\(link.id)")
                    }
                    .buttonStyle(.bordered)
                    .controlSize(.small)
                    .disabled(busy)
                }
                .padding(.vertical, 2)
            }
        }
    }

    private var fileSection: some View {
        Section {
            Button("Share the GPX file", systemImage: "doc") { Task { await sendFile() } }
                .disabled(busy)
                .accessibilityIdentifier("share-file")
        } footer: {
            Text("Only the people to whom you send the file get it. It needs no link. After you send it, you cannot switch it off.")
        }
    }

    private func page(_ path: String?) -> URL? {
        guard let path, let server = session.pairing?.server else { return nil }
        return NoticeDestination.page(path, external: false, server: server)
    }

    // MARK: Asking the server

    private func load() async {
        do throws(AppError) {
            let got = try await session.call { client async throws(AppError) in try await client.shares(target) }
            info = got
            if name == nil { name = got.name ?? "" }
            error = nil
        } catch {
            self.error = error
        }
    }

    private func make() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        problem = nil
        let new = NewSharedLink(name: name ?? "", days: days)
        do throws(AppError) {
            let made = try await session.call { client async throws(AppError) in try await client.makeShare(target, new) }
            info?.links = made.links
            if let url = made.link.url { outgoing = .init(item: url, subject: made.link.name) }
        } catch {
            problem = error.localizedDescription
            await load()                // the reply may have been lost with the link made: then it's in the list
        }
    }

    private func switchOff(_ link: SharedLink) async {
        busy = true
        defer { busy = false }
        problem = nil
        do throws(AppError) {
            try await session.call { client async throws(AppError) in try await client.switchOffShare(link.id) }
            info?.links.removeAll { $0.id == link.id }
        } catch {
            problem = "“\(link.name)” possibly still works: \(error.localizedDescription)"
            await load()
        }
    }

    private func sendFile() async {
        guard !busy else { return }
        busy = true
        defer { busy = false }
        problem = nil
        let name = name ?? ""
        do throws(AppError) {
            let gpx = try await session.call { client async throws(AppError) in try await client.shareFile(target, name: name) }
            outgoing = .init(item: try Self.keep(gpx, as: ShareWords.filename(name)), subject: name.isEmpty ? "Shared route" : name)
        } catch {
            problem = error.localizedDescription
        }
    }

    /// In a temporary folder of its own, emptied each time: the share sheet hands on a file, with its name.
    private static func keep(_ gpx: Data, as filename: String) throws(AppError) -> URL {
        let folder = FileManager.default.temporaryDirectory.appending(path: "shared-gpx")
        do {
            try? FileManager.default.removeItem(at: folder)
            try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            let file = folder.appending(path: filename)
            try gpx.write(to: file, options: .atomic)
            return file
        } catch {
            throw .storage(underlying: error)
        }
    }
}

/// A link or a file on its way to the system's share sheet.
struct Outgoing: Identifiable {
    var item: URL
    var subject: String
    var id: URL { item }
}

private struct OutgoingSheet: UIViewControllerRepresentable {
    var outgoing: Outgoing

    func makeUIViewController(context: Context) -> UIActivityViewController {
        let controller = UIActivityViewController(activityItems: [outgoing.item], applicationActivities: nil)
        controller.setValue(outgoing.subject, forKey: "subject")                // Mail's subject line
        return controller
    }

    func updateUIViewController(_ controller: UIActivityViewController, context: Context) {}
}
