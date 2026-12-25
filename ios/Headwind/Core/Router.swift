import Foundation
import Observation

/// The app's tabs. Which one is showing is kept here so that a widget's tap and a recording started from outside the app can change it.
enum AppTab: Hashable {
    case today, record, activities, overview, settings

    /// The tab a widget's link opens (AppLink), or nil for any other link.
    init?(link: URL) {
        switch link {
        case AppLink.today: self = .today
        case AppLink.overview: self = .overview
        default: return nil
        }
    }
}

@MainActor
@Observable
final class TabChoice {
    var tab = AppTab.today
    /// The Training tab also has the Overview: which of the two shows.
    var section = TrainingSection.training
}

enum TrainingSection: String, CaseIterable, Identifiable {
    case training = "Training", overview = "Overview"
    var id: Self { self }
}

/// Screens that can be pushed onto a tab's NavigationStack.
enum Route: Hashable {
    case recordings
    case sensors
}

/// A tab's navigation path, injected with @Environment so any view in the tab can push a Route.
@MainActor
@Observable
final class Router {
    var path: [Route] = []

    func show(_ route: Route) {
        path.append(route)
    }
}
