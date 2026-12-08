import Foundation

/// Phone preview budgets. The iPhone app reads these for the Metal view's scale and
/// frame cap; `Apps/Splatty/README.md` and `docs/architecture.md` quote the same numbers.
///
/// A file over either size limit is refused before the body is read. Files under the
/// limit are not downsampled. Decoding still peaks at several times the file size, so a
/// low-memory device can still be jetsam-killed; that is not a crash inside the preview.
public struct SplatPreviewLimits: Equatable, Sendable {
    public var maxVertices: Int
    public var maxFileBytes: Int
    /// `MTKView.contentScaleFactor` cap. A 393×852 pt portrait view stays at or under ~786×1704 px.
    public var maxContentScale: Double
    public var targetFramesPerSecond: Int

    public init(maxVertices: Int, maxFileBytes: Int, maxContentScale: Double = 2, targetFramesPerSecond: Int = 30) {
        self.maxVertices = maxVertices
        self.maxFileBytes = maxFileBytes
        self.maxContentScale = maxContentScale
        self.targetFramesPerSecond = targetFramesPerSecond
    }

    public static let phone = SplatPreviewLimits(
        maxVertices: 2_000_000,
        maxFileBytes: 256 * 1024 * 1024,
        maxContentScale: 2,
        targetFramesPerSecond: 30
    )
}

/// Why a capture must not open a gaussian preview. Opening one of these is a failure
/// message, not an empty successful viewer.
public enum SplatPreviewBlock: Equatable, Sendable {
    case notReady(AssetStatus)
    case missingVersion
    case unsafeVersion
    case missingFile(relativePath: String)
    case emptyFile(relativePath: String)
    case corrupt(relativePath: String, detail: String)
    case tooLarge(relativePath: String, vertexCount: Int, fileBytes: Int, limits: SplatPreviewLimits)

    public var message: String {
        switch self {
        case .notReady(let status):
            "状态是 \(status.rawValue)，不能预览。只有 ready 会打开已经在磁盘上的 splat.ply，预览不会训练。"
        case .missingVersion:
            "meta.json 没有 splatVersion，所以没有 splat/<版本>/splat.ply 可预览。"
        case .unsafeVersion:
            "splatVersion 只能是一个文件夹名，不能包含路径。"
        case .missingFile(let path):
            "找不到 \(path)。把 Mac 写出的 splat.ply 放回这个物体目录后再预览。这一步不会训练，也不会上传。"
        case .emptyFile(let path):
            "\(path) 是空文件，无法预览。"
        case .corrupt(let path, let detail):
            "\(path) 损坏或不是 3D 高斯 ply：\(detail)"
        case .tooLarge(let path, let vertices, let bytes, let limits):
            "\(path) 有 \(vertices) 个点、\(bytes) 字节，超过手机预览上限（\(limits.maxVertices) 点或 \(limits.maxFileBytes) 字节）。请在 Mac 上查看，或先减点再放回手机。预览不会降采样，也不会训练。"
        }
    }
}

public enum SplatPreviewDecision: Equatable, Sendable {
    case open(url: URL, vertexCount: Int, fileBytes: Int)
    case unavailable(SplatPreviewBlock)
}

/// Decides whether the iPhone preview may open. Reads at most the PLY header plus the
/// file size. Does not train, upload, or touch `raw/`.
public enum SplatPreviewGate {
    /// Bytes of the file examined while looking for `end_header`.
    public static let maxHeaderBytes = 1 << 20

    public static func decide(meta: AssetMeta, layout: AssetLayout, limits: SplatPreviewLimits = .phone) -> SplatPreviewDecision {
        guard meta.status == .ready else {
            return .unavailable(.notReady(meta.status))
        }
        guard let version = meta.splatVersion?.trimmingCharacters(in: .whitespacesAndNewlines), !version.isEmpty else {
            return .unavailable(.missingVersion)
        }
        guard isSinglePathComponent(version) else {
            return .unavailable(.unsafeVersion)
        }
        let url = layout.canonicalSplatPLY(version: version)
        return inspectFile(at: url, relativePath: AssetLayout.relativeSplatPLY(version: version), limits: limits)
    }

    /// File-only check used again when the preview screen appears, so a ply that
    /// vanished or grew past the cap does not open as a blank success.
    public static func inspectFile(at url: URL, relativePath: String, limits: SplatPreviewLimits = .phone) -> SplatPreviewDecision {
        let fm = FileManager.default
        var isDirectory: ObjCBool = false
        guard fm.fileExists(atPath: url.path, isDirectory: &isDirectory), !isDirectory.boolValue else {
            return .unavailable(.missingFile(relativePath: relativePath))
        }

        let fileBytes: Int
        do {
            let values = try url.resourceValues(forKeys: [.fileSizeKey])
            fileBytes = values.fileSize ?? 0
        } catch {
            return .unavailable(.corrupt(relativePath: relativePath, detail: error.localizedDescription))
        }
        if fileBytes == 0 {
            return .unavailable(.emptyFile(relativePath: relativePath))
        }

        let prefix: Data
        do {
            prefix = try readPrefix(url: url, limit: min(fileBytes, maxHeaderBytes))
        } catch {
            return .unavailable(.corrupt(relativePath: relativePath, detail: error.localizedDescription))
        }

        if fileBytes > limits.maxFileBytes {
            let vertices = (try? GaussianPLYHeader.parse(prefix, fileBytes: fileBytes).vertexCount) ?? 0
            return .unavailable(.tooLarge(relativePath: relativePath, vertexCount: vertices, fileBytes: fileBytes, limits: limits))
        }

        let header: GaussianPLYHeader
        do {
            header = try GaussianPLYHeader.parse(prefix, fileBytes: fileBytes)
        } catch let error as GaussianPLYHeader.Problem {
            return .unavailable(.corrupt(relativePath: relativePath, detail: error.detail))
        } catch {
            return .unavailable(.corrupt(relativePath: relativePath, detail: String(describing: error)))
        }

        if header.vertexCount > limits.maxVertices {
            return .unavailable(.tooLarge(relativePath: relativePath, vertexCount: header.vertexCount, fileBytes: fileBytes, limits: limits))
        }
        return .open(url: url, vertexCount: header.vertexCount, fileBytes: fileBytes)
    }

    private static func isSinglePathComponent(_ version: String) -> Bool {
        version != "." && version != ".." && !version.contains("/") && !version.contains("\\") && !version.contains("\0")
    }

    private static func readPrefix(url: URL, limit: Int) throws -> Data {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        return try handle.read(upToCount: limit) ?? Data()
    }
}

/// 3DGS PLY header. MetalSplatter's reader accepts this shape: one `vertex` element,
/// float `x y z opacity scale_* rot_*`, and either float `f_dc_0..2` (with all 45
/// `f_rest_*` or none) or `red/green/blue`.
struct GaussianPLYHeader: Equatable, Sendable {
    enum Format: Equatable, Sendable {
        case binaryLittleEndian
        case ascii
    }

    var format: Format
    var vertexCount: Int
    var headerBytes: Int

    enum Problem: Error, Equatable {
        case notPLY
        case noEndHeader
        case badLine(String)
        case format(String)
        case noVertex
        case multipleVertex
        case missing(String)
        case partialSH
        case noPoints
        case truncated(have: Int, need: Int)
        case variableProperty(String)

        var detail: String {
            switch self {
            case .notPLY:
                "文件不是 ply"
            case .noEndHeader:
                "文件头里没有 end_header"
            case .badLine(let line):
                "无法识别的头部行：\(line)"
            case .format(let format):
                "format \(format) 不能预览（只接受 binary_little_endian 或 ascii）"
            case .noVertex:
                "没有 vertex 元素"
            case .multipleVertex:
                "不止一个 vertex 元素"
            case .missing(let name):
                "缺少属性 \(name)"
            case .partialSH:
                "有 f_rest_0，但没有完整的 f_rest_0 到 f_rest_44。预览只接受没有高阶球谐，或全部 45 个 f_rest"
            case .noPoints:
                "没有顶点"
            case .truncated(let have, let need):
                "二进制体比声明短（文件 \(have) 字节，至少需要 \(need)）"
            case .variableProperty(let name):
                "属性 \(name) 是变长或未知类型，无法确认文件完整"
            }
        }
    }

    static func parse(_ prefix: Data, fileBytes: Int) throws -> GaussianPLYHeader {
        let bytes = [UInt8](prefix)
        let (lines, headerBytes) = try linesThroughEndHeader(bytes)
        guard lines.first?.caseInsensitiveCompare("ply") == .orderedSame else { throw Problem.notPLY }

        var format: Format?
        var elements: [Element] = []
        var current: Element?
        func flush() {
            if let current { elements.append(current) }
            current = nil
        }

        for line in lines.dropFirst() {
            if line == "end_header" { break }
            if line.isEmpty || line.hasPrefix("comment") || line.hasPrefix("obj_info") { continue }
            let parts = line.split(whereSeparator: { $0 == " " || $0 == "\t" }).map(String.init)
            guard let keyword = parts.first else { continue }
            switch keyword {
            case "format":
                guard parts.count >= 2 else { throw Problem.badLine(line) }
                switch parts[1] {
                case "binary_little_endian": format = .binaryLittleEndian
                case "ascii": format = .ascii
                default: throw Problem.format(parts[1])
                }
            case "element":
                flush()
                guard parts.count >= 3, let count = Int(parts[2]), count >= 0 else { throw Problem.badLine(line) }
                current = Element(name: parts[1], count: count, properties: [])
            case "property":
                guard var element = current else { throw Problem.badLine(line) }
                if parts.count >= 2, parts[1] == "list" {
                    let name = parts.count >= 5 ? parts[4] : "list"
                    throw Problem.variableProperty(name)
                }
                guard parts.count >= 3 else { throw Problem.badLine(line) }
                let type = parts[1]
                let name = parts[2]
                guard let width = scalarWidth(type) else { throw Problem.variableProperty(name) }
                element.properties.append(Property(name: name, type: type, width: width))
                current = element
            default:
                throw Problem.badLine(line)
            }
        }
        flush()
        guard let format else { throw Problem.format("missing") }

        let vertices = elements.filter { $0.name == "vertex" }
        guard let vertex = vertices.first else { throw Problem.noVertex }
        guard vertices.count == 1 else { throw Problem.multipleVertex }
        guard vertex.count > 0 else { throw Problem.noPoints }
        try requireGaussian(vertex)

        if format == .binaryLittleEndian {
            var body = 0
            for element in elements {
                let stride = try element.strideBytes()
                let product = stride.multipliedReportingOverflow(by: element.count)
                guard !product.overflow else { throw Problem.truncated(have: fileBytes, need: Int.max) }
                let sum = body.addingReportingOverflow(product.partialValue)
                guard !sum.overflow else { throw Problem.truncated(have: fileBytes, need: Int.max) }
                body = sum.partialValue
            }
            let need = headerBytes.addingReportingOverflow(body)
            guard !need.overflow else { throw Problem.truncated(have: fileBytes, need: Int.max) }
            guard fileBytes >= need.partialValue else {
                throw Problem.truncated(have: fileBytes, need: need.partialValue)
            }
        } else if fileBytes <= headerBytes {
            throw Problem.truncated(have: fileBytes, need: headerBytes + 1)
        }

        return GaussianPLYHeader(format: format, vertexCount: vertex.count, headerBytes: headerBytes)
    }

    private static func requireGaussian(_ vertex: Element) throws {
        for name in ["x", "y", "z", "opacity", "scale_0", "scale_1", "scale_2", "rot_0", "rot_1", "rot_2", "rot_3"] {
            guard vertex.properties.contains(where: { $0.name == name && $0.isFloat32 }) else {
                throw Problem.missing("float \(name)")
            }
        }
        let dc = ["f_dc_0", "f_dc_1", "f_dc_2"]
        let hasDC = dc.allSatisfy { name in vertex.properties.contains { $0.name == name && $0.isFloat32 } }
        if hasDC {
            let rest = vertex.properties.filter { $0.name.hasPrefix("f_rest_") }.map(\.name)
            if rest.contains("f_rest_0") {
                for index in 0..<45 {
                    let name = "f_rest_\(index)"
                    guard vertex.properties.contains(where: { $0.name == name && $0.isFloat32 }) else {
                        throw Problem.partialSH
                    }
                }
            }
            return
        }
        let colors = ["red", "green", "blue"].compactMap { name in vertex.properties.first { $0.name == name } }
        guard colors.count == 3 else { throw Problem.missing("float f_dc_0/1/2 或 red/green/blue") }
        let kinds = Set(colors.map { $0.isFloat32 ? "float" : ($0.type == "uchar" || $0.type == "uint8" ? "uchar" : $0.type) })
        guard kinds.count == 1, kinds.first == "float" || kinds.first == "uchar" else {
            throw Problem.missing("类型一致的 red/green/blue（float 或 uchar）")
        }
    }

    private static func linesThroughEndHeader(_ bytes: [UInt8]) throws -> ([String], Int) {
        var lines: [String] = []
        var index = 0
        while index < bytes.count {
            var end = index
            while end < bytes.count, bytes[end] != 10, bytes[end] != 13 { end += 1 }
            guard end < bytes.count else { throw Problem.noEndHeader }
            let line = String(decoding: bytes[index..<end], as: UTF8.self)
                .trimmingCharacters(in: .whitespaces)
            var next = end
            if next < bytes.count, bytes[next] == 13 { next += 1 }
            if next < bytes.count, bytes[next] == 10 { next += 1 }
            lines.append(line)
            index = next
            if line == "end_header" { return (lines, index) }
        }
        throw Problem.noEndHeader
    }

    private static func scalarWidth(_ type: String) -> Int? {
        switch type {
        case "char", "uchar", "int8", "uint8": 1
        case "short", "ushort", "int16", "uint16": 2
        case "int", "uint", "float", "int32", "uint32", "float32": 4
        case "double", "float64", "int64", "uint64": 8
        default: nil
        }
    }

    private struct Property: Equatable {
        var name: String
        var type: String
        var width: Int
        var isFloat32: Bool { type == "float" || type == "float32" }
    }

    private struct Element {
        var name: String
        var count: Int
        var properties: [Property]

        func strideBytes() throws -> Int {
            var total = 0
            for property in properties {
                let sum = total.addingReportingOverflow(property.width)
                guard !sum.overflow else { throw Problem.variableProperty(property.name) }
                total = sum.partialValue
            }
            return total
        }
    }
}
