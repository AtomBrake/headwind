package io.github.atombrake.headwind.core

/**
 * Every error the app shows, each with a message fit for the user. The same cases as the iPhone app's AppError (ios/Shared/AppError.swift),
 * worded the same.
 */
sealed class AppError(override val message: String, cause: Throwable? = null) : Exception(message, cause) {
    /** The request never got an answer: offline, timeout, DNS, TLS. */
    class Network(cause: Throwable) : AppError(cause.message ?: "Could not connect to the server.", cause)

    /** Input the app can't accept, with the reason to show. */
    class Validation(message: String) : AppError(message)

    /** No server paired yet. */
    data object NotPaired : AppError("This phone is not paired with a Headwind server yet.")

    /** The server rejected this phone's token (revoked under Settings → Phones). */
    data object Unauthorised :
        AppError("The server does not accept the token of this phone now. Possibly it was revoked on your Headwind, in Settings → Phones. Pair again.")

    /** The server answered with an error status; [serverMessage] is its `{"error": …}` text when it sent one. */
    class Server(val status: Int, val serverMessage: String?) :
        AppError(serverMessage ?: "The server replied with an error (HTTP $status).")

    /** The reply wasn't the JSON Headwind sends (wrong address, or a login page or proxy in the way). */
    data object UnexpectedResponse : AppError(
        "The reply did not come from Headwind. Make sure that the address is correct, and that no login page or proxy blocks /api/v1/."
    )

    /** A file could not be written on this phone. */
    class Storage(cause: Throwable) : AppError("Headwind could not save on this phone: ${cause.message ?: "no reason given"}", cause)

    val isNetwork: Boolean get() = this is Network
    /** The server read what it was sent, and refuses it: the same again gets the same answer. */
    val isRejection: Boolean get() = this is Server && status in setOf(400, 413, 422)
    val isNotFound: Boolean get() = this is Server && status == 404

    companion object {
        val notAPairingLink = Validation(
            "That is not a pairing code from Headwind. On your server, open Settings → Phones and create a new pairing."
        )
        val missingServer = Validation("Enter your Headwind address, e.g. https://bike.example.com.")
        val insecureServer = Validation(
            "Headwind pairs only with https://. Use the address of your reverse proxy."
        )
        val badToken = Validation(
            "That token is not correct. A token starts with hw_. Headwind shows it one time, when you create a pairing."
        )
        val pairingStopped = Validation("You stopped the pairing.")
        val rideTooShort = Validation("There is not enough GPS data to save this ride. Before you start, wait for \"GPS ready\".")
        val sessionTooShort = Validation("This is too short to save. Headwind keeps sessions of one minute or more.")
        val serverTooOld = Validation(
            "This Headwind server is too old for this app. Update Headwind on the server to 0.7.47 or later, then try again."
        )
    }
}
