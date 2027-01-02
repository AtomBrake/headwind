import Foundation

/// For replies whose content the app doesn't need.
struct Ignored: Decodable, Sendable {}

/// The phone API (routes/api_v1.py): requests with a Bearer device token, JSON back. Used by the iPhone, and by the Watch with a token of its own.
struct APIClient: Sendable {
    /// The least /api/v1/ping `api` this app works with: 3, every activity at /api/v1/activities/<id> (Headwind 0.7.47-beta). The older
    /// /rides and /workouts paths are gone from the server, and this app no longer knows them. Session refuses to pair with an older server,
    /// and says so when one it's paired with turns out to be older.
    static let minimumAPI = 3

    let pairing: Pairing
    var urlSession: URLSession = .shared

    func get<T: Decodable & Sendable>(_ path: String, query: [URLQueryItem] = [], as type: T.Type = T.self) async throws(AppError) -> T {
        try await send(request(path, query: query), as: type)
    }

    /// POST a JSON body (e.g. /live). `timeout` is for a request that the server needs more than the usual 20 seconds to answer.
    func post<T: Decodable & Sendable>(_ path: String, query: [URLQueryItem] = [], json body: some Encodable, timeout: TimeInterval? = nil,
                                       as type: T.Type = T.self) async throws(AppError) -> T {
        var req = try jsonRequest(path, method: "POST", query: query, json: body)
        if let timeout { req.timeoutInterval = timeout }
        return try await send(req, as: type)
    }

    /// The request `post` sends, body and all.
    func postRequest(_ path: String, json body: some Encodable) throws(AppError) -> URLRequest {
        try jsonRequest(path, method: "POST", json: body)
    }

    /// A request with a JSON body, for any method (DELETE /live/share takes one).
    func jsonRequest(_ path: String, method: String, query: [URLQueryItem] = [], json body: some Encodable) throws(AppError) -> URLRequest {
        var req = request(path, method: method, query: query)
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        do {
            req.httpBody = try JSONEncoder().encode(body)
        } catch {
            throw .validationError(message: "The app could not make the request: \(error.localizedDescription)")
        }
        return req
    }

    func delete<T: Decodable & Sendable>(_ path: String, query: [URLQueryItem] = [], as type: T.Type = T.self) async throws(AppError) -> T {
        try await send(request(path, method: "DELETE", query: query), as: type)
    }

    /// PATCH a JSON body (e.g. a photo's caption).
    func patch<T: Decodable & Sendable>(_ path: String, query: [URLQueryItem] = [], json body: some Encodable, as type: T.Type = T.self) async throws(AppError) -> T {
        try await send(jsonRequest(path, method: "PATCH", query: query, json: body), as: type)
    }

    /// The bytes at a path, e.g. a photo (GET /api/v1/photos/<name>): the request needs the token, so an AsyncImage can't fetch it. Also any
    /// other request whose reply the caller reads itself, with `body` already encoded (FoodDiary's queue, a meal's photos).
    func data(_ path: String, method: String = "GET", query: [URLQueryItem] = [], body: Data? = nil, contentType: String = "application/json",
              timeout: TimeInterval? = nil) async throws(AppError) -> Data {
        var req = request(path, method: method, query: query)
        req.setValue("*/*", forHTTPHeaderField: "Accept")
        if let body {
            req.setValue(contentType, forHTTPHeaderField: "Content-Type")
            req.httpBody = body
        }
        if let timeout { req.timeoutInterval = timeout }
        let (data, http) = try await perform(req)
        guard (200..<300).contains(http.statusCode) else { throw Self.failure(http.statusCode, data) }
        return data
    }

    /// POST one file as multipart/form-data field `file` (e.g. a GPX to /rides), plus any plain form `fields`.
    func upload<T: Decodable & Sendable>(_ path: String, query: [URLQueryItem] = [], file: Data, filename: String, mimeType: String,
                                         fields: [String: String] = [:], as type: T.Type = T.self) async throws(AppError) -> T {
        try await send(uploadRequest(path, query: query, file: file, filename: filename, mimeType: mimeType, fields: fields), as: type)
    }

    /// The request `upload` sends, body and all.
    func uploadRequest(_ path: String, query: [URLQueryItem] = [], file: Data, filename: String, mimeType: String, fields: [String: String] = [:]) -> URLRequest {
        let form = Self.form(fields: fields, files: [FormFile(field: "file", name: filename, mimeType: mimeType, data: file)])
        var req = request(path, method: "POST", query: query)
        req.setValue(form.contentType, forHTTPHeaderField: "Content-Type")
        req.httpBody = form.body
        req.timeoutInterval = 120   // the server matches segments and fetches weather before it answers
        return req
    }

    struct FormFile: Sendable { var field: String, name: String, mimeType: String, data: Data }

    /// A multipart/form-data body, and the content type that goes with it.
    static func form(fields: [String: String], files: [FormFile]) -> (body: Data, contentType: String) {
        let boundary = "headwind-\(UUID().uuidString)"
        var body = Data()
        for (name, value) in fields.sorted(by: { $0.key < $1.key }) {
            body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(headerSafe(name))\"\r\n\r\n\(value)\r\n".utf8))
        }
        for file in files {
            body.append(Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"\(headerSafe(file.field))\"; filename=\"\(headerSafe(file.name))\"\r\n".utf8))
            body.append(Data("Content-Type: \(file.mimeType)\r\n\r\n".utf8))
            body.append(file.data)
            body.append(Data("\r\n".utf8))
        }
        body.append(Data("--\(boundary)--\r\n".utf8))
        return (body, "multipart/form-data; boundary=\(boundary)")
    }

    /// The same body in a file at `target`, with one `file` in it, for one too large to hold in memory (a video). Returns the content type.
    static func writeForm(fields: [String: String], file: URL, name: String, mimeType: String, to target: URL) throws -> String {
        let form = form(fields: fields, files: [FormFile(field: "file", name: name, mimeType: mimeType, data: Data())])
        let end = Data("\r\n--\(form.contentType.dropFirst("multipart/form-data; boundary=".count))--\r\n".utf8)     // what follows the file's bytes
        try form.body.dropLast(end.count).write(to: target)
        let from = try FileHandle(forReadingFrom: file), to = try FileHandle(forWritingTo: target)
        defer {
            try? from.close()
            try? to.close()
        }
        try to.seekToEnd()
        while let part = try from.read(upToCount: 1 << 20), !part.isEmpty { try to.write(contentsOf: part) }
        try to.write(contentsOf: end)
        return form.contentType
    }

    /// A ride's name goes into the multipart header as its filename: a quote or line break there would end the header early.
    static func headerSafe(_ s: String) -> String {
        String(s.unicodeScalars.filter { $0 != "\"" && $0 != "\\" && !CharacterSet.newlines.contains($0) && !CharacterSet.controlCharacters.contains($0) })
    }

    /// `path` is under /api/v1/, or from the server's root when it starts with "/": the nutrition endpoints, which take the same token.
    func request(_ path: String, method: String = "GET", query: [URLQueryItem] = []) -> URLRequest {
        var url = pairing.server.appending(path: path.hasPrefix("/") ? String(path.dropFirst()) : "api/v1/\(path)")
        if !query.isEmpty { url.append(queryItems: query) }
        var request = URLRequest(url: url)
        request.httpMethod = method
        if !pairing.token.isEmpty { request.setValue("Bearer \(pairing.token)", forHTTPHeaderField: "Authorization") }      // none yet while it pairs
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        request.timeoutInterval = 20
        return request
    }

    /// Send a request and hand back the reply whatever its status, for a caller that reads an error reply itself (LiveShare's 409).
    func perform(_ request: URLRequest) async throws(AppError) -> (Data, HTTPURLResponse) {
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await urlSession.data(for: request)
        } catch {
            throw .networkError(underlying: error)
        }
        guard let http = response as? HTTPURLResponse else { throw .unexpectedResponse }
        return (data, http)
    }

    private static func failure(_ status: Int, _ data: Data) -> AppError {
        status == 401 ? .unauthorised : .serverError(status: status, message: try? JSONDecoder().decode(ServerError.self, from: data).error)
    }

    func send<T: Decodable & Sendable>(_ request: URLRequest, as type: T.Type = T.self) async throws(AppError) -> T {
        let (data, http) = try await perform(request)
        return try Self.reply(data, status: http.statusCode, as: type)
    }

    /// A reply as `send` reads it, also for one that came back to a background session.
    static func reply<T: Decodable & Sendable>(_ data: Data, status: Int, as type: T.Type = T.self) throws(AppError) -> T {
        guard (200..<300).contains(status) else { throw failure(status, data) }
        do {
            return try JSONDecoder.headwind.decode(T.self, from: data)
        } catch {
            throw .unexpectedResponse
        }
    }
}

private struct ServerError: Decodable {
    let error: String
}

extension JSONDecoder {
    /// The API mixes snake_case envelope keys (water_ml) with camelCase row keys (foodName); this maps both onto Swift names.
    static var headwind: JSONDecoder {
        let decoder = JSONDecoder()
        decoder.keyDecodingStrategy = .convertFromSnakeCase
        return decoder
    }
}
