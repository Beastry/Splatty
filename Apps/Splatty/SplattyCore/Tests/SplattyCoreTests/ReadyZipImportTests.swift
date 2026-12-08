import Foundation
import XCTest
@testable import SplattyCore

final class ReadyZipImportTests: XCTestCase {
    private let ply = Data("ply\nformat ascii 1.0\ncomment splatty-fixture\nelement vertex 0\nproperty float x\nend_header\n".utf8)
    private let otherPly = Data("ply\nformat ascii 1.0\ncomment replaced\nelement vertex 1\nproperty float x\nend_header\n0\n".utf8)

    func testStoredWrapperImportsReadyCaptureAndRereads() throws {
        let root = try makeRoot()
        let folder = "20261017_pikachu_k7m2qx"
        let meta = try metaJSON(folder: folder, extra: ["trainReport": "keep"])
        let cover = Data("cover-bytes".utf8)
        let zip = try writeZip(buildZip([
            .init(name: "\(folder)/meta.json", data: meta),
            .init(name: "\(folder)/cover.jpg", data: cover),
            .init(name: "\(folder)/splat/v001/splat.ply", data: ply),
            .init(name: "\(folder)/splat/v001/report.json", data: Data("{\"ok\":true}".utf8)),
        ]), in: root)

        let result = try ReadyZipImporter.importArchive(at: zip, into: library(root))
        XCTAssertEqual(result.folder, folder)
        XCTAssertFalse(result.replacedExisting)
        XCTAssertEqual(result.meta.status, .ready)
        XCTAssertEqual(result.meta.splatVersion, "v001")
        XCTAssertEqual(result.meta.name, "皮卡丘")
        XCTAssertEqual(result.meta.captureMode, .orbit)

        let capture = library(root).appendingPathComponent(folder)
        XCTAssertEqual(try Data(contentsOf: capture.appendingPathComponent("meta.json")), meta)
        XCTAssertEqual(try Data(contentsOf: capture.appendingPathComponent("cover.jpg")), cover)
        XCTAssertEqual(try Data(contentsOf: capture.appendingPathComponent("splat/v001/splat.ply")), ply)
        XCTAssertEqual(try Data(contentsOf: capture.appendingPathComponent("splat/v001/report.json")), Data("{\"ok\":true}".utf8))
        XCTAssertFalse(FileManager.default.fileExists(atPath: capture.appendingPathComponent("transforms.json").path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: capture.appendingPathComponent("raw").path))
        let again = try AssetMeta.decode(Data(contentsOf: capture.appendingPathComponent("meta.json")))
        XCTAssertEqual(again.status, .ready)
        XCTAssertEqual(again.splatVersion, "v001")
        XCTAssertEqual(again.name, "皮卡丘")
        XCTAssertEqual(try childNames(library(root)), [folder])
    }

    func testDeflatedPayloadRoundTrip() throws {
        let root = try makeRoot()
        let folder = "cap"
        let meta = try metaJSON(folder: folder)
        let zip = try writeZip(buildZip([
            .init(name: "\(folder)/meta.json", data: meta, method: 8),
            .init(name: "\(folder)/splat/v001/splat.ply", data: ply, method: 8),
        ]), in: root)
        let result = try ReadyZipImporter.importArchive(at: zip, into: library(root))
        XCTAssertEqual(result.meta.splatVersion, "v001")
        let written = try Data(contentsOf: library(root).appendingPathComponent("cap/splat/v001/splat.ply"))
        XCTAssertEqual(written, ply)
    }

    func testPackerZipImportsAndDoesNotTreatItAsShareCapture() throws {
        let root = try makeRoot()
        let folder = "20261017_pikachu_k7m2qx"
        let capture = root.appendingPathComponent(folder, isDirectory: true)
        try FileManager.default.createDirectory(at: capture.appendingPathComponent("splat/v001"), withIntermediateDirectories: true)
        try FileManager.default.createDirectory(at: capture.appendingPathComponent("raw"), withIntermediateDirectories: true)
        let meta = try metaJSON(folder: folder)
        let metaBytes = meta + Data([0x0A])
        try metaBytes.write(to: capture.appendingPathComponent("meta.json"))
        try Data("cover-from-mac".utf8).write(to: capture.appendingPathComponent("cover.jpg"))
        try ply.write(to: capture.appendingPathComponent("splat/v001/splat.ply"))
        try Data("{\"report\":1}".utf8).write(to: capture.appendingPathComponent("splat/v001/report.json"))
        try Data("RAW-STILLS".utf8).write(to: capture.appendingPathComponent("raw/frame_00001.jpg"))
        try Data("{\"frames\":[]}\n".utf8).write(to: capture.appendingPathComponent("transforms.json"))

        let script = repoRoot().appendingPathComponent("Mac/train/pack_ready_capture_zip.py")
        let packed = root.appendingPathComponent("packed.zip")
        let process = Process()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        process.arguments = [script.path, capture.path, packed.path]
        process.currentDirectoryURL = script.deletingLastPathComponent()
        let stdout = Pipe()
        let stderr = Pipe()
        process.standardOutput = stdout
        process.standardError = stderr
        try process.run()
        process.waitUntilExit()
        let err = String(data: stderr.fileHandleForReading.readDataToEndOfFile(), encoding: .utf8) ?? ""
        XCTAssertEqual(process.terminationStatus, 0, err)
        XCTAssertTrue(packed.isFile)

        let result = try ReadyZipImporter.importArchive(at: packed, into: library(root))
        XCTAssertEqual(result.folder, folder)
        XCTAssertEqual(result.meta.status, .ready)
        XCTAssertEqual(result.meta.splatVersion, "v001")
        XCTAssertEqual(result.meta.name, "皮卡丘")
        let imported = library(root).appendingPathComponent(folder)
        XCTAssertEqual(try Data(contentsOf: imported.appendingPathComponent("meta.json")), metaBytes)
        XCTAssertEqual(try Data(contentsOf: imported.appendingPathComponent("cover.jpg")), Data("cover-from-mac".utf8))
        XCTAssertEqual(try Data(contentsOf: imported.appendingPathComponent("splat/v001/splat.ply")), ply)
        XCTAssertEqual(try Data(contentsOf: imported.appendingPathComponent("splat/v001/report.json")), Data("{\"report\":1}".utf8))
        XCTAssertFalse(FileManager.default.fileExists(atPath: imported.appendingPathComponent("raw/frame_00001.jpg").path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: imported.appendingPathComponent("transforms.json").path))
        let reread = try AssetMeta.decode(Data(contentsOf: imported.appendingPathComponent("meta.json")))
        XCTAssertEqual(reread, result.meta)
    }

    func testMetaFolderWinsOverZipTopLevelName() throws {
        let root = try makeRoot()
        let metaFolder = "20261017_pikachu_k7m2qx"
        let meta = try metaJSON(folder: metaFolder)
        let zip = try writeZip(buildZip([
            .init(name: "wrappername/meta.json", data: meta),
            .init(name: "wrappername/splat/v001/splat.ply", data: ply),
        ]), in: root)
        let result = try ReadyZipImporter.importArchive(at: zip, into: library(root))
        XCTAssertEqual(result.folder, metaFolder)
        XCTAssertEqual(try childNames(library(root)), [metaFolder])
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("\(metaFolder)/meta.json")), meta)
    }

    func testUnsafeMetaFolderFallsBackToWrapperAndRewritesFolder() throws {
        let root = try makeRoot()
        let meta = try metaJSON(folder: "../evil", extra: ["trainReport": "keep"])
        let zip = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: meta),
            .init(name: "cap/splat/v001/splat.ply", data: ply),
        ]), in: root)
        let result = try ReadyZipImporter.importArchive(at: zip, into: library(root))
        XCTAssertEqual(result.folder, "cap")
        XCTAssertEqual(result.meta.folder, "cap")
        let written = try JSONSerialization.jsonObject(with: Data(contentsOf: library(root).appendingPathComponent("cap/meta.json"))) as? [String: Any]
        XCTAssertEqual(written?["folder"] as? String, "cap")
        XCTAssertEqual(written?["trainReport"] as? String, "keep")
        XCTAssertEqual(written?["name"] as? String, "皮卡丘")
        XCTAssertEqual(try childNames(library(root)), ["cap"])
    }

    func testUnsafeNamesAreRejectedWithoutWriting() throws {
        let root = try makeRoot()
        let meta = try metaJSON(folder: "a/b")
        let zip = try writeZip(buildZip([
            .init(name: "meta.json", data: meta),
            .init(name: "splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .unsafeFolderName)
        }
        XCTAssertEqual(try childNames(library(root)), [])

        let colon = try metaJSON(folder: "../nope")
        let colonZip = try writeZip(buildZip([
            .init(name: "bad:name/meta.json", data: colon),
            .init(name: "bad:name/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: colonZip, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .unsafeFolderName)
        }
        XCTAssertEqual(try childNames(library(root)), [])
    }

    func testMacOSXAndDotfilesDoNotBlockPeeling() throws {
        let root = try makeRoot()
        let folder = "cap"
        let meta = try metaJSON(folder: folder)
        let zip = try writeZip(buildZip([
            .init(name: "__MACOSX/cap/meta.json", data: Data("junk".utf8)),
            .init(name: "\(folder)/.DS_Store", data: Data("dot".utf8)),
            .init(name: "\(folder)/meta.json", data: meta),
            .init(name: "\(folder)/splat/v001/splat.ply", data: ply),
        ]), in: root)
        let result = try ReadyZipImporter.importArchive(at: zip, into: library(root))
        XCTAssertEqual(result.folder, folder)
        XCTAssertFalse(FileManager.default.fileExists(atPath: library(root).appendingPathComponent("cap/.DS_Store").path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: library(root).appendingPathComponent("__MACOSX").path))
    }

    func testNestedOrSplitLayoutsHaveNoCaptureMeta() throws {
        let root = try makeRoot()
        let meta = try metaJSON(folder: "inner")
        let nested = try writeZip(buildZip([
            .init(name: "cap/inner/meta.json", data: meta),
            .init(name: "cap/inner/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: nested, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .missingMeta)
            XCTAssertTrue((error as? ReadyZipImportError)?.localizedDescription.contains("meta.json") == true)
        }
        let split = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: meta),
            .init(name: "other/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: split, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .missingMeta)
        }
        XCTAssertEqual(try childNames(library(root)), [])
    }

    func testShareCaptureZipIsRejected() throws {
        let root = try makeRoot()
        var object = try JSONSerialization.jsonObject(with: metaJSON(folder: "cap", status: "captured", version: NSNull())) as! [String: Any]
        object["splatVersion"] = NSNull()
        let meta = try JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys])
        let zip = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: meta),
            .init(name: "cap/transforms.json", data: Data("{\"frames\":[]}".utf8)),
            .init(name: "cap/raw/frame_00001.jpg", data: Data("jpeg".utf8)),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library(root))) { error in
            guard case .statusNotReady(let found) = error as? ReadyZipImportError else {
                return XCTFail("unexpected \(error)")
            }
            XCTAssertEqual(found, "captured")
            let text = (error as? ReadyZipImportError)?.localizedDescription ?? ""
            XCTAssertTrue(text.contains("ready"))
            XCTAssertTrue(text.contains("Share.zip"))
        }
        XCTAssertEqual(try childNames(library(root)), [])
    }

    func testStatusOtherThanReady() throws {
        let cases = ["processing", "failed", "draft"]
        for status in cases {
            let root = try makeRoot()
            let meta = try metaJSON(folder: "cap", status: status)
            let zip = try writeZip(buildZip([
                .init(name: "cap/meta.json", data: meta),
                .init(name: "cap/splat/v001/splat.ply", data: ply),
            ]), in: root)
            XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library(root))) { error in
                XCTAssertEqual(error as? ReadyZipImportError, .statusNotReady(found: status))
            }
            XCTAssertEqual(try childNames(library(root)), [])
        }
        let root = try makeRoot()
        let missing = try metaJSON(folder: "cap", includeStatus: false)
        let zip = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: missing),
            .init(name: "cap/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .statusNotReady(found: "缺失"))
        }
        XCTAssertEqual(try childNames(library(root)), [])
    }

    func testBadMetaAndUndecodableMetaLeaveLibraryEmpty() throws {
        let root = try makeRoot()
        let bad = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: Data("{not json\n".utf8)),
            .init(name: "cap/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: bad, into: library(root))) { error in
            guard case .metaNotJSON = error as? ReadyZipImportError else { return XCTFail("\(error)") }
            XCTAssertTrue(((error as? LocalizedError)?.errorDescription ?? "").contains("JSON"))
        }
        let array = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: Data("[]\n".utf8)),
            .init(name: "cap/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: array, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .metaNotObject)
        }
        let thin = try metaJSON(folder: "cap", includeNotes: false)
        let thinZip = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: thin),
            .init(name: "cap/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: thinZip, into: library(root))) { error in
            guard case .metaUndecodable = error as? ReadyZipImportError else { return XCTFail("\(error)") }
        }
        XCTAssertEqual(try childNames(library(root)), [])
    }

    func testCdFacesRejectedForBothKeys() throws {
        for key in ["captureMode", "capture_mode"] {
            let root = try makeRoot()
            let meta = try metaJSON(folder: "cd", captureMode: "cd_faces", captureModeKey: key)
            let zip = try writeZip(buildZip([
                .init(name: "cd/meta.json", data: meta),
                .init(name: "cd/splat/v001/splat.ply", data: ply),
            ]), in: root)
            XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library(root))) { error in
                XCTAssertEqual(error as? ReadyZipImportError, .cdFaces)
                let text = (error as? ReadyZipImportError)?.localizedDescription ?? ""
                XCTAssertTrue(text.contains("cd_faces"))
                XCTAssertTrue(text.contains("docs/cd-capture.md"))
            }
            XCTAssertEqual(try childNames(library(root)), [])
        }
    }

    func testSplatVersionShapes() throws {
        let rejected: [(Any, String)] = [
            ("v1", "v1"),
            ("v0001", "v0001"),
            ("V001", "V001"),
            ("", "空字符串"),
            (NSNull(), "null"),
        ]
        for (value, shown) in rejected {
            let root = try makeRoot()
            let meta = try metaJSON(folder: "cap", version: value)
            let zip = try writeZip(buildZip([
                .init(name: "cap/meta.json", data: meta),
                .init(name: "cap/splat/v001/splat.ply", data: ply),
            ]), in: root)
            XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library(root))) { error in
                XCTAssertEqual(error as? ReadyZipImportError, .invalidSplatVersion(shown), "value \(value)")
            }
            XCTAssertEqual(try childNames(library(root)), [])
        }

        let root = try makeRoot()
        let meta = try metaJSON(folder: "cap", version: "v000")
        let zip = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: meta),
            .init(name: "cap/splat/v000/splat.ply", data: ply),
        ]), in: root)
        let result = try ReadyZipImporter.importArchive(at: zip, into: library(root))
        XCTAssertEqual(result.meta.splatVersion, "v000")
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("cap/splat/v000/splat.ply")), ply)
    }

    func testMissingEmptyAndWrongPly() throws {
        let root = try makeRoot()
        let missingMeta = try metaJSON(folder: "cap", version: "v002")
        let missing = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: missingMeta),
            .init(name: "cap/splat/v001/splat.ply", data: ply),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: missing, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .missingPly(version: "v002"))
            XCTAssertTrue(((error as? ReadyZipImportError)?.localizedDescription ?? "").contains("splat/v002/splat.ply"))
        }

        let emptyMeta = try metaJSON(folder: "cap")
        let empty = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: emptyMeta),
            .init(name: "cap/splat/v001/splat.ply", data: Data()),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: empty, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .emptyPly(version: "v001"))
        }
        XCTAssertEqual(try childNames(library(root)), [])
    }

    func testSymlinkPathTraversalAndBadCompressionDoNotEscape() throws {
        let root = try makeRoot()
        let outside = root.appendingPathComponent("outside", isDirectory: true)
        try FileManager.default.createDirectory(at: outside, withIntermediateDirectories: true)
        let meta = try metaJSON(folder: "cap")
        let link = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: meta),
            .init(name: "cap/splat/v001/splat.ply", data: Data("elsewhere".utf8), externalAttributes: UInt32(0o120777) << 16),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: link, into: library(root))) { error in
            guard case .symlinkRejected(let path) = error as? ReadyZipImportError else { return XCTFail("\(error)") }
            XCTAssertTrue(path.contains("splat.ply"))
        }

        let escape = try writeZip(buildZip([
            .init(name: "cap/../../outside/pwned.txt", data: Data("nope".utf8)),
            .init(name: "cap/meta.json", data: meta),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: escape, into: library(root))) { error in
            guard case .unsafePath = error as? ReadyZipImportError else { return XCTFail("\(error)") }
        }
        XCTAssertFalse(FileManager.default.fileExists(atPath: outside.appendingPathComponent("pwned.txt").path))

        let absolute = try writeZip(buildZip([
            .init(name: "/tmp/pwned.txt", data: Data("nope".utf8)),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: absolute, into: library(root))) { error in
            guard case .unsafePath = error as? ReadyZipImportError else { return XCTFail("\(error)") }
        }

        let weird = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: meta),
            .init(name: "cap/splat/v001/splat.ply", data: ply, method: 12),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: weird, into: library(root))) { error in
            guard case .unsupportedCompression(let method, _) = error as? ReadyZipImportError else { return XCTFail("\(error)") }
            XCTAssertEqual(method, 12)
        }

        var flipped = ply
        flipped[flipped.index(before: flipped.endIndex)] ^= 0xFF
        let corrupt = try writeZip(buildZip([
            .init(name: "cap/meta.json", data: meta),
            .init(name: "cap/splat/v001/splat.ply", data: ply, payload: flipped),
        ]), in: root)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: corrupt, into: library(root))) { error in
            guard case .checksumMismatch = error as? ReadyZipImportError else { return XCTFail("\(error)") }
        }
        XCTAssertEqual(try childNames(library(root)), [])
        XCTAssertEqual(try childNames(outside), [])
    }

    func testTruncatedZipWritesNothing() throws {
        let root = try makeRoot()
        let zip = root.appendingPathComponent("broken.zip")
        try Data("PK\u{03}\u{04}not-a-zip".utf8).write(to: zip)
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: zip, into: library(root))) { error in
            guard case .invalidArchive = error as? ReadyZipImportError else { return XCTFail("\(error)") }
        }
        XCTAssertEqual(try childNames(library(root)), [])
    }

    func testSameNameRejectsUntilReplace() throws {
        let root = try makeRoot()
        let folder = "20261017_pikachu_k7m2qx"
        let firstZip = try writeZip(readyZip(folder: folder, ply: ply, cover: Data("one".utf8)), in: root, name: "a.zip")
        let first = try ReadyZipImporter.importArchive(at: firstZip, into: library(root))
        XCTAssertFalse(first.replacedExisting)
        let marker = library(root).appendingPathComponent("\(folder)/KEEP")
        try Data("keep-me".utf8).write(to: marker)

        let secondZip = try writeZip(readyZip(folder: folder, ply: otherPly, cover: Data("two".utf8)), in: root, name: "b.zip")
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: secondZip, into: library(root))) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .alreadyExists(folder: folder, name: "皮卡丘"))
            let text = (error as? ReadyZipImportError)?.localizedDescription ?? ""
            XCTAssertTrue(text.contains(folder))
            XCTAssertTrue(text.contains("不覆盖"))
        }
        XCTAssertEqual(try Data(contentsOf: marker), Data("keep-me".utf8))
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("\(folder)/splat/v001/splat.ply")), ply)
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("\(folder)/cover.jpg")), Data("one".utf8))

        let replaced = try ReadyZipImporter.importArchive(at: secondZip, into: library(root), replaceExisting: true)
        XCTAssertTrue(replaced.replacedExisting)
        XCTAssertEqual(replaced.meta.status, .ready)
        XCTAssertEqual(replaced.meta.splatVersion, "v001")
        XCTAssertFalse(FileManager.default.fileExists(atPath: marker.path))
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("\(folder)/splat/v001/splat.ply")), otherPly)
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("\(folder)/cover.jpg")), Data("two".utf8))
        let left = try FileManager.default.contentsOfDirectory(atPath: library(root).path).sorted()
        XCTAssertEqual(left, [folder])
    }

    func testInvalidZipDoesNotClobberExistingFolder() throws {
        let root = try makeRoot()
        let folder = "cap"
        let good = try writeZip(readyZip(folder: folder, ply: ply, cover: nil), in: root, name: "good.zip")
        _ = try ReadyZipImporter.importArchive(at: good, into: library(root))
        let marker = library(root).appendingPathComponent("\(folder)/KEEP")
        try Data("still-here".utf8).write(to: marker)
        let before = try Data(contentsOf: library(root).appendingPathComponent("\(folder)/meta.json"))

        let empty = try writeZip(buildZip([
            .init(name: "\(folder)/meta.json", data: try metaJSON(folder: folder)),
            .init(name: "\(folder)/splat/v001/splat.ply", data: Data()),
        ]), in: root, name: "empty.zip")
        XCTAssertThrowsError(try ReadyZipImporter.importArchive(at: empty, into: library(root), replaceExisting: true)) { error in
            XCTAssertEqual(error as? ReadyZipImportError, .emptyPly(version: "v001"))
        }
        XCTAssertEqual(try Data(contentsOf: marker), Data("still-here".utf8))
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("\(folder)/meta.json")), before)
        XCTAssertEqual(try Data(contentsOf: library(root).appendingPathComponent("\(folder)/splat/v001/splat.ply")), ply)
        XCTAssertEqual(try childNames(library(root)), [folder])
    }

    private func readyZip(folder: String, ply: Data, cover: Data?) throws -> Data {
        var files = [
            TestZip.File(name: "\(folder)/meta.json", data: try metaJSON(folder: folder)),
            TestZip.File(name: "\(folder)/splat/v001/splat.ply", data: ply),
        ]
        if let cover {
            files.append(TestZip.File(name: "\(folder)/cover.jpg", data: cover))
        }
        return try buildZip(files)
    }

    private func metaJSON(
        folder: String,
        status: String = "ready",
        includeStatus: Bool = true,
        version: Any = "v001",
        includeVersion: Bool = true,
        captureMode: String? = "orbit",
        captureModeKey: String = "captureMode",
        includeNotes: Bool = true,
        extra: [String: Any] = [:]
    ) throws -> Data {
        var object: [String: Any] = [
            "schemaVersion": 2,
            "id": "k7m2qx",
            "folder": folder,
            "name": "皮卡丘",
            "category": "figure",
            "createdAt": "2026-10-17T16:00:00+08:00",
            "timeZone": "Asia/Shanghai",
            "counts": ["images": 12, "depth": 0],
        ]
        if includeStatus { object["status"] = status }
        if includeVersion { object["splatVersion"] = version }
        if let captureMode { object[captureModeKey] = captureMode }
        if includeNotes { object["notes"] = "keep me" }
        for (key, value) in extra { object[key] = value }
        return try JSONSerialization.data(withJSONObject: object, options: [.prettyPrinted, .sortedKeys])
    }

    private func buildZip(_ files: [TestZip.File]) throws -> Data {
        try TestZip.build(files)
    }

    private func makeRoot() throws -> URL {
        let url = FileManager.default.temporaryDirectory.appendingPathComponent("splatty-test-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: url, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: url) }
        return url
    }

    private func library(_ root: URL) -> URL {
        root.appendingPathComponent("Splatty", isDirectory: true)
    }

    private func writeZip(_ data: Data, in root: URL, name: String = "in.zip") throws -> URL {
        let url = root.appendingPathComponent(name)
        try data.write(to: url)
        return url
    }

    private func childNames(_ url: URL) throws -> [String] {
        guard FileManager.default.fileExists(atPath: url.path) else { return [] }
        return try FileManager.default.contentsOfDirectory(atPath: url.path).filter { !$0.hasPrefix(".") }.sorted()
    }

    private func repoRoot() -> URL {
        var url = URL(fileURLWithPath: #filePath)
        for _ in 0..<6 { url.deleteLastPathComponent() }
        return url
    }
}

private struct TestZip {
    struct File {
        var name: String
        var data: Data
        var method: UInt16 = 0
        var flags: UInt16 = 1 << 11
        var externalAttributes: UInt32 = 0
        /// Bytes stored in the zip. When nil, `data` is stored or raw-deflated.
        var payload: Data?
        var crc: UInt32?
    }

    static func build(_ files: [File]) throws -> Data {
        var body = Data()
        struct Placed {
            var file: File
            var payload: Data
            var crc: UInt32
            var offset: UInt32
        }
        var placed: [Placed] = []
        for file in files {
            let payload: Data
            if let override = file.payload {
                payload = override
            } else if file.method == 8 {
                payload = try ZipCodec.rawDeflate(file.data)
            } else {
                payload = file.data
            }
            let crc = file.crc ?? ZipCodec.crc32(of: file.data)
            let offset = UInt32(body.count)
            appendLocal(&body, file: file, payload: payload, crc: crc)
            body.append(payload)
            placed.append(Placed(file: file, payload: payload, crc: crc, offset: offset))
        }
        let cdOffset = UInt32(body.count)
        var central = Data()
        for item in placed {
            appendCentral(&central, file: item.file, payload: item.payload, crc: item.crc, offset: item.offset)
        }
        let cdSize = UInt32(central.count)
        body.append(central)
        appendEOCD(&body, count: UInt16(placed.count), cdSize: cdSize, cdOffset: cdOffset)
        return body
    }

    private static func appendLocal(_ data: inout Data, file: File, payload: Data, crc: UInt32) {
        let name = Data(file.name.utf8)
        data.appendU32(0x04034b50)
        data.appendU16(20)
        data.appendU16(file.flags)
        data.appendU16(file.method)
        data.appendU16(0)
        data.appendU16(0)
        data.appendU32(crc)
        data.appendU32(UInt32(payload.count))
        data.appendU32(UInt32(file.data.count))
        data.appendU16(UInt16(name.count))
        data.appendU16(0)
        data.append(name)
    }

    private static func appendCentral(_ data: inout Data, file: File, payload: Data, crc: UInt32, offset: UInt32) {
        let name = Data(file.name.utf8)
        data.appendU32(0x02014b50)
        data.appendU16(0x0314) // Unix, version 2.0
        data.appendU16(20)
        data.appendU16(file.flags)
        data.appendU16(file.method)
        data.appendU16(0)
        data.appendU16(0)
        data.appendU32(crc)
        data.appendU32(UInt32(payload.count))
        data.appendU32(UInt32(file.data.count))
        data.appendU16(UInt16(name.count))
        data.appendU16(0)
        data.appendU16(0)
        data.appendU16(0)
        data.appendU16(0)
        data.appendU32(file.externalAttributes)
        data.appendU32(offset)
        data.append(name)
    }

    private static func appendEOCD(_ data: inout Data, count: UInt16, cdSize: UInt32, cdOffset: UInt32) {
        data.appendU32(0x06054b50)
        data.appendU16(0)
        data.appendU16(0)
        data.appendU16(count)
        data.appendU16(count)
        data.appendU32(cdSize)
        data.appendU32(cdOffset)
        data.appendU16(0)
    }
}

private extension Data {
    mutating func appendU16(_ value: UInt16) {
        append(UInt8(value & 0xff))
        append(UInt8((value >> 8) & 0xff))
    }

    mutating func appendU32(_ value: UInt32) {
        append(UInt8(value & 0xff))
        append(UInt8((value >> 8) & 0xff))
        append(UInt8((value >> 16) & 0xff))
        append(UInt8((value >> 24) & 0xff))
    }
}

private extension URL {
    var isFile: Bool {
        (try? resourceValues(forKeys: [.isRegularFileKey]).isRegularFile) == true
    }
}
