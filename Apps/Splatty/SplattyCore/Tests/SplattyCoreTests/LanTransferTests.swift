import Foundation
import XCTest
#if canImport(FoundationNetworking)
import FoundationNetworking
#endif
@testable import SplattyCore

final class LanTransferTests: XCTestCase {
    private let ply = Data("ply\nformat ascii 1.0\ncomment splatty-fixture\nelement vertex 0\nproperty float x\nend_header\n".utf8)
    private var children: [Process] = []

    override func tearDown() {
        for process in children where process.isRunning {
            process.terminate()
        }
        children.removeAll()
        super.tearDown()
    }

    func testParseBaseURLAcceptsRootAndStripsCaptures() throws {
        let plain = try LanTransfer.parseBaseURL("  http://192.168.1.10:8787  ")
        XCTAssertEqual(plain.scheme, "http")
        XCTAssertEqual(plain.host, "192.168.1.10")
        XCTAssertEqual(plain.port, 8787)
        XCTAssertEqual(plain.path, "")

        let withList = try LanTransfer.parseBaseURL("http://127.0.0.1:8787/captures/")
        XCTAssertEqual(withList.host, "127.0.0.1")
        XCTAssertEqual(withList.port, 8787)
        XCTAssertEqual(withList.path, "")

        let https = try LanTransfer.parseBaseURL("https://mac.local")
        XCTAssertEqual(https.scheme, "https")
        XCTAssertEqual(https.host, "mac.local")
        XCTAssertNil(https.port)
    }

    func testParseBaseURLRejectsUnsafeForms() {
        let rejected = [
            "",
            "192.168.1.10:8787",
            "ftp://192.168.1.10/captures",
            "http://user:secret@192.168.1.10:8787",
            "http://192.168.1.10:8787/other",
            "http://192.168.1.10:8787/captures/foo.zip",
            "http://192.168.1.10:8787?x=1",
            "file:///tmp/captures",
        ]
        for text in rejected {
            XCTAssertThrowsError(try LanTransfer.parseBaseURL(text), text) { error in
                guard case LanTransferError.invalidBaseURL(let message) = error else {
                    return XCTFail("\(text) -> \(error)")
                }
                XCTAssertFalse(message.isEmpty, text)
                XCTAssertFalse(message.contains("secret"), text)
            }
        }
    }

    func testDownloadPathMatchesServerEncoding() {
        XCTAssertEqual(
            LanTransfer.expectedDownloadPath(forName: "20261017_pikachu_k7m2qx"),
            "/captures/20261017_pikachu_k7m2qx.zip"
        )
        XCTAssertEqual(LanTransfer.expectedDownloadPath(forName: "ready figure"), "/captures/ready%20figure.zip")
        XCTAssertEqual(LanTransfer.expectedDownloadPath(forName: "皮卡丘"), "/captures/%E7%9A%AE%E5%8D%A1%E4%B8%98.zip")
        XCTAssertNil(LanTransfer.expectedDownloadPath(forName: "../x"))
        XCTAssertNil(LanTransfer.expectedDownloadPath(forName: ".hidden"))
        XCTAssertNil(LanTransfer.expectedDownloadPath(forName: "a/b"))
    }

    func testRedirectStaysOnTheSameHostAndPort() throws {
        let from = try XCTUnwrap(URL(string: "http://192.168.1.10:8787/captures"))
        XCTAssertTrue(LanTransfer.allowRedirect(from: from, to: try XCTUnwrap(URL(string: "http://192.168.1.10:8787/captures/a.zip"))))
        XCTAssertFalse(LanTransfer.allowRedirect(from: from, to: try XCTUnwrap(URL(string: "http://10.0.0.8:8787/captures/a.zip"))))
        XCTAssertFalse(LanTransfer.allowRedirect(from: from, to: try XCTUnwrap(URL(string: "http://192.168.1.10:9/captures/a.zip"))))
        XCTAssertFalse(LanTransfer.allowRedirect(from: from, to: try XCTUnwrap(URL(string: "file:///tmp/a.zip"))))
    }

    func testDecodeListRequiresPackableDownloadPath() throws {
        let payload = """
        [
          {
            "name": "20261017_pikachu_k7m2qx",
            "status": "ready",
            "splatVersion": "v001",
            "captureMode": "orbit",
            "hasCanonicalPly": true,
            "packable": true,
            "path": "/tmp/captures/20261017_pikachu_k7m2qx",
            "error": null,
            "download": "/captures/20261017_pikachu_k7m2qx.zip"
          }
        ]
        """.data(using: .utf8)!
        let rows = try LanTransfer.decodeList(payload)
        XCTAssertEqual(rows.count, 1)
        XCTAssertEqual(rows[0].name, "20261017_pikachu_k7m2qx")
        XCTAssertEqual(rows[0].status, "ready")
        XCTAssertEqual(rows[0].splatVersion, "v001")
        XCTAssertTrue(rows[0].packable)

        XCTAssertThrowsError(try LanTransfer.decodeList(Data("not-json".utf8))) { error in
            guard case LanTransferError.badJSON(let message) = error else { return XCTFail("\(error)") }
            XCTAssertTrue(message.contains("JSON"))
        }
        let mismatched = Data(#"[{"name":"cap","status":"ready","splatVersion":"v001","packable":true,"download":"http://evil/cap.zip"}]"#.utf8)
        XCTAssertThrowsError(try LanTransfer.decodeList(mismatched)) { error in
            guard case LanTransferError.badJSON = error else { return XCTFail("\(error)") }
        }
        let unpackable = Data(#"[{"name":"cap","packable":false,"download":"/captures/cap.zip"}]"#.utf8)
        XCTAssertThrowsError(try LanTransfer.decodeList(unpackable)) { error in
            guard case LanTransferError.badJSON = error else { return XCTFail("\(error)") }
        }
    }

    func testServerListDownloadsAndImporterKeepsSameNamePolicy() async throws {
        let root = try makeRoot()
        let captures = root.appendingPathComponent("captures", isDirectory: true)
        let folder = "20261017_pikachu_k7m2qx"
        try writeCapture(captures, name: folder, raw: true, cover: true)
        try writeCapture(captures, name: "皮卡丘")
        try writeCapture(captures, name: "cd_album", status: "captured", mode: "cd_faces", version: nil, ply: false)
        try writeCapture(captures, name: "processing_figure", status: "processing")
        let library = root.appendingPathComponent("Splatty", isDirectory: true)
        try FileManager.default.createDirectory(at: library, withIntermediateDirectories: true)
        let marker = library.appendingPathComponent("keep-me/marker.txt")
        try FileManager.default.createDirectory(at: marker.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("still-here".utf8).write(to: marker)

        let base = try start(script: repoRoot().appendingPathComponent("Mac/train/serve_captures_http.py"), arguments: [captures.path, "--host", "127.0.0.1", "--port", "0"])
        let rows = try await LanTransfer.fetchList(base: base)
        XCTAssertEqual(rows.map(\.name), [folder, "皮卡丘"])
        XCTAssertEqual(rows[0].status, "ready")
        XCTAssertEqual(rows[0].splatVersion, "v001")
        XCTAssertTrue(rows[0].packable)
        XCTAssertEqual(rows[0].download, "/captures/\(folder).zip")
        XCTAssertEqual(rows[1].download, "/captures/%E7%9A%AE%E5%8D%A1%E4%B8%98.zip")

        let rejected = root.appendingPathComponent("rejected.zip")
        do {
            try await LanTransfer.downloadZip(base: base, name: "cd_album", to: rejected)
            XCTFail("cd_faces should not download")
        } catch let error as LanTransferError {
            guard case .http(let status, let message) = error else { return XCTFail("\(error)") }
            XCTAssertEqual(status, 422)
            XCTAssertTrue(message.contains("cd_faces"), message)
            XCTAssertFalse(FileManager.default.fileExists(atPath: rejected.path))
        }
        XCTAssertEqual(try Data(contentsOf: marker), Data("still-here".utf8))
        XCTAssertEqual(try childNames(library), ["keep-me"])

        let zip = root.appendingPathComponent("ready.zip")
        try await LanTransfer.downloadZip(base: base, name: folder, to: zip)
        let imported = try ReadyZipImporter.importArchive(at: zip, into: library)
        XCTAssertEqual(imported.folder, folder)
        XCTAssertEqual(imported.meta.name, "皮卡丘")
        XCTAssertEqual(imported.meta.status, .ready)
        XCTAssertEqual(imported.meta.splatVersion, "v001")
        XCTAssertFalse(imported.replacedExisting)
        let capture = library.appendingPathComponent(folder)
        XCTAssertEqual(try Data(contentsOf: capture.appendingPathComponent("splat/v001/splat.ply")), ply)
        XCTAssertEqual(try Data(contentsOf: capture.appendingPathComponent("cover.jpg")), Data("cover-bytes".utf8))
        XCTAssertFalse(FileManager.default.fileExists(atPath: capture.appendingPathComponent("raw").path))
        XCTAssertEqual(try Data(contentsOf: marker), Data("still-here".utf8))

        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library)) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .alreadyExists(folder: folder, name: "皮卡丘"))
        }
        XCTAssertEqual(try Data(contentsOf: capture.appendingPathComponent("splat/v001/splat.ply")), ply)
        let replaced = try ReadyZipImporter.importArchive(at: zip, into: library, replaceExisting: true)
        XCTAssertTrue(replaced.replacedExisting)
        XCTAssertEqual(try childNames(library), [folder, "keep-me"])
    }

    func testTimeoutBadJSONNotAZipAndRedirectDoNotCreateTheFile() async throws {
        let root = try makeRoot()
        let destination = root.appendingPathComponent("should-not-exist.zip")

        let stall = try start(script: try writePy(root, name: "stall.py", body: """
        import socket, time
        s = socket.socket()
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind(("127.0.0.1", 0))
        s.listen(1)
        print(f"listening on http://127.0.0.1:{s.getsockname()[1]}/captures", flush=True)
        conn, _ = s.accept()
        time.sleep(30)
        """), arguments: [])
        do {
            _ = try await LanTransfer.fetchList(base: stall, timeout: 1)
            XCTFail("stall should time out")
        } catch let error as LanTransferError {
            guard case .timeout = error else { return XCTFail("\(error)") }
            XCTAssertFalse((error.errorDescription ?? "").isEmpty)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path))

        let bad = try start(script: try writePy(root, name: "badjson.py", body: serverScript(body: "not-json", contentType: "application/json")), arguments: [])
        do {
            _ = try await LanTransfer.fetchList(base: bad, timeout: 5)
            XCTFail("bad json should fail")
        } catch let error as LanTransferError {
            guard case .badJSON(let message) = error else { return XCTFail("\(error)") }
            XCTAssertTrue(message.contains("JSON"), message)
        }

        let text = try start(script: try writePy(root, name: "notzip.py", body: serverScript(body: "hello", contentType: "text/plain")), arguments: [])
        do {
            try await LanTransfer.downloadZip(base: text, name: "cap", to: destination, timeout: 5)
            XCTFail("plain text should not become a zip")
        } catch let error as LanTransferError {
            guard case .notAZip = error else { return XCTFail("\(error)") }
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path))

        let redirect = try start(script: try writePy(root, name: "redirect.py", body: """
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header("Location", "http://127.0.0.1:9/captures/nope.zip")
                self.send_header("Content-Length", "0")
                self.end_headers()
            def log_message(self, fmt, *args):
                return
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        print(f"listening on http://127.0.0.1:{httpd.server_address[1]}/captures", flush=True)
        httpd.serve_forever()
        """), arguments: [])
        do {
            try await LanTransfer.downloadZip(base: redirect, name: "cap", to: destination, timeout: 5)
            XCTFail("redirect should not be saved")
        } catch let error as LanTransferError {
            guard case .http(let status, _) = error else { return XCTFail("\(error)") }
            XCTAssertEqual(status, 302)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: destination.path))
    }

    func testContentDispositionAndUploadReceipt() throws {
        XCTAssertEqual(
            LanTransfer.contentDisposition(filename: "20261017_demo_ab12cd.zip"),
            "attachment; filename=\"20261017_demo_ab12cd.zip\""
        )
        let quoted = LanTransfer.contentDisposition(filename: "a\"b.zip")
        XCTAssertTrue(quoted.contains("filename*=UTF-8''"))
        XCTAssertFalse(quoted.contains("a\"b"))

        let receipt = try LanTransfer.decodeUpload(Data(#"{"name":"20261017_demo_ab12cd","path":"/tmp/captures/20261017_demo_ab12cd"}"#.utf8))
        XCTAssertEqual(receipt.name, "20261017_demo_ab12cd")
        XCTAssertEqual(receipt.path, "/tmp/captures/20261017_demo_ab12cd")
        XCTAssertThrowsError(try LanTransfer.decodeUpload(Data(#"{"name":"../x","path":"/tmp/x"}"#.utf8)))
        XCTAssertThrowsError(try LanTransfer.decodeUpload(Data("not-json".utf8))) { error in
            guard case LanTransferError.badJSON(let message) = error else { return XCTFail("\(error)") }
            XCTAssertTrue(message.contains("路径"))
        }
    }

    func testUploadShareZipPublishesAndRejectionLeavesTheParentEmpty() async throws {
        let root = try makeRoot()
        let captures = root.appendingPathComponent("captures", isDirectory: true)
        try FileManager.default.createDirectory(at: captures, withIntermediateDirectories: true)
        let folder = "20261017_demo_ab12cd"
        let zip = root.appendingPathComponent("\(folder).zip")
        try writeShareZip(at: zip, folder: folder)
        let base = try start(
            script: repoRoot().appendingPathComponent("Mac/train/serve_captures_http.py"),
            arguments: [captures.path, "--host", "127.0.0.1", "--port", "0"]
        )
        let receipt = try await LanTransfer.uploadShareZip(base: base, file: zip, timeout: 20)
        XCTAssertEqual(receipt.name, folder)
        XCTAssertTrue(receipt.path.hasSuffix("/" + folder), receipt.path)
        let capture = URL(fileURLWithPath: receipt.path)
        XCTAssertTrue(FileManager.default.fileExists(atPath: capture.appendingPathComponent("transforms.json").path))
        XCTAssertTrue(FileManager.default.fileExists(atPath: capture.appendingPathComponent("raw/frame_00001.jpg").path))
        XCTAssertEqual(try childNames(captures), [folder])

        let bad = root.appendingPathComponent("not-a-zip.zip")
        try Data("NOT_A_ZIP_SENTINEL".utf8).write(to: bad)
        do {
            _ = try await LanTransfer.uploadShareZip(base: base, file: bad, timeout: 20)
            XCTFail("a non-zip should be refused")
        } catch let error as LanTransferError {
            guard case .http(let status, let message) = error else { return XCTFail("\(error)") }
            XCTAssertEqual(status, 400)
            XCTAssertTrue(message.contains("error:"), message)
            XCTAssertFalse(message.contains("NOT_A_ZIP_SENTINEL"), message)
        }
        XCTAssertEqual(try childNames(captures), [folder])

        let cd = root.appendingPathComponent("cd_album.zip")
        try writeShareZip(at: cd, folder: "cd_album", mode: "cd_faces")
        do {
            _ = try await LanTransfer.uploadShareZip(base: base, file: cd, timeout: 20)
            XCTFail("cd_faces should be refused")
        } catch let error as LanTransferError {
            guard case .http(let status, let message) = error else { return XCTFail("\(error)") }
            XCTAssertEqual(status, 422)
            XCTAssertTrue(message.contains("cd_faces"), message)
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: captures.appendingPathComponent("cd_album").path))
        XCTAssertEqual(try childNames(captures), [folder])
    }

    private func writeShareZip(at url: URL, folder: String, mode: String = "orbit") throws {
        let script = """
        import json, sys, zipfile
        dest, folder, mode = sys.argv[1:]
        jpeg = bytes([255, 216, 255, 217])
        frames = [{"file_path": "raw/frame_00001.jpg", "transform_matrix": [[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]}]
        meta = {"schemaVersion": 1, "id": "ab12cd", "folder": folder, "status": "captured", "captureMode": mode}
        files = {"meta.json": json.dumps(meta).encode()}
        if mode == "cd_faces":
            files["faces/front.jpg"] = jpeg
        else:
            files["transforms.json"] = json.dumps({"camera_model": "OPENCV", "frames": frames}).encode()
            files["raw/frame_00001.jpg"] = jpeg
        with zipfile.ZipFile(dest, "w") as zf:
            for name, data in files.items():
                zf.writestr(folder + "/" + name, data)
        """
        let py = url.deletingLastPathComponent().appendingPathComponent("write-share-\(UUID().uuidString).py")
        try Data(script.utf8).write(to: py)
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = [py.path, url.path, folder, mode]
        try process.run()
        process.waitUntilExit()
        if process.terminationStatus != 0 {
            throw LanTransferError.network("fixture zip failed")
        }
    }

    private func serverScript(body: String, contentType: String) -> String {
        """
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                payload = \(body.debugDescription).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", \(contentType.debugDescription))
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)
            def log_message(self, fmt, *args):
                return
        httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
        print(f"listening on http://127.0.0.1:{httpd.server_address[1]}/captures", flush=True)
        httpd.serve_forever()
        """
    }

    private func writeCapture(
        _ root: URL,
        name: String,
        status: String = "ready",
        mode: String = "orbit",
        version: String? = "v001",
        ply includePly: Bool = true,
        raw: Bool = false,
        cover: Bool = false
    ) throws {
        let folder = root.appendingPathComponent(name, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        var meta: [String: Any] = [
            "schemaVersion": mode == "cd_faces" ? 3 : 2,
            "id": "k7m2qx",
            "folder": name,
            "name": "皮卡丘",
            "category": mode == "cd_faces" ? "cd" : "figure",
            "createdAt": "2026-10-17T16:00:00+08:00",
            "timeZone": "Asia/Shanghai",
            "counts": ["images": 1, "depth": 0],
            "notes": "keep me",
            "captureMode": mode,
            "status": status,
        ]
        if let version { meta["splatVersion"] = version }
        let data = try JSONSerialization.data(withJSONObject: meta, options: [.prettyPrinted, .sortedKeys])
        try data.write(to: folder.appendingPathComponent("meta.json"))
        if includePly, let version {
            let plyURL = folder.appendingPathComponent("splat/\(version)/splat.ply")
            try FileManager.default.createDirectory(at: plyURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try ply.write(to: plyURL)
        }
        if raw {
            let rawURL = folder.appendingPathComponent("raw/frame_00001.jpg")
            try FileManager.default.createDirectory(at: rawURL.deletingLastPathComponent(), withIntermediateDirectories: true)
            try Data("RAW_SENTINEL_SHOULD_NOT_BE_PACKED_OR_LOGGED".utf8).write(to: rawURL)
        }
        if cover {
            try Data("cover-bytes".utf8).write(to: folder.appendingPathComponent("cover.jpg"))
        }
    }

    private func start(script: URL, arguments: [String]) throws -> URL {
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = [script.path] + arguments
        let stdout = Pipe()
        let stderr = Pipe()
        process.standardOutput = stdout
        process.standardError = stderr
        let output = PipeBuffer(stdout.fileHandleForReading)
        let errors = PipeBuffer(stderr.fileHandleForReading)
        try process.run()
        children.append(process)
        let text = output.text(timeout: 5)
        let line = text.split(separator: "\n", omittingEmptySubsequences: false).first.map(String.init) ?? ""
        guard let range = line.range(of: "listening on ") else {
            XCTFail("no listening line: \(text) stderr: \(errors.text(timeout: 0.2))")
            throw LanTransferError.network("server did not start")
        }
        let printed = String(line[range.upperBound...]).trimmingCharacters(in: .whitespacesAndNewlines)
        guard var components = URLComponents(string: printed) else {
            throw LanTransferError.invalidBaseURL(printed)
        }
        components.path = ""
        components.query = nil
        guard let base = components.url else { throw LanTransferError.invalidBaseURL(printed) }
        return base
    }

    private func writePy(_ root: URL, name: String, body: String) throws -> URL {
        let url = root.appendingPathComponent(name)
        try Data(body.utf8).write(to: url)
        return url
    }

    private func makeRoot() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("splatty-lan-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: url) }
        return url
    }

    private func childNames(_ url: URL) throws -> [String] {
        try FileManager.default.contentsOfDirectory(atPath: url.path).filter { !$0.hasPrefix(".") }.sorted()
    }

    private func repoRoot() -> URL {
        var url = URL(fileURLWithPath: #filePath)
        for _ in 0..<6 { url.deleteLastPathComponent() }
        return url
    }
}

private final class PipeBuffer: @unchecked Sendable {
    private let lock = NSLock()
    private var data = Data()

    init(_ handle: FileHandle) {
        Thread.detachNewThread {
            while true {
                let chunk = handle.availableData
                if chunk.isEmpty { return }
                self.lock.lock()
                self.data.append(chunk)
                self.lock.unlock()
            }
        }
    }

    func text(timeout: TimeInterval) -> String {
        let deadline = Date().addingTimeInterval(timeout)
        while Date() < deadline {
            lock.lock()
            let snapshot = data
            lock.unlock()
            if let text = String(data: snapshot, encoding: .utf8), text.contains("\n") {
                return text
            }
            Thread.sleep(forTimeInterval: 0.02)
        }
        lock.lock()
        let snapshot = data
        lock.unlock()
        return String(data: snapshot, encoding: .utf8) ?? ""
    }
}
