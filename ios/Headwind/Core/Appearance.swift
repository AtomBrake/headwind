import SwiftUI

/// Settings → Appearance: as the iPhone has it, or always light or dark. It is of this phone, as Settings → Display → Appearance on the web is
/// of the browser.
enum Appearance: String, CaseIterable, Identifiable {
    case auto, light, dark

    static let key = "appearance"
    var id: Self { self }

    var label: String {
        switch self {
        case .auto: "Auto"
        case .light: "Light"
        case .dark: "Dark"
        }
    }

    var style: UIUserInterfaceStyle {
        switch self {
        case .auto: .unspecified
        case .light: .light
        case .dark: .dark
        }
    }
}

extension View {
    /// Sets the style on the windows. preferredColorScheme(nil) does not always go back to the setting of the iPhone, and does not change a sheet
    /// that is open.
    func followsAppearance() -> some View { modifier(AppearanceModifier()) }
}

private struct AppearanceModifier: ViewModifier {
    @AppStorage(Appearance.key) private var appearance: Appearance = .auto
    @Environment(\.scenePhase) private var scenePhase

    func body(content: Content) -> some View {
        content
            .onAppear(perform: apply)
            .onChange(of: appearance) { apply() }
            .onChange(of: scenePhase) { apply() }           // a window that came after
    }

    private func apply() {
        for case let scene as UIWindowScene in UIApplication.shared.connectedScenes {
            for window in scene.windows where window.overrideUserInterfaceStyle != appearance.style {
                window.overrideUserInterfaceStyle = appearance.style
            }
        }
    }
}

extension Color {
    /// Text and symbols that warn, and that tell you something is good. The orange, yellow and green of the system are too weak to read as small
    /// text on white, thus light mode has darker ones (4.5:1 or more, AppearanceTests). Dark mode has those of the system.
    static let caution = Color(uiColor: .caution)
    static let good = Color(uiColor: .good)
}

extension ShapeStyle where Self == Color {
    static var caution: Color { Color.caution }
    static var good: Color { Color.good }
}

extension UIColor {
    static let caution = UIColor { $0.userInterfaceStyle == .dark ? .systemOrange : UIColor(red: 0.66, green: 0.30, blue: 0, alpha: 1) }
    static let good = UIColor { $0.userInterfaceStyle == .dark ? .systemGreen : UIColor(red: 0.07, green: 0.46, blue: 0.20, alpha: 1) }
}
