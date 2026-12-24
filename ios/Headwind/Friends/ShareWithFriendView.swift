import CoreImage.CIFilterBuiltins
import SwiftUI

/// Make a code for one friend, as Friends → Who Can Read Your Feed on the web: their name, what they may see, then a QR code
/// for their Headwind app to scan, or the code itself to send them.
struct ShareWithFriendView: View {
    @Environment(Session.self) private var session

    @State private var name = ""
    @State private var rides = true
    @State private var segments = true
    @State private var foods = true
    @State private var outNow = false
    @State private var photos = false
    @State private var range = ShareRange.all
    @State private var since = Calendar.current.date(byAdding: .month, value: -1, to: .now) ?? .now
    @State private var hasUntil = false
    @State private var until = Date.now
    @State private var busy = false
    @State private var error: AppError?
    @State private var made: MadeCode?
    @State private var ranOut = false

    var body: some View {
        Form {
            if let made {
                ShareResult(made: made, ranOut: ranOut, busy: busy, error: error, renew: session.info?.canRenewFriendCode == true ? { Task { await renew(made) } } : nil) {
                    self.made = nil
                    error = nil
                    name = ""
                    photos = false                  // off until it's turned on, for each friend
                    outNow = false
                }
            } else {
                form
            }
        }
        .navigationTitle("Share with a friend")
        .navigationBarTitleDisplayMode(.inline)
        .task(id: made?.share.code) {
            ranOut = made?.hasRunOut() ?? false
            guard let made, let ends = made.ends else { return }
            while !made.hasRunOut() {                           // again after a sleep the phone's own cut short or stretched
                do { try await Task.sleep(for: .seconds(max(0.1, ends.timeIntervalSinceNow))) } catch { return }
            }
            ranOut = true
        }
    }

    @ViewBuilder private var form: some View {
        Section {
            TextField("e.g. Sam", text: $name)
                .textContentType(.name)
        } header: {
            Text("Friend's name")
        } footer: {
            Text("Each friend gets their own code. Thus you can change what one friend sees, or stop sharing with them, on the Friends page of your Headwind.")
        }

        Section {
            Toggle("Activities", isOn: $rides)
            Toggle("Segments", isOn: $segments)
            Toggle("Foods", isOn: $foods)
            Toggle("Out now", isOn: $outNow)
                .accessibilityIdentifier("share-out-now")
            if session.info?.hasFriendPhotos == true {
                Toggle("Photos", isOn: Binding(get: { photos && rides }, set: { photos = $0 }))
                    .disabled(!rides)
                    .accessibilityIdentifier("share-photos")
            }
        } header: {
            Text("Shares")
        } footer: {
            VStack(alignment: .leading, spacing: 6) {
                Text("Out now: while you share a live tracking link, their Friends page shows that you are out, with the link.")
                if session.info?.hasFriendPhotos == true {
                    Text("Photos: the photos on the activities that they can see. Never videos, and never photos inside your privacy zones.")
                }
            }
        }

        if rides {
            Section {
                Picker("Activities", selection: $range) {
                    ForEach(ShareRange.allCases) { Text($0.title).tag($0) }
                }
                if range == .custom {
                    DatePicker("From", selection: $since, displayedComponents: .date)
                    Toggle("Up to a date", isOn: $hasUntil)
                    if hasUntil {
                        DatePicker("To", selection: $until, in: since..., displayedComponents: .date)
                    }
                }
            } footer: {
                Text("The code shares all sports: rides, runs, walks, swims and the others. With no end date, it also shares your new activities.")
            }
        }

        Section {
            Button {
                Task { await create() }
            } label: {
                HStack {
                    Label("Create QR code", systemImage: "qrcode")
                    Spacer()
                    if busy { ProgressView() }
                }
            }
            .disabled(busy || name.trimmingCharacters(in: .whitespaces).isEmpty || !(rides || segments || foods))
        }

        if let error {
            Section { Text(error.localizedDescription).foregroundStyle(.red) }
        }
    }

    private func create() async {
        guard let server = session.pairing?.server else { return }
        let window = range.window(since: since, until: hasUntil ? until : nil)
        let body = FriendTokenRequest(name: name.trimmingCharacters(in: .whitespaces), rides: rides, segments: segments, foods: foods,
                                      out_now: outNow, photos: photos && rides, since: window.since, until: window.until, server_url: server.absoluteString)
        await make(name: body.name) { client async throws(AppError) in
            try await client.post("friends/tokens", json: body, as: FriendShare.self)
        }
    }

    /// A new code in place of one that ran out, sharing the same.
    private func renew(_ old: MadeCode) async {
        guard let server = session.pairing?.server else { return }
        let path = "friends/tokens/\(old.share.id)/code", body = FriendCodeRequest(server_url: server.absoluteString)
        await make(name: old.name) { client async throws(AppError) in
            try await client.post(path, json: body, as: FriendShare.self)
        }
    }

    private func make(name: String, _ ask: @escaping @Sendable (APIClient) async throws(AppError) -> FriendShare) async {
        busy = true
        error = nil
        defer { busy = false }
        let asked = Date.now
        do throws(AppError) {
            made = MadeCode(name: name, share: try await session.call(ask), asked: asked)
        } catch {
            self.error = error
        }
    }
}

/// The quick ranges on the web's form, plus dates of your own.
enum ShareRange: String, CaseIterable, Identifiable {
    case all, sixMonths, month, today, custom
    var id: Self { self }

    var title: String {
        switch self {
        case .all: "All"
        case .sixMonths: "Past 6 months"
        case .month: "Past month"
        case .today: "From today"
        case .custom: "Between dates"
        }
    }

    /// The "YYYY-MM-DD" window the server stores; nil ends are open.
    func window(since: Date, until: Date?, now: Date = .now, calendar: Calendar = .current) -> (since: String?, until: String?) {
        let style = Date.ISO8601FormatStyle(timeZone: calendar.timeZone).year().month().day()
        let day = { (d: Date) in d.formatted(style) }
        switch self {
        case .all: return (nil, nil)
        case .sixMonths: return (calendar.date(byAdding: .month, value: -6, to: now).map(day), nil)
        case .month: return (calendar.date(byAdding: .month, value: -1, to: now).map(day), nil)
        case .today: return (day(now), nil)
        case .custom: return (day(since), until.map(day))
        }
    }
}

/// The code, once: a QR code for their app to scan, the text to send, and when it runs out. Then neither, and a button for a new one.
private struct ShareResult: View {
    var made: MadeCode
    var ranOut: Bool
    var busy: Bool
    var error: AppError?
    /// nil on a server that can't replace a code (before api 23).
    var renew: (() -> Void)?
    var onDone: () -> Void

    private var share: FriendShare { made.share }

    var body: some View {
        if ranOut { over } else { code }

        if let error {
            Section { Text(error.localizedDescription).foregroundStyle(.red) }
        }

        Section {
            Button("Done", action: onDone)
        }
    }

    @ViewBuilder private var over: some View {
        Section {
            Label("This code has expired", systemImage: "clock.badge.exclamationmark")
                .accessibilityIdentifier("code-ran-out")
            if let renew {
                Button(action: renew) {
                    HStack {
                        Label("New code", systemImage: "qrcode")
                        Spacer()
                        if busy { ProgressView() }
                    }
                }
                .disabled(busy)
            }
        } footer: {
            Text(renew == nil ? "If \(made.name) did not use it, make a new one on the Friends page of your Headwind."
                 : "If \(made.name) did not use it, make a new one. It shares the same things.")
        }
    }

    @ViewBuilder private var code: some View {
        Section {
            VStack(spacing: 12) {
                if let qr = QRCode.image(for: share.link) {
                    Image(decorative: qr, scale: 1)
                        .interpolation(.none)
                        .resizable()
                        .scaledToFit()
                        .frame(maxWidth: 260)
                        .padding(10)
                        .background(.white, in: RoundedRectangle(cornerRadius: 12))
                        .accessibilityLabel("QR code for \(made.name)")
                }
                Text("Ask \(made.name) to scan this with the Headwind app on their iPhone: Settings → Add a friend, or the Camera app.")
                    .font(.callout)
                    .multilineTextAlignment(.center)
                if let ends = made.ends {
                    TimelineView(.periodic(from: .now, by: 1)) { tick in
                        Text("Works one time, until \(ends.formatted(date: .omitted, time: .shortened)) (\(made.left(at: tick.date) ?? ""))")
                            .font(.callout.bold().monospacedDigit())
                            .multilineTextAlignment(.center)
                            .accessibilityIdentifier("code-expires")
                    }
                }
            }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 8)
        } footer: {
            Text(made.ends == nil ? "The app shows the code only one time. Each person with the code can read what it shares, thus send it privately."
                 : "The app shows the code only one time. Send it privately. Until it is used, each person who has it can use it. If \(made.name) sees that the code was already used, but they did not use it, revoke it on the Friends page of your Headwind.")
        }

        Section {
            Text(share.code)
                .font(.caption.monospaced())
                .textSelection(.enabled)
            Button("Copy code", systemImage: "doc.on.doc") { UIPasteboard.general.string = share.code }
            ShareLink(item: share.code, subject: Text("Headwind"),
                      message: Text("Add me on Headwind: paste this in Friends → Add a Friend.")) {
                Label("Send code", systemImage: "square.and.arrow.up")
            }
        } header: {
            Text("Or send the code")
        } footer: {
            Text("They paste it into Friends → Add a Friend on their Headwind. It connects to \(share.url).")
        }
    }
}

enum QRCode {
    /// A crisp QR code of `text`, about 10 pixels a module.
    static func image(for text: String) -> CGImage? {
        let filter = CIFilter.qrCodeGenerator()
        filter.message = Data(text.utf8)
        filter.correctionLevel = "M"
        guard let output = filter.outputImage?.transformed(by: CGAffineTransform(scaleX: 10, y: 10)) else { return nil }
        return CIContext().createCGImage(output, from: output.extent)
    }
}
