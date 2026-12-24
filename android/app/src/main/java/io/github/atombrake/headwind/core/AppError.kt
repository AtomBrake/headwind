package io.github.atombrake.headwind.core

/**
 * Every error the app shows, each with a message fit for the user. The same cases as the iPhone app's AppError (ios/Shared/AppError.swift),
 * worded the same.
 */
sealed class AppError(override val message: String) : Exception(message) {
    /** The request never got an answer: offline, timeout, DNS, TLS. */
    class Network(cause: Throwable) : AppError(cause.message ?: "Couldn't reach the server.")

    /** Input the app can't accept, with the reason to show. */
    class Validation(message: String) : AppError(message)

    /** No server paired yet. */
    data object NotPaired : AppError("This phone isn't paired with a Headwind server yet.")

    /** The server rejected this phone's token (revoked under Settings → Phones). */
    data object Unauthorised :
        AppError("The server no longer accepts this phone's token. It may have been revoked on your Headwind, under Settings → Phones. Pair again.")

    /** The server answered with an error status; [serverMessage] is its `{"error": …}` text when it sent one. */
    class Server(val status: Int, serverMessage: String?) :
        AppError(serverMessage ?: "The server answered with an error (HTTP $status).")

    /** The reply wasn't the JSON Headwind sends (wrong address, or a login page or proxy in the way). */
    data object UnexpectedResponse : AppError(
        "The server's reply wasn't what Headwind sends. Check the address, and that nothing (a login page, a proxy) sits in front of /api/v1/."
    )

    val isNetwork: Boolean get() = this is Network
    val isNotFound: Boolean get() = this is Server && status == 404

    companion object {
        val notAPairingLink = Validation(
            "That isn't a Headwind pairing code. On your server, open Settings → Phones and create a new pairing."
        )
        val missingServer = Validation("Enter your Headwind address, e.g. https://bike.example.com.")
        val insecureServer = Validation(
            "Headwind only pairs over https://. Use the address you reach it on through your reverse proxy."
        )
        val badToken = Validation(
            "That token doesn't look right. Tokens start with hw_ and are shown once when you create a pairing."
        )
        val serverTooOld = Validation(
            "This Headwind server is too old for this app. Update Headwind on the server to 0.7.47 or later, then try again."
        )
    }
}
