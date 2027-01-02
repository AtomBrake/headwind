import SwiftUI

struct PairingView: View {
    @Environment(Session.self) private var session

    @State private var scanning = false
    @State private var server = ""
    @State private var token = ""
    @State private var busy = false
    @State private var error: AppError?

    var body: some View {
        NavigationStack {
            Form {
                Section { PairingHeader() }
                    .listRowBackground(Color.clear)

                if session.wasRevoked {
                    Section {
                        Label("The server does not accept the token of this phone now, thus the phone is not paired. To continue, create a new pairing.",
                              systemImage: "exclamationmark.triangle")
                            .foregroundStyle(.caution)
                    }
                }

                Section {
                    Button {
                        scanning = true
                    } label: {
                        Label("Scan QR code", systemImage: "qrcode.viewfinder")
                    }
                    .disabled(busy)
                } footer: {
                    Text("You can also point the Camera app of the iPhone at the code. It then shows a link that opens Headwind.")
                }

                Section {
                    ManualPairingFields(server: $server, token: $token, busy: busy) {
                        Task { await pairManually() }
                    }
                }

                if busy {
                    Section { HStack { ProgressView(); Text("Checking the server…") } }
                }
                if let error {
                    Section { Text(error.localizedDescription).foregroundStyle(.red) }
                }
            }
            .sheet(isPresented: $scanning) {
                QRScannerSheet { code in
                    scanning = false
                    Task { await pair(link: code) }
                }
            }
            .task(id: session.pendingLink) {
                // A headwind://pair link opened from outside the app while unpaired. One that can't be read says why here; one that can
                // waits for the alert below, so a link from a web page or a message can't pair the phone with its server unseen.
                guard let link = session.pendingLink else { return }
                do throws(AppError) {
                    _ = try PairLink.offer(link)
                } catch {
                    session.pendingLink = nil
                    self.error = error
                }
            }
            .alert("Pair with \(offeredHost ?? "this server")?", isPresented: linkPrompt) {
                Button("Pair") {
                    guard let link = session.pendingLink else { return }
                    session.pendingLink = nil
                    Task { await pair(link: link) }
                }
                Button("Cancel", role: .cancel) { session.pendingLink = nil }
            } message: {
                Text("Recordings from this phone, and Apple Health data if you send it, will go to \(offeredHost ?? "it"). Pair only with a Headwind server that you know.")
            }
        }
    }

    /// The server of a pairing link opened from outside the app, while it waits to be confirmed.
    private var offeredHost: String? {
        session.pendingLink.flatMap { try? PairLink.offer($0) }?.server.host()
    }

    /// Only unpaired; paired, RootView asks instead. Both buttons settle pendingLink themselves, so the setter does nothing.
    private var linkPrompt: Binding<Bool> {
        Binding(get: { session.pairing == nil && offeredHost != nil }, set: { _ in })
    }

    private func pairManually() async {
        // The token field also accepts the whole headwind://pair link, as shown in text under the QR code in Settings → Phones.
        guard !token.lowercased().hasPrefix("headwind://") else {
            await pair(link: token)
            return
        }
        await run { () async throws(AppError) in
            try await session.pair(with: PairLink.make(server: server, token: token))
        }
    }

    private func pair(link: String) async {
        await run { () async throws(AppError) in try await session.pair(link: link) }
    }

    private func run(_ action: () async throws(AppError) -> Void) async {
        busy = true
        error = nil
        defer { busy = false }
        do throws(AppError) {
            try await action()
        } catch {
            self.error = error
        }
    }
}

private struct PairingHeader: View {
    var body: some View {
        VStack(spacing: 12) {
            Image("Logo")
                .resizable()
                .frame(width: 96, height: 96)
                .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
            Text("Pair with your Headwind")
                .font(.title2.bold())
            Text("On your Headwind server, open **Settings → Phones** and select **Show pairing code**. Then scan the QR code that it shows, and allow this phone there.")
                .font(.callout)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 8)
    }
}

/// Server address and token typed or pasted in, for when scanning isn't possible.
private struct ManualPairingFields: View {
    @Binding var server: String
    @Binding var token: String
    var busy: Bool
    var onPair: () -> Void
    @State private var expanded = false

    var body: some View {
        DisclosureGroup("Enter details manually", isExpanded: $expanded) {
            TextField("https://bike.example.com", text: $server)
                .keyboardType(.URL)
                .textContentType(.URL)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            TextField("Token (hw_…) or pairing link", text: $token)
                .textInputAutocapitalization(.never)
                .autocorrectionDisabled()
            Button("Pair", action: onPair)
                .disabled(busy || token.isEmpty)
        }
    }
}

/// While the owner has not answered yet, over whatever screen started the pairing.
struct WaitingToBeAllowed: View {
    @Environment(Session.self) private var session

    var body: some View {
        if let number = session.pairingNumber {
            ZStack {
                Color.black.opacity(0.4).ignoresSafeArea()
                VStack(spacing: 16) {
                    Text("Allow this phone").font(.headline)
                    Text("On your Headwind server, **Settings → Phones** now asks about this phone. Select **Allow** there if it shows this number:")
                        .multilineTextAlignment(.center)
                    Text(number)
                        .font(.system(.largeTitle, design: .rounded, weight: .bold).monospacedDigit())
                        .kerning(6)
                        .accessibilityLabel(number.map(String.init).joined(separator: " "))
                        .accessibilityIdentifier("pairing-number")
                    ProgressView()
                    Button("Cancel", role: .cancel) { session.stopPairing() }
                        .frame(minHeight: 44)
                }
                .padding(24)
                .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 20))
                .padding(32)
            }
            .accessibilityAddTraits(.isModal)
        }
    }
}

#Preview {
    PairingView().environment(Session(store: MemoryPairingStore()))
}
