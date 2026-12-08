import Foundation
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif

/// Why a LAN list or zip was not handed to `ReadyZipImporter`.
///
/// The phone types `http://host:port`. Nothing is written into the library
/// here. A failed list or download leaves the destination file absent.
public enum LanTransferError: Error, Equatable, Sendable, LocalizedError {
    case invalidBaseURL(String)
    case timeout
    case badJSON(String)
    case http(status: Int, message: String)
    case notAZip
    case incomplete(String)
    case network(String)

    public var errorDescription: String? {
        switch self {
        case .invalidBaseURL(let message), .badJSON(let message), .http(_, let message), .incomplete(let message), .network(let message):
            return message
        case .timeout:
            return "连接超时。请确认 Mac 上的服务已经启动，并且手机和 Mac 在同一个局域网。"
        case .notAZip:
            return "下载的内容不是 zip 文件。没有写入资料库。"
        }
    }
}

/// One row of `GET /captures` (`list_captures.py --packable`, plus `download`).
public struct LanCaptureEntry: Equatable, Sendable {
    public var name: String
    public var status: String?
    public var splatVersion: String?
    public var packable: Bool
    public var download: String

    public init(name: String, status: String?, splatVersion: String?, packable: Bool, download: String) {
        self.name = name
        self.status = status
        self.splatVersion = splatVersion
        self.packable = packable
        self.download = download
    }
}

extension LanCaptureEntry: Decodable {
    private enum Key: String, CodingKey {
        case name, status, splatVersion, packable, download
    }

    public init(from decoder: Decoder) throws {
        let container = try decoder.container(keyedBy: Key.self)
        name = try container.decode(String.self, forKey: .name)
        status = try container.decodeIfPresent(String.self, forKey: .status)
        splatVersion = try container.decodeIfPresent(String.self, forKey: .splatVersion)
        packable = try container.decode(Bool.self, forKey: .packable)
        download = try container.decode(String.self, forKey: .download)
    }
}

/// `POST /captures` success body: the capture directory the Mac unpacked.
public struct LanUploadReceipt: Equatable, Sendable {
    public var name: String
    public var path: String

    public init(name: String, path: String) {
        self.name = name
        self.path = path
    }
}

/// Fetch a packable list and download one ready zip from `serve_captures_http.py`.
///
/// The base URL is the server root (`http://host:port`), typed by the user.
/// This type does not browse Bonjour. Download writes `destination` only after
/// the response is HTTP 200, the byte count matches Content-Length when that
/// header is present, and the body starts with a zip local-file signature.
/// Any other outcome throws and does not create `destination`.
/// `uploadShareZip` posts a Share zip to the same server. It does not write a library folder.
public enum LanTransfer {
    public static let defaultListTimeout: TimeInterval = 20
    public static let defaultDownloadTimeout: TimeInterval = 180
    /// A Share zip can be large. The phone waits this long for the Mac to unpack it.
    public static let defaultUploadTimeout: TimeInterval = 300
    private static let maxListBytes = 2_000_000
    private static let redirectGate = RedirectGate()

    /// Accept `http://host:port` or the same URL with a trailing `/captures`.
    /// `https` is accepted so a typed URL is not rewritten. The server itself is plaintext HTTP.
    public static func parseBaseURL(_ raw: String) throws -> URL {
        let text = raw.trimmingCharacters(in: .whitespacesAndNewlines)
        guard let components = URLComponents(string: text), let scheme = components.scheme?.lowercased() else {
            throw LanTransferError.invalidBaseURL("地址需要以 http:// 开头，例如 http://192.168.1.10:8787。")
        }
        guard scheme == "http" || scheme == "https" else {
            throw LanTransferError.invalidBaseURL("地址需要以 http:// 开头，例如 http://192.168.1.10:8787。")
        }
        if components.user != nil || components.password != nil {
            throw LanTransferError.invalidBaseURL("地址里不要写用户名或密码。这个服务没有登录。")
        }
        guard let host = components.host, !host.isEmpty else {
            throw LanTransferError.invalidBaseURL("地址里需要主机名或 IP，例如 http://192.168.1.10:8787。")
        }
        if let port = components.port, port < 1 || port > 65535 {
            throw LanTransferError.invalidBaseURL("端口需要在 1 到 65535 之间。")
        }
        if components.query != nil || components.fragment != nil {
            throw LanTransferError.invalidBaseURL("请只填写 http://主机:端口，不要带查询参数。")
        }
        var path = components.path
        if path.count > 1, path.hasSuffix("/") { path.removeLast() }
        if path == "/captures" { path = "" }
        if path != "" && path != "/" {
            throw LanTransferError.invalidBaseURL("请填写服务根地址（http://主机:端口），不要带别的路径。")
        }
        var out = URLComponents()
        out.scheme = scheme
        out.host = host
        out.port = components.port
        guard let url = out.url else {
            throw LanTransferError.invalidBaseURL("这个地址无法使用。请填写 http://主机:端口。")
        }
        return url
    }

    /// One directory name the server will treat as a single path component.
    public static func isSafeCaptureName(_ name: String) -> Bool {
        if name.isEmpty || name == "." || name == ".." || name.hasPrefix(".") { return false }
        if name.count > 255 { return false }
        if name.contains("/") || name.contains("\\") || name.contains("\0") { return false }
        if name.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7F }) { return false }
        return true
    }

    /// `/captures/<percent-encoded name>.zip`, matching the server's `download` field.
    public static func expectedDownloadPath(forName name: String) -> String? {
        guard isSafeCaptureName(name) else { return nil }
        var allowed = CharacterSet()
        allowed.insert(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        guard let encoded = name.addingPercentEncoding(withAllowedCharacters: allowed) else { return nil }
        return "/captures/\(encoded).zip"
    }

    public static func allowRedirect(from: URL, to: URL) -> Bool {
        guard let fromScheme = from.scheme?.lowercased(), let toScheme = to.scheme?.lowercased() else { return false }
        guard (fromScheme == "http" || fromScheme == "https"), (toScheme == "http" || toScheme == "https") else { return false }
        guard let fromHost = from.host?.lowercased(), let toHost = to.host?.lowercased(), fromHost == toHost else { return false }
        let fromPort = from.port ?? (fromScheme == "https" ? 443 : 80)
        let toPort = to.port ?? (toScheme == "https" ? 443 : 80)
        return fromPort == toPort
    }

    public static func decodeList(_ data: Data) throws -> [LanCaptureEntry] {
        if data.count > maxListBytes {
            throw LanTransferError.badJSON("列表太大。没有写入资料库。")
        }
        let decoded: [LanCaptureEntry]
        do {
            decoded = try JSONDecoder().decode([LanCaptureEntry].self, from: data)
        } catch {
            throw LanTransferError.badJSON("列表不是合法的 JSON。没有写入资料库。")
        }
        var rows: [LanCaptureEntry] = []
        for entry in decoded {
            guard isSafeCaptureName(entry.name) else {
                throw LanTransferError.badJSON("列表里有不能下载的名字。没有写入资料库。")
            }
            guard entry.packable else {
                throw LanTransferError.badJSON("列表里有不可打包的捕获（\(clip(entry.name))）。没有写入资料库。")
            }
            guard let expected = expectedDownloadPath(forName: entry.name), entry.download == expected else {
                throw LanTransferError.badJSON("「\(clip(entry.name))」的下载路径不对。没有写入资料库。")
            }
            rows.append(entry)
        }
        return rows
    }

    public static func fetchList(base: URL, timeout: TimeInterval = defaultListTimeout) async throws -> [LanCaptureEntry] {
        let url = try endpoint(base: base, path: "/captures")
        let file = try await transfer(url: url, timeout: timeout)
        defer { try? FileManager.default.removeItem(at: file.url) }
        if file.status != 200 {
            throw LanTransferError.http(status: file.status, message: readableMessage(file: file.url, status: file.status))
        }
        let data = try readPrefix(of: file.url, limit: maxListBytes + 1)
        return try decodeList(data)
    }

    /// Copy a ready zip to `destination`. On failure `destination` is not created.
    public static func downloadZip(
        base: URL,
        name: String,
        to destination: URL,
        timeout: TimeInterval = defaultDownloadTimeout
    ) async throws {
        guard isSafeCaptureName(name), let path = expectedDownloadPath(forName: name) else {
            throw LanTransferError.badJSON("捕获名字不能下载。没有写入资料库。")
        }
        if itemExists(at: destination) {
            throw LanTransferError.incomplete("下载目标已存在，已取消，没有覆盖它。")
        }
        let url = try endpoint(base: base, path: path)
        let file = try await transfer(url: url, timeout: timeout)
        defer { try? FileManager.default.removeItem(at: file.url) }
        if file.status != 200 {
            throw LanTransferError.http(status: file.status, message: readableMessage(file: file.url, status: file.status))
        }
        try checkLength(file)
        try checkZipMagic(file.url)
        do {
            try FileManager.default.moveItem(at: file.url, to: destination)
        } catch {
            try? FileManager.default.removeItem(at: destination)
            throw LanTransferError.incomplete("无法保存 zip：\(error.localizedDescription)。没有写入资料库。")
        }
    }

    /// POST `file` to `{base}/captures` as a raw Share zip.
    ///
    /// The file is the same archive the Share sheet builds. The request sets
    /// `Content-Type: application/zip` and a Content-Disposition filename so a
    /// flat zip keeps that capture name. A wrapper folder inside the zip still
    /// wins, matching `unpack_capture_zip.py`. This method does not write a
    /// library folder. A refused upload throws; the Mac removes its temp files.
    public static func uploadShareZip(
        base: URL,
        file: URL,
        timeout: TimeInterval = defaultUploadTimeout
    ) async throws -> LanUploadReceipt {
        let url = try endpoint(base: base, path: "/captures")
        guard itemExists(at: file) else {
            throw LanTransferError.incomplete("找不到要上传的 Share.zip。")
        }
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        config.timeoutIntervalForResource = timeout
        config.urlCache = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        let session = URLSession(configuration: config, delegate: redirectGate, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("application/zip", forHTTPHeaderField: "Content-Type")
        request.setValue(contentDisposition(filename: file.lastPathComponent), forHTTPHeaderField: "Content-Disposition")
        request.setValue("close", forHTTPHeaderField: "Connection")
        let data: Data
        let response: URLResponse
        do {
            (data, response) = try await session.upload(for: request, fromFile: file)
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as URLError {
            throw map(error)
        } catch {
            throw LanTransferError.network("网络错误：\(error.localizedDescription)")
        }
        guard let http = response as? HTTPURLResponse else {
            throw LanTransferError.network("服务器没有返回 HTTP 响应。")
        }
        if http.statusCode != 200 && http.statusCode != 201 {
            throw LanTransferError.http(
                status: http.statusCode,
                message: readableUploadMessage(data: data, status: http.statusCode)
            )
        }
        return try decodeUpload(data)
    }

    /// `Content-Disposition` for a Share zip. ASCII names are quoted. Anything
    /// else is sent as `filename*` so a slash or a quote is not smuggled into the header.
    public static func contentDisposition(filename: String) -> String {
        let base = URL(fileURLWithPath: filename).lastPathComponent
        let quotedOK = !base.isEmpty && base.unicodeScalars.allSatisfy { scalar in
            let value = scalar.value
            return value >= 0x20 && value < 0x7F && scalar != "\"" && scalar != "\\" && scalar != ";"
        }
        if quotedOK {
            return "attachment; filename=\"\(base)\""
        }
        var allowed = CharacterSet()
        allowed.insert(charactersIn: "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-._~")
        let encoded = base.addingPercentEncoding(withAllowedCharacters: allowed) ?? "share.zip"
        return "attachment; filename=\"share.zip\"; filename*=UTF-8''\(encoded)"
    }

    /// Decode the Mac's `{"name","path"}` body. Does not look at zip bytes.
    public static func decodeUpload(_ data: Data) throws -> LanUploadReceipt {
        if data.count > 64_000 {
            throw LanTransferError.badJSON("Mac 的响应太大。请到 Mac 上查看 captures 目录。")
        }
        let decoded: UploadBody
        do {
            decoded = try JSONDecoder().decode(UploadBody.self, from: data)
        } catch {
            throw LanTransferError.badJSON("Mac 没有返回捕获路径。")
        }
        let path = decoded.path.trimmingCharacters(in: .whitespacesAndNewlines)
        guard isSafeCaptureName(decoded.name),
              path.hasPrefix("/"),
              !path.contains("\n"),
              !path.contains("\r"),
              !path.contains("\0")
        else {
            throw LanTransferError.badJSON("Mac 返回的捕获路径不能使用。")
        }
        return LanUploadReceipt(name: decoded.name, path: path)
    }

    private struct UploadBody: Decodable {
        var name: String
        var path: String
    }

    private static func endpoint(base: URL, path: String) throws -> URL {
        guard var components = URLComponents(url: base, resolvingAgainstBaseURL: false) else {
            throw LanTransferError.invalidBaseURL("这个地址无法使用。请填写 http://主机:端口。")
        }
        components.path = path
        components.query = nil
        components.fragment = nil
        guard let url = components.url else {
            throw LanTransferError.invalidBaseURL("这个地址无法使用。请填写 http://主机:端口。")
        }
        return url
    }

    private struct FetchedFile {
        var url: URL
        var status: Int
        var expectedLength: Int?
    }

    private static func transfer(url: URL, timeout: TimeInterval) async throws -> FetchedFile {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        config.timeoutIntervalForResource = timeout
        config.urlCache = nil
        config.requestCachePolicy = .reloadIgnoringLocalCacheData
        let session = URLSession(configuration: config, delegate: redirectGate, delegateQueue: nil)
        defer { session.finishTasksAndInvalidate() }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.setValue("close", forHTTPHeaderField: "Connection")
        let tmp: URL
        let response: URLResponse
        do {
            (tmp, response) = try await session.download(for: request)
        } catch is CancellationError {
            throw CancellationError()
        } catch let error as URLError {
            throw map(error)
        } catch {
            throw LanTransferError.network("网络错误：\(error.localizedDescription)")
        }
        let owned = FileManager.default.temporaryDirectory.appendingPathComponent("splatty-lan-body-\(UUID().uuidString).bin")
        do {
            try FileManager.default.copyItem(at: tmp, to: owned)
        } catch {
            throw LanTransferError.network("无法保存下载内容。没有写入资料库。")
        }
        guard let http = response as? HTTPURLResponse else {
            try? FileManager.default.removeItem(at: owned)
            throw LanTransferError.network("服务器没有返回 HTTP 响应。没有写入资料库。")
        }
        return FetchedFile(url: owned, status: http.statusCode, expectedLength: contentLength(http))
    }

    private static func map(_ error: URLError) -> Error {
        switch error.code {
        case .cancelled:
            return CancellationError()
        case .timedOut:
            return LanTransferError.timeout
        case .cannotConnectToHost, .cannotFindHost, .networkConnectionLost, .notConnectedToInternet, .dnsLookupFailed, .cannotLoadFromNetwork:
            return LanTransferError.network("连不上这个地址。请确认 Mac 上的服务已启动，手机和 Mac 在同一局域网，地址是 http://主机:端口。")
        case .badURL, .unsupportedURL:
            return LanTransferError.invalidBaseURL("地址需要以 http:// 开头，例如 http://192.168.1.10:8787。")
        default:
            return LanTransferError.network("网络错误：\(error.localizedDescription)")
        }
    }

    private static func contentLength(_ response: HTTPURLResponse) -> Int? {
        guard let header = response.value(forHTTPHeaderField: "Content-Length") else { return nil }
        let trimmed = header.trimmingCharacters(in: .whitespaces)
        guard let value = Int(trimmed), value >= 0 else { return nil }
        return value
    }

    private static func checkLength(_ file: FetchedFile) throws {
        let size = byteSize(file.url)
        if let expected = file.expectedLength, expected != size {
            throw LanTransferError.incomplete("下载不完整（收到 \(size) 字节，服务器声明 \(expected)）。没有写入资料库。")
        }
    }

    private static func checkZipMagic(_ url: URL) throws {
        let prefix = try readPrefix(of: url, limit: 2)
        guard prefix.count >= 2, prefix.starts(with: Data("PK".utf8)) else {
            throw LanTransferError.notAZip
        }
    }

    private static func readPrefix(of url: URL, limit: Int) throws -> Data {
        do {
            let handle = try FileHandle(forReadingFrom: url)
            defer { try? handle.close() }
            return try handle.read(upToCount: limit) ?? Data()
        } catch let error as LanTransferError {
            throw error
        } catch {
            throw LanTransferError.network("无法读取下载内容。没有写入资料库。")
        }
    }

    private static func byteSize(_ url: URL) -> Int {
        let attrs = try? FileManager.default.attributesOfItem(atPath: url.path)
        if let number = attrs?[.size] as? NSNumber { return number.intValue }
        if let number = attrs?[.size] as? Int { return number }
        if let number = attrs?[.size] as? UInt64 { return Int(number) }
        return 0
    }

    private static func readableUploadMessage(data: Data, status: Int) -> String {
        let prefix = data.prefix(2048)
        if prefix.contains(0) || String(data: prefix, encoding: .utf8) == nil {
            return "服务器返回 HTTP \(status)，内容不是可读文本。没有在 Mac 上留下这次上传。"
        }
        let text = String(decoding: prefix, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty {
            return "服务器返回 HTTP \(status)，没有可读说明。没有在 Mac 上留下这次上传。"
        }
        let flat = text.replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\r", with: " ")
        let clipped = flat.count > 400 ? String(flat.prefix(400)) + "…" : flat
        return "服务器拒绝了这次上传（HTTP \(status)）。\(clipped)"
    }

    private static func readableMessage(file: URL, status: Int) -> String {
        let data: Data
        do {
            data = try readPrefix(of: file, limit: 2048)
        } catch {
            return "服务器返回 HTTP \(status)，没有可读说明。没有写入资料库。"
        }
        if data.contains(0) || String(data: data, encoding: .utf8) == nil {
            return "服务器返回 HTTP \(status)，内容不是可读文本。没有写入资料库。"
        }
        let text = String(decoding: data, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        if text.isEmpty {
            return "服务器返回 HTTP \(status)，没有可读说明。没有写入资料库。"
        }
        let flat = text.replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\r", with: " ")
        let clipped = flat.count > 400 ? String(flat.prefix(400)) + "…" : flat
        return "服务器拒绝了这个捕获（HTTP \(status)）。\(clipped)"
    }

    private static func clip(_ text: String) -> String {
        let flat = text.replacingOccurrences(of: "\n", with: " ").replacingOccurrences(of: "\r", with: " ")
        if flat.count > 80 { return String(flat.prefix(80)) + "…" }
        return flat
    }

    private static func itemExists(at url: URL) -> Bool {
        (try? FileManager.default.attributesOfItem(atPath: url.path)) != nil
    }
}

private final class RedirectGate: NSObject, URLSessionTaskDelegate, @unchecked Sendable {
    /// The loader calls this completion-handler method. The async variant is not
    /// invoked by the Linux URLSession, so refusing here is what stops a redirect.
    func urlSession(
        _ session: URLSession,
        task: URLSessionTask,
        willPerformHTTPRedirection response: HTTPURLResponse,
        newRequest request: URLRequest,
        completionHandler: @escaping (URLRequest?) -> Void
    ) {
        guard let from = task.originalRequest?.url, let to = request.url, LanTransfer.allowRedirect(from: from, to: to) else {
            completionHandler(nil)
            return
        }
        completionHandler(request)
    }
}
