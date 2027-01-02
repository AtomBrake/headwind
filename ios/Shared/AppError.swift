import Foundation

/// Every error the app surfaces, on both iPhone and Watch. Throwing code uses typed throws (`throws(AppError)`)
/// so callers always know what they can get and every case has a message fit to show the user.
enum AppError: LocalizedError {
    /// The request never got an answer: offline, timeout, DNS, TLS.
    case networkError(underlying: Error)
    /// Input the app can't accept, with the reason to show.
    case validationError(message: String)
    /// No server paired yet.
    case notPaired
    /// The server rejected this phone's token (revoked under Settings → Phones).
    case unauthorised
    /// The server answered with an error status; `message` is its `{"error": …}` text when it sent one.
    case serverError(status: Int, message: String?)
    /// The reply wasn't the JSON Headwind sends (wrong address, or a login page / proxy in the way).
    case unexpectedResponse
    /// Reading or writing a file on this device failed.
    case storage(underlying: Error)
    /// HealthKit refused to start or save a workout.
    case health(underlying: Error)

    var errorDescription: String? {
        switch self {
        case .networkError(let error):
            return error.localizedDescription
        case .validationError(let message):
            return message
        case .notPaired:
            return "This phone is not paired with a Headwind server yet."
        case .unauthorised:
            return "The server does not accept the token of this phone now. Possibly it was revoked on your Headwind, in Settings → Phones. Pair again."
        case .serverError(let status, let message):
            return message ?? "The server replied with an error (HTTP \(status))."
        case .unexpectedResponse:
            return "The reply did not come from Headwind. Make sure that the address is correct, and that no login page or proxy blocks /api/v1/."
        case .storage(let error):
            return "Headwind could not save on this device: \(error.localizedDescription)"
        case .health(let error):
            return "Apple Health: \(error.localizedDescription)"
        }
    }

    var isNetworkError: Bool {
        if case .networkError = self { return true }
        return false
    }

    var isNotFound: Bool {
        if case .serverError(404, _) = self { return true }
        return false
    }

    /// The server refused the request itself (bad request, too large, unreadable), so sending it again won't help.
    var isRejection: Bool {
        if case .serverError(let status, _) = self { return [400, 413, 422].contains(status) }
        return false
    }
}

// Validation messages used in more than one place (and checked by the tests).
extension AppError {
    static let notAPairingLink = AppError.validationError(
        message: "That is not a pairing code from Headwind. On your server, open Settings → Phones and create a new pairing.")
    static let missingServer = AppError.validationError(
        message: "Enter your Headwind address, e.g. https://bike.example.com.")
    static let insecureServer = AppError.validationError(
        message: "Headwind pairs only with https://. Use the address of your reverse proxy.")
    static let badToken = AppError.validationError(
        message: "That token is not correct. A token starts with hw_. Headwind shows it one time, when you create a pairing.")
    static let pairingStopped = AppError.validationError(message: "You stopped the pairing.")
    static let rideTooShort = AppError.validationError(
        message: "There is not enough GPS data to save this ride. Before you start, wait for \"GPS ready\".")
    static let serverTooOld = AppError.validationError(
        message: "This Headwind server is too old for this app. Update Headwind on the server to 0.7.47 or later, then try again.")
    static let sessionTooShort = AppError.validationError(
        message: "This is too short to save. Headwind keeps sessions of one minute or more.")
}
