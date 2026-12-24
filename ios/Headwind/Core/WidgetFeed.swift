import Foundation
import WidgetKit

/// What the app tells the Home and Lock Screen widgets (HeadwindWidgets): the food diary as it is on the phone, with what's still waiting to be
/// sent, the units and what's switched off, and when to look again. Costs nothing with no widget on the screen.
@MainActor
struct WidgetFeed {
    var store: WidgetStore = .shared
    /// The pairing can't be read before the first unlock after a restart, which looks like no pairing.
    var isLocked: () -> Bool = { KeychainPairingStore.shared.read() == .locked }
    var reload: (String) -> Void = { WidgetCenter.shared.reloadTimelines(ofKind: $0) }

    /// The pairing, or what the server said about itself, has changed (and once at launch).
    func use(_ server: URL?, info: PingInfo?) {
        guard let server else {
            guard !isLocked() else { return }
            store.markOpened()
            store.clear()
            reloadAll()
            return
        }
        store.markOpened()
        guard let info else { return reloadAll() }
        let look = WidgetStore.Look(units: info.units, featuresOff: info.featuresOff ?? [])
        guard store.kept(WidgetStore.look, as: WidgetStore.Look.self, server: server)?.value != look else { return }
        store.save(look, as: WidgetStore.look, server: server, at: .now)
        reloadAll()
    }

    /// The Today screen's figures, from the server at `at`. Those a widget has fetched since are kept, unless the phone has changes of its own.
    func food(_ today: Today?, at: Date?, waiting: Bool, server: URL?) {
        guard let today, let at, let server else { return }
        let figures = today.figures
        if let kept = store.kept(WidgetStore.food, as: FoodFigures.self, server: server), !waiting, kept.at > at || (kept.at == at && kept.value == figures) { return }
        store.save(figures, as: WidgetStore.food, server: server, at: at)
        reload(WidgetKind.food)
    }

    /// The week's totals have probably changed (an upload), or a newer copy has just been on screen.
    static func reloadWeek() { WidgetCenter.shared.reloadTimelines(ofKind: WidgetKind.week) }

    private func reloadAll() {
        reload(WidgetKind.food)
        reload(WidgetKind.week)
    }
}

extension Today {
    /// The same sums as the calories and water cards.
    var figures: FoodFigures {
        let eaten = eaten?.calories ?? 0
        return FoodFigures(eaten: eaten, goal: goals?.cal, left: remaining?.calories ?? goals?.cal.map { $0 - eaten }, waterMl: waterMl ?? 0,
                           waterGoalMl: waterGoalMl ?? goals?.water)
    }
}
