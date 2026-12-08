import XCTest
@testable import SplattyCore

final class SplatPreviewTests: XCTestCase {
    func testPhoneLimitsMatchTheDocumentedBudget() {
        // Keep these equal to Apps/Splatty/README.md and docs/architecture.md.
        XCTAssertEqual(SplatPreviewLimits.phone.maxVertices, 2_000_000)
        XCTAssertEqual(SplatPreviewLimits.phone.maxFileBytes, 256 * 1024 * 1024)
        XCTAssertEqual(SplatPreviewLimits.phone.maxContentScale, 2)
        XCTAssertEqual(SplatPreviewLimits.phone.targetFramesPerSecond, 30)
    }

    func testLayoutPointsAtTheCanonicalPLY() {
        let layout = AssetLayout(root: URL(fileURLWithPath: "/tmp/asset"))
        XCTAssertEqual(AssetLayout.relativeSplatPLY(version: "v001"), "splat/v001/splat.ply")
        XCTAssertTrue(layout.canonicalSplatPLY(version: "v001").path.hasSuffix("/splat/v001/splat.ply"))
    }

    func testReadyPLYOpensWithoutRawPhotos() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        try fixture.write(gaussianPLY(count: 2), version: "v001")
        let decision = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .open(let url, let vertices, let bytes) = decision else {
            return XCTFail("expected open, got \(decision)")
        }
        XCTAssertEqual(vertices, 2)
        XCTAssertGreaterThan(bytes, 0)
        XCTAssertEqual(url.lastPathComponent, "splat.ply")
        XCTAssertFalse(FileManager.default.fileExists(atPath: fixture.layout.raw.path))
    }

    func testNotReadyDoesNotOpenEvenWhenThePLYExists() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        try fixture.write(gaussianPLY(count: 1), version: "v001")
        for status in [AssetStatus.draft, .captured, .processing, .failed] {
            let decision = SplatPreviewGate.decide(meta: fixture.meta(status: status, version: "v001"), layout: fixture.layout)
            guard case .unavailable(.notReady(status)) = decision else {
                return XCTFail("\(status) should stay closed, got \(decision)")
            }
            XCTAssertTrue(SplatPreviewBlock.notReady(status).message.contains("不会训练"))
        }
    }

    func testMissingVersionOrUnsafeVersion() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        let missing = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: nil), layout: fixture.layout)
        guard case .unavailable(.missingVersion) = missing else { return XCTFail("\(missing)") }

        let blank = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "  "), layout: fixture.layout)
        guard case .unavailable(.missingVersion) = blank else { return XCTFail("\(blank)") }

        let escaped = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "../v001"), layout: fixture.layout)
        guard case .unavailable(.unsafeVersion) = escaped else { return XCTFail("\(escaped)") }
    }

    func testMissingAndEmptyPLY() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        let missing = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .unavailable(.missingFile(let path)) = missing else { return XCTFail("\(missing)") }
        XCTAssertEqual(path, "splat/v001/splat.ply")
        XCTAssertTrue(SplatPreviewBlock.missingFile(relativePath: path).message.contains("不会训练"))

        try fixture.write(Data(), version: "v002")
        let empty = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v002"), layout: fixture.layout)
        guard case .unavailable(.emptyFile) = empty else { return XCTFail("\(empty)") }
    }

    func testCorruptAndSeedCloudAreNotSuccessfulPreviews() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        try fixture.write(Data("hello".utf8), version: "v001")
        let garbage = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .unavailable(.corrupt) = garbage else { return XCTFail("\(garbage)") }

        let seed = PLYWriter.binary([ColoredPoint(Vec3(0, 0, 0), r: 1, g: 2, b: 3)])
        try fixture.write(seed, version: "v001")
        let cloud = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .unavailable(.corrupt(_, let detail)) = cloud else { return XCTFail("\(cloud)") }
        XCTAssertTrue(detail.contains("opacity"), detail)
    }

    func testTruncatedBinaryAndPartialSphericalHarmonics() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        try fixture.write(gaussianPLY(count: 4, truncateBody: true), version: "v001")
        let truncated = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .unavailable(.corrupt(_, let detail)) = truncated else { return XCTFail("\(truncated)") }
        XCTAssertTrue(detail.contains("短"), detail)

        try fixture.write(gaussianPLY(count: 1, extra: ["property float f_rest_0"]), version: "v001")
        let partial = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .unavailable(.corrupt(_, let sh)) = partial else { return XCTFail("\(partial)") }
        XCTAssertTrue(sh.contains("f_rest"), sh)
    }

    func testFullSphericalHarmonicsAndASCIIAndCRLF() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        let rest = (0..<45).map { "property float f_rest_\($0)" }
        try fixture.write(gaussianPLY(count: 1, extra: rest), version: "v001")
        let sh = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .open(_, 1, _) = sh else { return XCTFail("\(sh)") }

        try fixture.write(gaussianPLY(count: 3, format: "ascii"), version: "v001")
        let ascii = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: " v001 "), layout: fixture.layout)
        guard case .open(_, 3, _) = ascii else { return XCTFail("\(ascii)") }

        let header = gaussianHeader(count: 1).replacingOccurrences(of: "\n", with: "\r\n")
        var data = Data(header.utf8)
        data.append(Data(count: 14 * 4))
        try fixture.write(data, version: "v001")
        let lines = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .open(_, 1, _) = lines else { return XCTFail("\(lines)") }
    }

    func testOversizeRefusesBeforeASuccessfulOpen() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        try fixture.write(gaussianPLY(count: 3), version: "v001")
        let tight = SplatPreviewLimits(maxVertices: 2, maxFileBytes: 10_000_000)
        let tooMany = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout, limits: tight)
        guard case .unavailable(.tooLarge(_, 3, _, _)) = tooMany else { return XCTFail("\(tooMany)") }
        XCTAssertTrue(tooManyMessage(tooMany).contains("不会降采样"))

        let tiny = SplatPreviewLimits(maxVertices: 100, maxFileBytes: 8)
        let tooBig = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout, limits: tiny)
        guard case .unavailable(.tooLarge) = tooBig else { return XCTFail("\(tooBig)") }
    }

    func testBigEndianAndZeroVerticesFail() throws {
        let fixture = try Fixture()
        defer { fixture.cleanup() }
        try fixture.write(gaussianPLY(count: 1, format: "binary_big_endian"), version: "v001")
        let endian = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .unavailable(.corrupt(_, let detail)) = endian else { return XCTFail("\(endian)") }
        XCTAssertTrue(detail.contains("binary_big_endian"), detail)

        try fixture.write(gaussianPLY(count: 0), version: "v001")
        let empty = SplatPreviewGate.decide(meta: fixture.meta(status: .ready, version: "v001"), layout: fixture.layout)
        guard case .unavailable(.corrupt(_, let none)) = empty else { return XCTFail("\(empty)") }
        XCTAssertTrue(none.contains("没有顶点"), none)
    }

    private func tooManyMessage(_ decision: SplatPreviewDecision) -> String {
        guard case .unavailable(let block) = decision else { return "" }
        return block.message
    }
}

private struct Fixture {
    let root: URL
    var layout: AssetLayout { AssetLayout(root: root) }

    init() throws {
        root = FileManager.default.temporaryDirectory.appendingPathComponent("splat-preview-\(UUID().uuidString)", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    }

    func cleanup() {
        try? FileManager.default.removeItem(at: root)
    }

    func meta(status: AssetStatus, version: String?) -> AssetMeta {
        var meta = AssetMeta(
            id: "p1kach",
            folder: "20261102_pikachu_p1kach",
            name: "皮卡丘",
            category: .figure,
            createdAt: "2026-11-02T15:00:00+08:00",
            timeZone: "Asia/Shanghai",
            status: status
        )
        meta.splatVersion = version
        return meta
    }

    func write(_ data: Data, version: String) throws {
        let url = layout.canonicalSplatPLY(version: version)
        try FileManager.default.createDirectory(at: url.deletingLastPathComponent(), withIntermediateDirectories: true)
        try data.write(to: url)
    }
}

private func gaussianHeader(count: Int, format: String = "binary_little_endian", extra: [String] = []) -> String {
    var lines = [
        "ply",
        "format \(format) 1.0",
        "comment fixture",
        "element vertex \(count)",
        "property float x",
        "property float y",
        "property float z",
        "property float f_dc_0",
        "property float f_dc_1",
        "property float f_dc_2",
        "property float opacity",
        "property float scale_0",
        "property float scale_1",
        "property float scale_2",
        "property float rot_0",
        "property float rot_1",
        "property float rot_2",
        "property float rot_3",
    ]
    lines.append(contentsOf: extra)
    lines.append("end_header")
    return lines.joined(separator: "\n") + "\n"
}

private func gaussianPLY(count: Int, format: String = "binary_little_endian", extra: [String] = [], truncateBody: Bool = false) -> Data {
    var data = Data(gaussianHeader(count: count, format: format, extra: extra).utf8)
    let propertyCount = 14 + extra.count
    if format == "ascii" {
        guard count > 0 else { return data }
        let row = Array(repeating: "0", count: propertyCount).joined(separator: " ")
        let body = Array(repeating: row, count: count).joined(separator: "\n") + "\n"
        data.append(Data(body.utf8))
        return data
    }
    var body = Data(count: count * propertyCount * 4)
    if truncateBody { body = Data(body.prefix(max(0, body.count / 2))) }
    data.append(body)
    return data
}
