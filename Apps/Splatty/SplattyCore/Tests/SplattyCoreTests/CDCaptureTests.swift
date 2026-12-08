import XCTest
@testable import SplattyCore

final class CDCaptureTests: XCTestCase {
    func testJewelCaseTemplate() {
        let box = JewelCaseTemplate.standard
        XCTAssertEqual(box.id, "jewel_case")
        XCTAssertEqual(box.widthMM, 142)
        XCTAssertEqual(box.heightMM, 125)
        XCTAssertEqual(box.depthMM, 10)
        XCTAssertEqual(box.widthMeters, 0.142, accuracy: 1e-12)
        XCTAssertEqual(box.heightMeters, 0.125, accuracy: 1e-12)
        XCTAssertEqual(box.depthMeters, 0.010, accuracy: 1e-12)
    }

    func testDiscNeverBlocksExport() {
        XCTAssertFalse(CDCapture.canExport(present: []))
        XCTAssertFalse(CDCapture.canExport(present: [.front, .back]))
        XCTAssertFalse(CDCapture.canExport(present: [.front, .back, .disc]))
        XCTAssertTrue(CDCapture.canExport(present: [.front, .back, .spine]))
        XCTAssertTrue(CDCapture.canExport(present: [.spine, .back, .front, .disc]))
        let missingDisc = CDCapture.record(present: [.front, .back, .spine])
        XCTAssertTrue(missingDisc.canExport)
        XCTAssertFalse(missingDisc.present.disc)
        XCTAssertNil(missingDisc.files.disc)
        XCTAssertEqual(missingDisc.files.front, "faces/front.jpg")
        XCTAssertEqual(missingDisc.files.back, "faces/back.jpg")
        XCTAssertEqual(missingDisc.files.spine, "faces/spine.jpg")
        let withDisc = CDCapture.record(present: [.front, .back, .spine, .disc])
        XCTAssertTrue(withDisc.canExport)
        XCTAssertEqual(withDisc.files.disc, "faces/disc.jpg")
    }

    func testFacePaths() {
        XCTAssertEqual(AssetLayout.relativeFacePath(.front), "faces/front.jpg")
        XCTAssertEqual(AssetLayout.relativeFacePath(.back), "faces/back.jpg")
        XCTAssertEqual(AssetLayout.relativeFacePath(.spine), "faces/spine.jpg")
        XCTAssertEqual(AssetLayout.relativeFacePath(.disc), "faces/disc.jpg")
        XCTAssertEqual(AssetLayout.relativeModelPath, "model.glb")
        let layout = AssetLayout(root: URL(fileURLWithPath: "/tmp/cd"))
        XCTAssertEqual(layout.faceImageURL(.spine).path, "/tmp/cd/faces/spine.jpg")
        XCTAssertEqual(layout.model.path, "/tmp/cd/model.glb")
        XCTAssertEqual(CDFace.required, [.front, .back, .spine])
        XCTAssertFalse(CDFace.disc.isRequired)
    }

    func testMetaCDFacesRoundTrip() throws {
        var meta = AssetMeta(id: "cd4k2m", folder: "20261201_ok-computer_cd4k2m", name: "OK Computer",
                             category: .other, createdAt: "2026-12-01T12:00:00+08:00", timeZone: "Asia/Shanghai")
        meta.applyCDCapture(present: [.front, .back, .spine], capturedAt: "2026-12-01T12:04:00+08:00",
                            device: DeviceInfo(model: "iPhone", identifier: "iPhone17,1", systemVersion: "18.0", hasLiDAR: false),
                            appVersion: "0.1.0 (1)")
        let data = try meta.jsonData()
        let obj = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
        XCTAssertEqual(obj["schemaVersion"] as? Int, 3)
        XCTAssertEqual(obj["captureMode"] as? String, "cd_faces")
        XCTAssertEqual(obj["category"] as? String, "cd")
        XCTAssertEqual(obj["status"] as? String, "captured")
        let counts = try XCTUnwrap(obj["counts"] as? [String: Any])
        XCTAssertEqual(counts["images"] as? Int, 3)
        XCTAssertEqual(counts["depth"] as? Int, 0)
        let cd = try XCTUnwrap(obj["cd"] as? [String: Any])
        XCTAssertEqual(cd["template"] as? String, "jewel_case")
        XCTAssertEqual(cd["canExport"] as? Bool, true)
        XCTAssertEqual(number(cd["widthMM"]), 142)
        XCTAssertEqual(number(cd["heightMM"]), 125)
        XCTAssertEqual(number(cd["depthMM"]), 10)
        let present = try XCTUnwrap(cd["present"] as? [String: Any])
        XCTAssertEqual(present["front"] as? Bool, true)
        XCTAssertEqual(present["back"] as? Bool, true)
        XCTAssertEqual(present["spine"] as? Bool, true)
        XCTAssertEqual(present["disc"] as? Bool, false)
        let files = try XCTUnwrap(cd["files"] as? [String: Any])
        XCTAssertEqual(files["front"] as? String, "faces/front.jpg")
        XCTAssertNil(files["disc"])
        let capture = try XCTUnwrap(obj["capture"] as? [String: Any])
        XCTAssertEqual(capture["captureMode"] as? String, "cd_faces")
        XCTAssertEqual(capture["depthEnabled"] as? Bool, false)
        XCTAssertEqual(try AssetMeta.decode(data), meta)
        XCTAssertEqual(CaptureMode.cdFaces.rawValue, "cd_faces")
        XCTAssertFalse(CaptureMode.cdFaces.arkitPosesAreObjectPoses)
    }

    func testGuideAspectAndOutputSize() {
        let view = 390.0 / 844.0
        let front = CDGuide.frame(face: .front, viewAspect: view)
        let frontPixels = (front.width / front.height) * view
        XCTAssertEqual(frontPixels, 142.0 / 125.0, accuracy: 1e-9)
        XCTAssertEqual(front.originX, (1 - front.width) / 2, accuracy: 1e-9)
        XCTAssertEqual(front.originY, (1 - front.height) / 2, accuracy: 1e-9)
        XCTAssertFalse(front.isCircle)
        XCTAssertLessThan(front.width, 1)
        XCTAssertLessThan(front.height, 1)

        let spine = CDGuide.frame(face: .spine, viewAspect: view)
        let spinePixels = (spine.width / spine.height) * view
        XCTAssertEqual(spinePixels, 10.0 / 125.0, accuracy: 1e-9)
        XCTAssertLessThan(spine.width, 0.2)

        let disc = CDGuide.frame(face: .disc, viewAspect: view)
        XCTAssertTrue(disc.isCircle)
        XCTAssertEqual((disc.width / disc.height) * view, 1, accuracy: 1e-9)

        let frontPx = CDGuide.outputPixels(face: .front)
        XCTAssertEqual(frontPx.width, 1136)
        XCTAssertEqual(frontPx.height, 1000)
        let spinePx = CDGuide.outputPixels(face: .spine)
        XCTAssertEqual(spinePx.width, 80)
        XCTAssertEqual(spinePx.height, 1000)
        XCTAssertEqual(CDGuide.outputPixels(face: .disc).width, 960)
    }

    func testChooseQuadFallsBackWhenAspectIsWrong() {
        let guide = CDGuide.guideQuad(face: .front, imageWidth: 1000, imageHeight: 1000)
        let detected = CDQuad.rectangle(x: 10, y: 10, width: 40, height: 400)
        let chosen = CDRectify.chooseQuad(face: .front, detected: detected, guide: guide)
        XCTAssertEqual(chosen, guide)
        let close = CDQuad.rectangle(x: 10, y: 20, width: 568, height: 500)
        let accepted = CDRectify.chooseQuad(face: .front, detected: close, guide: guide)
        XCTAssertEqual(accepted, close)
        XCTAssertEqual(CDRectify.chooseQuad(face: .spine, detected: nil, guide: guide), guide)
    }

    func testHomographyMapsCornersAndRoundTrips() throws {
        let src = CDQuad.rectangle(x: 10, y: 20, width: 200, height: 100)
        let dst = CDQuad(
            topLeft: CDPoint(0, 0),
            topRight: CDPoint(300, 12),
            bottomRight: CDPoint(280, 210),
            bottomLeft: CDPoint(18, 190)
        )
        let forward = try XCTUnwrap(CDHomography(from: src, to: dst))
        for (s, d) in zip(src.corners, dst.corners) {
            let p = try XCTUnwrap(forward.apply(s))
            XCTAssertEqual(p.x, d.x, accuracy: 1e-6)
            XCTAssertEqual(p.y, d.y, accuracy: 1e-6)
        }
        let back = try XCTUnwrap(CDHomography(from: dst, to: src))
        let mid = CDPoint(80, 70)
        let round = try XCTUnwrap(back.apply(try XCTUnwrap(forward.apply(mid))))
        XCTAssertEqual(round.x, mid.x, accuracy: 1e-4)
        XCTAssertEqual(round.y, mid.y, accuracy: 1e-4)

        let flat = CDQuad(
            topLeft: CDPoint(0, 0),
            topRight: CDPoint(1, 0),
            bottomRight: CDPoint(2, 0),
            bottomLeft: CDPoint(3, 0)
        )
        XCTAssertNil(CDHomography(from: flat, to: CDQuad.rectangle(x: 0, y: 0, width: 10, height: 10)))
    }

    func testJewelCaseDimensionsAndOutwardNormals() {
        let prims = JewelCaseGeometry.primitives(template: .standard, includeDisc: false)
        XCTAssertEqual(prims.map(\.name), ["front", "back", "spine", "edge", "top", "bottom"])
        let front = prims[0]
        XCTAssertEqual(span(front.positions, axis: 0), 0.142, accuracy: 1e-5)
        XCTAssertEqual(span(front.positions, axis: 1), 0.125, accuracy: 1e-5)
        XCTAssertEqual(front.positions[2], 0.005, accuracy: 1e-6)
        let spine = prims[2]
        XCTAssertEqual(span(spine.positions, axis: 2), 0.010, accuracy: 1e-5)
        XCTAssertEqual(spine.positions[0], -0.071, accuracy: 1e-5)
        for prim in prims {
            let n = triangleNormal(prim)
            let c = centroid(prim)
            let dot = c.x * n.x + c.y * n.y + c.z * n.z
            XCTAssertGreaterThan(dot, 0, prim.name)
        }
        let withDisc = JewelCaseGeometry.primitives(template: .standard, includeDisc: true)
        let disc = try! XCTUnwrap(withDisc.first { $0.name == "disc" })
        XCTAssertGreaterThan(triangleNormal(disc).z, 0.9)
    }

    func testGLBEmbedsCaseTexturesAndOptionalDisc() throws {
        let jpeg = Data([0xFF, 0xD8, 0xFF, 0xD9])
        let plain = JewelCaseModel.glb(jpegTextures: [.front: jpeg, .back: jpeg, .spine: jpeg])
        XCTAssertEqual([UInt8](plain.prefix(4)), Array("glTF".utf8))
        XCTAssertEqual(plain.withUnsafeBytes { $0.load(fromByteOffset: 4, as: UInt32.self) }, 2)
        let plainJSON = try glbJSONObject(plain)
        let plainNodes = try XCTUnwrap(plainJSON["nodes"] as? [[String: Any]])
        XCTAssertEqual(plainNodes.map { $0["name"] as? String }, ["jewel_case"])
        let materials = try XCTUnwrap(plainJSON["materials"] as? [[String: Any]])
        let names = Set(materials.compactMap { $0["name"] as? String })
        XCTAssertTrue(names.isSuperset(of: ["front", "back", "spine", "plastic"]))
        XCTAssertFalse(names.contains("disc"))
        XCTAssertTrue(plain.range(of: jpeg) != nil)
        let extras = try XCTUnwrap(plainNodes[0]["extras"] as? [String: Any])
        XCTAssertEqual(extras["template"] as? String, "jewel_case")
        XCTAssertEqual(number(extras["depthMM"]), 10)

        let withDisc = JewelCaseModel.glb(jpegTextures: [.front: jpeg, .back: jpeg, .spine: jpeg, .disc: jpeg])
        let discJSON = try glbJSONObject(withDisc)
        let discNodes = try XCTUnwrap(discJSON["nodes"] as? [[String: Any]])
        XCTAssertEqual(discNodes.map { $0["name"] as? String }, ["jewel_case", "disc"])
    }

    private func number(_ any: Any?) -> Double {
        (any as? NSNumber)?.doubleValue ?? -1
    }

    private func span(_ values: [Float], axis: Int) -> Double {
        var lo = Double.greatestFiniteMagnitude
        var hi = -Double.greatestFiniteMagnitude
        var i = axis
        while i < values.count {
            lo = min(lo, Double(values[i]))
            hi = max(hi, Double(values[i]))
            i += 3
        }
        return hi - lo
    }

    private func centroid(_ prim: JewelCaseGeometry.Primitive) -> Vec3 {
        var s = Vec3.zero
        let n = prim.positions.count / 3
        for i in 0..<n {
            s = s + Vec3(Double(prim.positions[i * 3]), Double(prim.positions[i * 3 + 1]), Double(prim.positions[i * 3 + 2]))
        }
        return s * (1 / Double(n))
    }

    private func triangleNormal(_ prim: JewelCaseGeometry.Primitive) -> Vec3 {
        func at(_ index: Int) -> Vec3 {
            let i = Int(prim.indices[index]) * 3
            return Vec3(Double(prim.positions[i]), Double(prim.positions[i + 1]), Double(prim.positions[i + 2]))
        }
        let a = at(0), b = at(1), c = at(2)
        return cross(b - a, c - a).normalized
    }

    private func glbJSONObject(_ data: Data) throws -> [String: Any] {
        let length = Int(data.withUnsafeBytes { $0.load(fromByteOffset: 12, as: UInt32.self) })
        let slice = data.subdata(in: 20..<(20 + length))
        return try XCTUnwrap(JSONSerialization.jsonObject(with: slice) as? [String: Any])
    }
}
