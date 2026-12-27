import AudioToolbox
import UIKit
import UserNotifications

/// The sounds of a workout on the phone: a short sound and a haptic with the app open, else a notification.
///
/// With GPS, the app also runs with the screen locked, and gives each change itself. A timed session without GPS can sleep then. Thus the
/// notifications of its steps to come are planned before, and planned again after each pause, skip or added minute.
@MainActor
enum WorkoutAlerts {
    private static let prefix = "workout-step-"
    private static var planned: [String] = []

    static func askPermission() {
        Task { _ = try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound]) }
    }

    static func changed(_ event: WorkoutRun.Event, gps: Bool) {
        if UIApplication.shared.applicationState == .active {
            AudioServicesPlaySystemSound(event == .finished ? 1025 : 1057)
            UINotificationFeedbackGenerator().notificationOccurred(.success)
        } else if gps {
            UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "workout-step", content: content(event), trigger: nil))
        }
    }

    /// The last seconds of a step, and the time to change sides.
    static func cue(_ cue: WorkoutRun.Cue, gps: Bool) {
        if UIApplication.shared.applicationState == .active {
            AudioServicesPlaySystemSound(cue == .halfway ? 1025 : 1103)
            if cue == .halfway { UINotificationFeedbackGenerator().notificationOccurred(.success) }
        } else if gps, cue == .halfway {
            let content = UNMutableNotificationContent()
            content.title = "Change sides"
            content.body = "This is the middle of the exercise."
            content.sound = .default
            UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "workout-step", content: content, trigger: nil))
        }
    }

    static func warn(_ side: TargetCheck.Side, target: PlannedWorkout.Target) {
        if UIApplication.shared.applicationState == .active {
            UINotificationFeedbackGenerator().notificationOccurred(.warning)
            return
        }
        let content = UNMutableNotificationContent()
        content.title = side == .low ? "Below the target" : "Above the target"
        content.body = "The target is \(target.text)."
        content.sound = .default
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "workout-target", content: content, trigger: nil))
    }

    /// Plan the notifications of the steps to come, in place of those from before; nil: none.
    static func plan(_ run: WorkoutRun?) {
        let center = UNUserNotificationCenter.current()
        center.removePendingNotificationRequests(withIdentifiers: planned)
        planned = []
        for (i, change) in (run?.upcoming() ?? []).enumerated() where change.after > 0 {
            let id = "\(prefix)\(i)"
            planned.append(id)
            center.add(UNNotificationRequest(identifier: id, content: content(change.event),
                                             trigger: UNTimeIntervalNotificationTrigger(timeInterval: max(1, change.after), repeats: false)))
        }
    }

    private static func content(_ event: WorkoutRun.Event) -> UNMutableNotificationContent {
        let content = UNMutableNotificationContent()
        switch event {
        case .step(let step):
            content.title = step.label
            content.body = step.text
        case .finished:
            content.title = "The workout is done"
            content.body = "The recording continues until you finish it."
        }
        content.sound = .default
        return content
    }
}
