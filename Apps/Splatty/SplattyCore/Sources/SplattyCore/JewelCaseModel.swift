import Foundation

/// Textured jewel-case glTF binary (`.glb`). Metres, Y-up. Front is +Z, spine is −X.
/// Slim cases and paper sleeves use this same box in v1. The disc mesh is included only
/// when a disc JPEG is passed in; it sits inside the case (the viewer opens the case itself).
public enum JewelCaseModel {
    public static func glb(template: JewelCaseTemplate = .standard, jpegTextures: [CDFace: Data]) -> Data {
        let includeDisc = jpegTextures[.disc] != nil
        let prims = JewelCaseGeometry.primitives(template: template, includeDisc: includeDisc)
        return GLBEncoder.encode(template: template, primitives: prims, jpegTextures: jpegTextures)
    }
}

enum JewelCaseGeometry {
    struct Primitive {
        var name: String
        var positions: [Float]
        var normals: [Float]
        var uvs: [Float]
        var indices: [UInt16]
    }

    static func primitives(template: JewelCaseTemplate, includeDisc: Bool) -> [Primitive] {
        let hw = template.widthMeters / 2
        let hh = template.heightMeters / 2
        let hd = template.depthMeters / 2
        var prims = [
            quad(name: "front", center: Vec3(0, 0, hd), normal: Vec3(0, 0, 1), halfRight: hw, halfUp: hh),
            quad(name: "back", center: Vec3(0, 0, -hd), normal: Vec3(0, 0, -1), halfRight: hw, halfUp: hh),
            quad(name: "spine", center: Vec3(-hw, 0, 0), normal: Vec3(-1, 0, 0), halfRight: hd, halfUp: hh),
            quad(name: "edge", center: Vec3(hw, 0, 0), normal: Vec3(1, 0, 0), halfRight: hd, halfUp: hh),
            quad(name: "top", center: Vec3(0, hh, 0), normal: Vec3(0, 1, 0), halfRight: hw, halfUp: hd),
            quad(name: "bottom", center: Vec3(0, -hh, 0), normal: Vec3(0, -1, 0), halfRight: hw, halfUp: hd),
        ]
        if includeDisc {
            prims.append(disc(name: "disc", radius: 0.060, segments: 32))
        }
        return prims
    }

    /// `cross(right, up) == normal`, so the quad is CCW when viewed from outside.
    static func quad(name: String, center: Vec3, normal: Vec3, halfRight: Double, halfUp: Double) -> Primitive {
        let n = normal.normalized
        var upHint = Vec3(0, 1, 0)
        if abs(n.dot(upHint)) > 0.9 { upHint = Vec3(0, 0, -1) }
        let up = (upHint - n * upHint.dot(n)).normalized
        let right = cross(up, n).normalized
        let r = right * halfRight
        let u = up * halfUp
        let corners = [center - r - u, center + r - u, center + r + u, center - r + u]
        // UV (0,0) is the top-left of the photo.
        let uvList: [(Float, Float)] = [(0, 1), (1, 1), (1, 0), (0, 0)]
        var positions: [Float] = []
        var normals: [Float] = []
        var uvs: [Float] = []
        for (corner, uv) in zip(corners, uvList) {
            positions.append(contentsOf: [Float(corner.x), Float(corner.y), Float(corner.z)])
            normals.append(contentsOf: [Float(n.x), Float(n.y), Float(n.z)])
            uvs.append(contentsOf: [uv.0, uv.1])
        }
        return Primitive(name: name, positions: positions, normals: normals, uvs: uvs, indices: [0, 1, 2, 0, 2, 3])
    }

    static func disc(name: String, radius: Double, segments: Int) -> Primitive {
        var positions: [Float] = [0, 0, 0]
        var normals: [Float] = [0, 0, 1]
        var uvs: [Float] = [0.5, 0.5]
        var indices: [UInt16] = []
        for i in 0..<segments {
            let theta = Double(i) / Double(segments) * 2 * Double.pi
            positions.append(contentsOf: [Float(radius * cos(theta)), Float(radius * sin(theta)), 0])
            normals.append(contentsOf: [0, 0, 1])
            uvs.append(contentsOf: [Float(0.5 + 0.5 * cos(theta)), Float(0.5 - 0.5 * sin(theta))])
        }
        for i in 0..<segments {
            let a = UInt16(1 + i)
            let b = UInt16(1 + ((i + 1) % segments))
            indices.append(contentsOf: [0, a, b])
        }
        return Primitive(name: name, positions: positions, normals: normals, uvs: uvs, indices: indices)
    }
}

func cross(_ a: Vec3, _ b: Vec3) -> Vec3 {
    Vec3(a.y * b.z - a.z * b.y, a.z * b.x - a.x * b.z, a.x * b.y - a.y * b.x)
}

enum GLBEncoder {
    static func encode(template: JewelCaseTemplate, primitives: [JewelCaseGeometry.Primitive],
                       jpegTextures: [CDFace: Data]) -> Data {
        var bin = BinWriter()
        var bufferViews: [[String: Any]] = []
        var accessors: [[String: Any]] = []
        var materials: [[String: Any]] = []
        var textures: [[String: Any]] = []
        var images: [[String: Any]] = []

        let plasticIndex = 0
        materials.append([
            "name": "plastic",
            "pbrMetallicRoughness": [
                "baseColorFactor": [0.78, 0.80, 0.82, 1.0],
                "metallicFactor": 0.06,
                "roughnessFactor": 0.38,
            ],
        ])

        func addImage(_ name: String, _ bytes: Data) -> Int {
            let view = bin.append(bytes)
            let viewIndex = bufferViews.count
            bufferViews.append([
                "buffer": 0,
                "byteOffset": view.offset,
                "byteLength": view.length,
            ])
            let imageIndex = images.count
            images.append([
                "name": name,
                "mimeType": "image/jpeg",
                "bufferView": viewIndex,
            ])
            let textureIndex = textures.count
            textures.append(["sampler": 0, "source": imageIndex])
            return textureIndex
        }

        func material(named name: String, texture: Int?, doubleSided: Bool) -> Int {
            var pbr: [String: Any] = [
                "metallicFactor": 0.04,
                "roughnessFactor": 0.42,
            ]
            if let texture {
                pbr["baseColorTexture"] = ["index": texture]
            } else {
                pbr["baseColorFactor"] = [0.78, 0.80, 0.82, 1.0]
            }
            var mat: [String: Any] = [
                "name": name,
                "pbrMetallicRoughness": pbr,
            ]
            if doubleSided { mat["doubleSided"] = true }
            let index = materials.count
            materials.append(mat)
            return index
        }

        var materialIndex: [String: Int] = [:]
        for face in [CDFace.front, .back, .spine, .disc] {
            if let jpeg = jpegTextures[face] {
                let tex = addImage(face.rawValue, jpeg)
                materialIndex[face.rawValue] = material(named: face.rawValue, texture: tex, doubleSided: face == .disc)
            }
        }

        func accessor(view: Int, count: Int, type: String, component: Int, targetMin: [Double]? = nil, targetMax: [Double]? = nil) -> Int {
            var acc: [String: Any] = [
                "bufferView": view,
                "byteOffset": 0,
                "componentType": component,
                "count": count,
                "type": type,
            ]
            if let targetMin { acc["min"] = targetMin }
            if let targetMax { acc["max"] = targetMax }
            let index = accessors.count
            accessors.append(acc)
            return index
        }

        func geometryViews(_ prim: JewelCaseGeometry.Primitive) -> (pos: Int, nrm: Int, uv: Int, idx: Int) {
            let pos = bin.appendFloats(prim.positions)
            let posView = bufferViews.count
            bufferViews.append(viewDict(pos, target: 34962))
            let nrm = bin.appendFloats(prim.normals)
            let nrmView = bufferViews.count
            bufferViews.append(viewDict(nrm, target: 34962))
            let uv = bin.appendFloats(prim.uvs)
            let uvView = bufferViews.count
            bufferViews.append(viewDict(uv, target: 34962))
            let idx = bin.appendUInt16s(prim.indices)
            let idxView = bufferViews.count
            bufferViews.append(viewDict(idx, target: 34963))
            let (minP, maxP) = bounds(prim.positions, stride: 3)
            let posAcc = accessor(view: posView, count: prim.positions.count / 3, type: "VEC3", component: 5126, targetMin: minP, targetMax: maxP)
            let nrmAcc = accessor(view: nrmView, count: prim.normals.count / 3, type: "VEC3", component: 5126)
            let uvAcc = accessor(view: uvView, count: prim.uvs.count / 2, type: "VEC2", component: 5126)
            let idxAcc = accessor(view: idxView, count: prim.indices.count, type: "SCALAR", component: 5123)
            return (posAcc, nrmAcc, uvAcc, idxAcc)
        }

        func primitiveJSON(_ prim: JewelCaseGeometry.Primitive) -> [String: Any] {
            let g = geometryViews(prim)
            let mat = materialIndex[prim.name] ?? plasticIndex
            return [
                "attributes": ["POSITION": g.pos, "NORMAL": g.nrm, "TEXCOORD_0": g.uv],
                "indices": g.idx,
                "material": mat,
            ]
        }

        let casePrims = primitives.filter { $0.name != "disc" }
        let discPrims = primitives.filter { $0.name == "disc" }
        var meshes: [[String: Any]] = [[
            "name": "jewel_case",
            "primitives": casePrims.map(primitiveJSON),
        ]]
        var nodes: [[String: Any]] = [[
            "name": "jewel_case",
            "mesh": 0,
            "extras": [
                "template": template.id,
                "widthMM": template.widthMM,
                "heightMM": template.heightMM,
                "depthMM": template.depthMM,
            ],
        ]]
        var sceneNodes = [0]
        if !discPrims.isEmpty {
            meshes.append([
                "name": "disc",
                "primitives": discPrims.map(primitiveJSON),
            ])
            nodes.append(["name": "disc", "mesh": 1])
            sceneNodes.append(1)
        }

        bin.pad(to: 4)
        let root: [String: Any] = [
            "asset": ["version": "2.0", "generator": "Splatty jewel case"],
            "scene": 0,
            "scenes": [["name": "CD", "nodes": sceneNodes]],
            "nodes": nodes,
            "meshes": meshes,
            "materials": materials,
            "textures": textures,
            "images": images,
            "samplers": [[
                "magFilter": 9729,
                "minFilter": 9729,
                "wrapS": 33071,
                "wrapT": 33071,
            ]],
            "buffers": [["byteLength": bin.data.count]],
            "bufferViews": bufferViews,
            "accessors": accessors,
        ]
        let json = try! JSONSerialization.data(withJSONObject: root, options: [.sortedKeys])
        return pack(json: json, bin: bin.data)
    }

    private static func viewDict(_ span: (offset: Int, length: Int), target: Int) -> [String: Any] {
        [
            "buffer": 0,
            "byteOffset": span.offset,
            "byteLength": span.length,
            "target": target,
        ]
    }

    private static func bounds(_ values: [Float], stride: Int) -> ([Double], [Double]) {
        var lo = [Double](repeating: .greatestFiniteMagnitude, count: stride)
        var hi = [Double](repeating: -.greatestFiniteMagnitude, count: stride)
        var i = 0
        while i < values.count {
            for k in 0..<stride {
                let v = Double(values[i + k])
                lo[k] = min(lo[k], v)
                hi[k] = max(hi[k], v)
            }
            i += stride
        }
        return (lo, hi)
    }

    private static func pack(json: Data, bin: Data) -> Data {
        var jsonPad = json
        while jsonPad.count % 4 != 0 { jsonPad.append(0x20) }
        var binPad = bin
        while binPad.count % 4 != 0 { binPad.append(0) }
        let total = 12 + 8 + jsonPad.count + 8 + binPad.count
        var out = Data()
        out.append(contentsOf: Array("glTF".utf8))
        appendU32(2, to: &out)
        appendU32(UInt32(total), to: &out)
        appendU32(UInt32(jsonPad.count), to: &out)
        appendU32(0x4E4F534A, to: &out)
        out.append(jsonPad)
        appendU32(UInt32(binPad.count), to: &out)
        appendU32(0x004E4942, to: &out)
        out.append(binPad)
        return out
    }

    private static func appendU32(_ value: UInt32, to data: inout Data) {
        var le = value.littleEndian
        withUnsafeBytes(of: &le) { data.append(contentsOf: $0) }
    }
}

struct BinWriter {
    var data = Data()

    mutating func pad(to alignment: Int) {
        while data.count % alignment != 0 { data.append(0) }
    }

    mutating func appendFloats(_ values: [Float]) -> (offset: Int, length: Int) {
        pad(to: 4)
        let offset = data.count
        for value in values {
            var bits = value.bitPattern.littleEndian
            withUnsafeBytes(of: &bits) { data.append(contentsOf: $0) }
        }
        return (offset, data.count - offset)
    }

    mutating func appendUInt16s(_ values: [UInt16]) -> (offset: Int, length: Int) {
        pad(to: 4)
        let offset = data.count
        for value in values {
            var bits = value.littleEndian
            withUnsafeBytes(of: &bits) { data.append(contentsOf: $0) }
        }
        return (offset, data.count - offset)
    }

    mutating func append(_ bytes: Data) -> (offset: Int, length: Int) {
        pad(to: 4)
        let offset = data.count
        data.append(bytes)
        return (offset, bytes.count)
    }
}
