import SwiftUI
import VisionKit

/// Scan a product's barcode, or type its number, and look it up: `onFound` gets its card, or the manual form for one nobody knows.
struct BarcodeSheet: View {
    var onFound: (AddFoodStep) -> Void
    @Environment(FoodDiary.self) private var diary
    @Environment(\.dismiss) private var dismiss
    @State private var typed = ""
    @State private var looking = false
    /// Closed while still looking: what it finds isn't wanted.
    @State private var closed = false

    private var canScan: Bool { DataScannerViewController.isSupported && DataScannerViewController.isAvailable }

    var body: some View {
        NavigationStack {
            Group {
                if looking {
                    ProgressView("Looking up…")
                } else if canScan {
                    CodeScanner(symbologies: [.ean13, .ean8, .upce, .code128]) { code in Task { await lookUp(code) } }
                        .ignoresSafeArea(edges: .horizontal)
                } else {
                    ContentUnavailableView("Camera unavailable", systemImage: "camera.badge.ellipsis",
                                           description: Text(DataScannerViewController.isSupported
                                                             ? "Allow camera access for Headwind in Settings, or enter the number below the barcode."
                                                             : "This device cannot scan barcodes. Enter the number below the barcode."))
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .safeAreaInset(edge: .bottom) {
                HStack {
                    TextField("Number below the barcode", text: $typed)
                        .keyboardType(.numberPad)
                        .textFieldStyle(.roundedBorder)
                        .accessibilityIdentifier("barcode-number")
                    Button("Look up") { Task { await lookUp(typed) } }
                        .buttonStyle(.borderedProminent)
                        .disabled(looking || Self.digits(typed).count < 6)
                }
                .padding(16)
                .background(.regularMaterial)
            }
            .navigationTitle("Scan a barcode")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Cancel") { closed = true; dismiss() } }
            }
            .onDisappear { closed = true }
        }
    }

    /// A barcode goes into the address of the request, so only what one can hold.
    nonisolated static func digits(_ text: String) -> String { String(text.filter { $0.isASCII && ($0.isNumber || $0.isLetter) }) }

    private func lookUp(_ text: String) async {
        let code = Self.digits(text)
        guard !code.isEmpty, !looking else { return }
        looking = true
        defer { looking = false }
        let found: AddFoodStep
        do throws(AppError) {
            found = (try await diary.lookUp(barcode: code).map { .serving($0, source: "barcode") } ?? .manual(name: "Barcode \(code) (not found)"))
        } catch {
            // With no connection, one logged before can still be found among the foods kept on the phone.
            found = (diary.kept(barcode: code).map { .serving($0, source: "barcode") } ?? .manual(name: "Barcode \(code) (not checked)"))
        }
        if !closed { onFound(found) }
    }
}
