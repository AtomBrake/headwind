import Testing
import UIKit
@testable import Headwind

struct AppearanceTests {
    /// The contrast of WCAG between two colours in a style.
    private func contrast(_ a: UIColor, _ b: UIColor, _ style: UIUserInterfaceStyle) -> Double {
        let luminance = { (c: UIColor) -> Double in
            var r: CGFloat = 0, g: CGFloat = 0, b: CGFloat = 0, alpha: CGFloat = 0
            c.resolvedColor(with: UITraitCollection(userInterfaceStyle: style)).getRed(&r, green: &g, blue: &b, alpha: &alpha)
            let part = { (v: CGFloat) in v <= 0.04045 ? Double(v) / 12.92 : pow((Double(v) + 0.055) / 1.055, 2.4) }
            return 0.2126 * part(r) + 0.7152 * part(g) + 0.0722 * part(b)
        }
        let (x, y) = (luminance(a), luminance(b))
        return (max(x, y) + 0.05) / (min(x, y) + 0.05)
    }

    @Test(arguments: [UIUserInterfaceStyle.light, .dark])
    func smallTextIsEasyToRead(style: UIUserInterfaceStyle) {
        for text in [UIColor.caution, .good] {
            for card in [UIColor.secondarySystemGroupedBackground, .systemGroupedBackground] {
                #expect(contrast(text, card, style) >= 4.5)
            }
        }
    }

    @Test func autoFollowsThePhone() {
        #expect(Appearance.auto.style == .unspecified && Appearance.light.style == .light && Appearance.dark.style == .dark)
        #expect(Appearance(rawValue: "sepia") == nil)
    }
}
