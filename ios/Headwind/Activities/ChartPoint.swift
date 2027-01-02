import SwiftUI

/// The point that all the charts of a page and its map show together, as on the web (static/js/chart_link.js). A class of its own, so that only
/// the charts and the map draw again while a finger moves, and not the page.
@MainActor @Observable final class ChartPoint {
    /// The place in the recording (ActivityDetail.Point.place), or the second on the clock of the comparison (Together.grid); nil for none.
    var at: Double?
}

/// Where the point is on the map, in the colour of the web's, or of the athlete.
struct PointDot: View {
    var colour: Color = .yellow

    var body: some View {
        Circle().fill(colour).frame(width: 16, height: 16).overlay { Circle().strokeBorder(.white, lineWidth: 2) }
            .allowsHitTesting(false)
            .accessibilityElement()
            .accessibilityLabel("The point on the charts")
            .accessibilityIdentifier("chart-point")
    }
}
