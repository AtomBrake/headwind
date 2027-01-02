package io.github.atombrake.headwind.core

import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.coroutineScope
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.serialization.DeserializationStrategy
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.serializer
import okhttp3.Call
import okhttp3.Callback
import okhttp3.HttpUrl.Companion.toHttpUrlOrNull
import okhttp3.MediaType
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.MultipartBody
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okio.BufferedSink
import okio.source
import java.io.File
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException

/**
 * The phone API (routes/api_v1.py): requests with a Bearer device token, JSON back. The Android side of ios/Shared/APIClient.swift.
 */
class ApiClient(val pairing: Pairing, private val http: OkHttpClient = shared) {

    suspend inline fun <reified T> get(path: String, query: Map<String, String> = emptyMap()): T = get(path, query, serializer<T>())

    suspend fun <T> get(path: String, query: Map<String, String>, strategy: DeserializationStrategy<T>): T {
        val (status, body) = perform(request(path, query))
        return reply(body, status, strategy)
    }

    /** The bytes at a path, e.g. a photo (GET /api/v1/photos/<name>), which needs the token. */
    suspend fun data(path: String, query: Map<String, String> = emptyMap()): ByteArray {
        val req = request(path, query).newBuilder().header("Accept", "*/*").build()
        val (status, body) = perform(req)
        if (status !in 200..299) throw failure(status, body)
        return body
    }

    /** A request of the food diary: JSON, or with photos a form. Its reply as it came, for the diary to keep a copy of. */
    suspend fun send(call: FoodCall): ByteArray {
        val fields = call.body
        val photos = call.photos
        val body = when {
            photos != null -> MultipartBody.Builder().setType(MultipartBody.FORM).apply {
                fields?.forEach { (key, value) -> addFormDataPart(key, value.jsonPrimitive.content) }
                photos.forEachIndexed { i, jpeg -> addFormDataPart("photo", "photo-${i + 1}.jpg", jpeg.toRequestBody("image/jpeg".toMediaType())) }
            }.build()
            fields != null -> fields.toString().toRequestBody("application/json".toMediaType())
            else -> null
        }
        val (status, reply) = perform(request(call.path, call.query).newBuilder().method(call.method, body).build(), call.timeoutS)
        if (status !in 200..299) throw failure(status, reply)
        return reply
    }

    /** [timeoutS] is for a request that the server needs more than the usual 20 seconds to answer. */
    suspend inline fun <reified T> post(path: String, body: JsonObject, timeoutS: Long? = null): T = post(path, body, serializer<T>(), timeoutS)

    suspend fun <T> post(path: String, body: JsonObject, strategy: DeserializationStrategy<T>, timeoutS: Long? = null): T {
        val request = request(path).newBuilder()
            .post(body.toString().toRequestBody("application/json".toMediaType()))
            .build()
        val (status, bytes) = perform(request, timeoutS)
        return reply(bytes, status, strategy)
    }

    suspend inline fun <reified T> patch(path: String, body: JsonObject): T = patch(path, body, serializer<T>())

    suspend fun <T> patch(path: String, body: JsonObject, strategy: DeserializationStrategy<T>): T {
        val request = request(path).newBuilder()
            .patch(body.toString().toRequestBody("application/json".toMediaType()))
            .build()
        val (status, bytes) = perform(request)
        return reply(bytes, status, strategy)
    }

    /** A request with a JSON body, whatever its method. */
    fun json(method: String, path: String, body: JsonObject): Request =
        request(path).newBuilder().method(method, body.toString().toRequestBody("application/json".toMediaType())).build()

    suspend inline fun <reified T> sendJson(method: String, path: String, body: JsonObject): T {
        val (status, bytes) = perform(json(method, path, body))
        return reply(bytes, status, serializer<T>())
    }

    suspend inline fun <reified T> delete(path: String): T = delete(path, serializer<T>())

    suspend fun <T> delete(path: String, strategy: DeserializationStrategy<T>): T {
        val (status, bytes) = perform(request(path).newBuilder().delete().build())
        return reply(bytes, status, strategy)
    }

    suspend inline fun <reified T> upload(
        path: String, bytes: ByteArray, filename: String, fields: Map<String, String> = emptyMap(), type: String = "image/jpeg", timeoutS: Long? = null,
    ): T = upload(path, bytes, filename, fields, serializer<T>(), type, timeoutS)

    suspend fun <T> upload(
        path: String, bytes: ByteArray, filename: String, fields: Map<String, String>,
        strategy: DeserializationStrategy<T>, type: String = "image/jpeg", timeoutS: Long? = null,
    ): T {
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .addFormDataPart("file", filename, bytes.toRequestBody(type.toMediaType()))
            .apply { fields.forEach { (key, value) -> addFormDataPart(key, value) } }
            .build()
        val (status, response) = perform(request(path).newBuilder().post(body).build(), timeoutS)
        return reply(response, status, strategy)
    }

    /** As [upload], from a file too large to have in memory. [sent] gets how much is gone, from 0 to 1, on the main thread. */
    suspend inline fun <reified T> uploadFile(
        path: String, file: File, filename: String, fields: Map<String, String>, type: String, timeoutS: Long, noinline sent: (Float) -> Unit,
    ): T = uploadFile(path, file, filename, fields, type, timeoutS, serializer<T>(), sent)

    suspend fun <T> uploadFile(
        path: String, file: File, filename: String, fields: Map<String, String>, type: String, timeoutS: Long,
        strategy: DeserializationStrategy<T>, sent: (Float) -> Unit,
    ): T = coroutineScope {
        val body = MultipartBody.Builder().setType(MultipartBody.FORM)
            .apply { fields.forEach { (key, value) -> addFormDataPart(key, value) } }
            .addFormDataPart("file", filename, FileBody(file, type.toMediaType()) { launch(Dispatchers.Main) { sent(it) } })
            .build()
        val (status, response) = perform(request(path).newBuilder().post(body).build(), timeoutS)
        reply(response, status, strategy)
    }

    /** A [path] is below /api/v1/; one that begins with / is from the server's root, as the nutrition endpoints are. */
    fun request(path: String, query: Map<String, String> = emptyMap()): Request {
        val url = "${pairing.server}${if (path.startsWith("/")) path else "/api/v1/$path"}".toHttpUrlOrNull()?.newBuilder()?.apply {
            query.forEach { (k, v) -> addQueryParameter(k, v) }
        }?.build() ?: throw AppError.missingServer
        return Request.Builder()
            .url(url)
            .apply { if (pairing.token.isNotEmpty()) header("Authorization", "Bearer ${pairing.token}") }        // none yet while it pairs
            .header("Accept", "application/json")
            .build()
    }

    /** Sends a request and hands back the status and body whatever the status. */
    suspend fun perform(request: Request, timeoutS: Long? = null): Pair<Int, ByteArray> = withContext(Dispatchers.IO) {
        try {
            (if (timeoutS == null) http else http.newBuilder().readTimeout(timeoutS, TimeUnit.SECONDS).build()).newCall(request).await().use { it.code to (it.body.bytes()) }
        } catch (e: IOException) {
            throw AppError.Network(e)
        }
    }

    companion object {
        /** The least /api/v1/ping `api` this app works with: 3, every activity at /api/v1/activities/<id> (Headwind 0.7.47-beta). */
        const val MINIMUM_API = 3

        val shared: OkHttpClient = OkHttpClient.Builder()
            .connectTimeout(20, TimeUnit.SECONDS)
            .readTimeout(20, TimeUnit.SECONDS)
            .build()

        val json = Json { ignoreUnknownKeys = true; explicitNulls = false; coerceInputValues = true }

        fun <T> reply(body: ByteArray, status: Int, strategy: DeserializationStrategy<T>): T {
            if (status !in 200..299) throw failure(status, body)
            return try {
                json.decodeFromJsonElement(strategy, camelCased(json.parseToJsonElement(body.decodeToString())))
            } catch (e: IllegalArgumentException) {   // SerializationException is one
                throw AppError.UnexpectedResponse
            }
        }

        fun failure(status: Int, body: ByteArray): AppError {
            if (status == 401) return AppError.Unauthorised
            val message = runCatching {
                (json.parseToJsonElement(body.decodeToString()) as JsonObject)["error"]?.jsonPrimitive?.content
            }.getOrNull()
            return AppError.Server(status, message)
        }

        /**
         * The API mixes snake_case envelope keys (water_ml) with camelCase row keys (foodName). Like iOS's convertFromSnakeCase, this turns
         * every snake_case key into camelCase and leaves the camelCase ones alone, so one Kotlin name fits both.
         */
        fun camelCased(element: JsonElement): JsonElement = when (element) {
            is JsonObject -> JsonObject(element.entries.associate { (k, v) -> camelCase(k) to camelCased(v) })
            is JsonArray -> JsonArray(element.map(::camelCased))
            else -> element
        }

        /** "water_ml" → "waterMl", as Swift's convertFromSnakeCase: the first word as it is, the others capitalised, and leading and
         * trailing underscores kept. */
        fun camelCase(key: String): String {
            if (!key.contains('_')) return key
            val core = key.trim('_')
            if (core.isEmpty()) return key
            val lead = key.takeWhile { it == '_' }
            val trail = key.takeLastWhile { it == '_' }
            val words = core.split('_').filter { it.isNotEmpty() }
            val joined = words.first() + words.drop(1).joinToString("") { w -> w.lowercase().replaceFirstChar { it.uppercase() } }
            return lead + joined + trail
        }
    }
}

/** Tells how much of the file is gone, each percent. */
private class FileBody(private val file: File, private val type: MediaType, private val sent: (Float) -> Unit) : RequestBody() {
    override fun contentType() = type
    override fun contentLength() = file.length()
    override fun writeTo(sink: BufferedSink) {
        val all = contentLength().coerceAtLeast(1)
        var gone = 0L
        var told = 0L
        file.source().use { source ->
            while (true) {
                val n = source.read(sink.buffer, 64 * 1024)
                if (n < 0) break
                sink.emitCompleteSegments()
                gone += n
                if (gone * 100 / all > told) {
                    told = gone * 100 / all
                    sent(gone.toFloat() / all)
                }
            }
        }
    }
}

private suspend fun Call.await(): Response = suspendCancellableCoroutine { cont ->
    enqueue(object : Callback {
        override fun onResponse(call: Call, response: Response) = cont.resume(response)
        override fun onFailure(call: Call, e: IOException) = cont.resumeWithException(e)
    })
    cont.invokeOnCancellation { cancel() }
}
