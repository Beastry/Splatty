import Foundation

/// Why a Mac ready zip was not written into the library.
///
/// This is not the Share.zip / capture-pack path. A capture pack is rejected
/// unless it already satisfies the ready-splat contract (`status == ready` and
/// a non-empty `splat/vNNN/splat.ply`). `transforms.json` and `raw/` are not
/// required and are not checked as a training input.
public enum ReadyZipImportError: Error, Equatable, Sendable, LocalizedError {
    case unreadableArchive(String)
    case invalidArchive(String)
    case encryptedArchive
    case unsupportedCompression(method: Int, path: String)
    case unsafePath(String)
    case symlinkRejected(String)
    case tooLarge(String)
    case missingMeta
    case metaNotJSON(String)
    case metaNotObject
    case metaUndecodable(String)
    case cdFaces
    case statusNotReady(found: String)
    case invalidSplatVersion(String)
    case missingPly(version: String)
    case emptyPly(version: String)
    case plyNotRegularFile(version: String)
    case unsafeFolderName
    /// `Documents/Splatty/<folder>` is already there. Nothing was overwritten.
    /// Pass `replaceExisting: true` only after the user confirms 替换.
    case alreadyExists(folder: String, name: String)
    case inflateFailed(path: String)
    case checksumMismatch(path: String)
    case io(String)

    public var errorDescription: String? {
        switch self {
        case .unreadableArchive(let reason):
            return "打不开这个 zip：\(reason)"
        case .invalidArchive(let reason):
            return "这个 zip 无法解压：\(reason)"
        case .encryptedArchive:
            return "不支持加密的 zip。"
        case .unsupportedCompression(let method, let path):
            return "不支持的压缩方式 \(method)（\(path)）。ready zip 需要 store 或 deflate。"
        case .unsafePath(let path):
            return "zip 里有不安全的路径：\(path)"
        case .symlinkRejected(let path):
            return "拒绝 zip 里的符号链接：\(path)"
        case .tooLarge(let reason):
            return "zip 太大：\(reason)"
        case .missingMeta:
            return "解压并剥掉一层包装文件夹后找不到 meta.json。zip 需要根目录有 meta.json，或只有一个捕获文件夹。"
        case .metaNotJSON(let reason):
            return "meta.json 不是合法的 JSON：\(reason)"
        case .metaNotObject:
            return "meta.json 必须是 JSON 对象。"
        case .metaUndecodable(let reason):
            return "meta.json 无法作为资料库物体读取：\(reason)"
        case .cdFaces:
            return "captureMode cd_faces 是光盘封面（faces/*.jpg + model.glb），不能导入为训练结果。见 docs/cd-capture.md。"
        case .statusNotReady(let found):
            return "meta.json 的 status 是 \(found)，需要 ready。拍摄用的 Share.zip 不能走这条导入。"
        case .invalidSplatVersion(let found):
            return "splatVersion 必须是 vNNN（3 位数字，例如 v001），现在是 \(found)。"
        case .missingPly(let version):
            return "缺少 splat/\(version)/splat.ply。"
        case .emptyPly(let version):
            return "splat/\(version)/splat.ply 是空文件。"
        case .plyNotRegularFile(let version):
            return "splat/\(version)/splat.ply 不是普通文件。"
        case .unsafeFolderName:
            return "meta.folder 和 zip 顶层文件夹名都不能作为资料库文件夹名。"
        case .alreadyExists(let folder, let name):
            return "资料库里已经有同名文件夹 \(folder)（\(name)）。默认不覆盖；确认替换后才会换掉它。"
        case .inflateFailed(let path):
            return "解压失败：\(path)"
        case .checksumMismatch(let path):
            return "校验和不匹配：\(path)"
        case .io(let reason):
            return "写入失败：\(reason)"
        }
    }
}

public struct ReadyZipImportResult: Equatable, Sendable {
    public var folder: String
    public var meta: AssetMeta
    /// True when an existing folder was replaced after `replaceExisting` was set.
    public var replacedExisting: Bool
}

/// Imports a zip produced by `Mac/train/pack_ready_capture_zip.py`.
///
/// Same-name policy: if `libraryRoot/<folder>` already exists and
/// `replaceExisting` is false, this throws `alreadyExists` and does not write.
/// The iPhone UI asks, then calls again with `replaceExisting: true`.
/// Replacement is validated in a temporary directory first. A failed zip never
/// deletes or partially overwrites the existing folder.
///
/// Folder name: `meta.folder` when that string is one safe path component;
/// otherwise the peeled zip top-level directory name. When the fallback is
/// used, `meta.json`'s `folder` field is rewritten so it matches the directory.
/// If the two names already agree, `meta.json` bytes are left unchanged.
public enum ReadyZipImporter {
    public static func importArchive(at zipURL: URL, into libraryRoot: URL, replaceExisting: Bool = false) throws -> ReadyZipImportResult {
        let fm = FileManager.default
        let scratch = fm.temporaryDirectory.appendingPathComponent("splatty-import-\(UUID().uuidString)", isDirectory: true)
        do {
            try fm.createDirectory(at: scratch, withIntermediateDirectories: true)
        } catch {
            throw ReadyZipImportError.io("无法创建临时目录：\(error.localizedDescription)")
        }
        defer { try? fm.removeItem(at: scratch) }

        let capture = scratch.appendingPathComponent("capture", isDirectory: true)
        try fm.createDirectory(at: capture, withIntermediateDirectories: true)
        let wrapper: String?
        do {
            wrapper = try ZipArchive.extractCapture(at: zipURL, to: capture)
        } catch let error as ReadyZipImportError {
            throw error
        } catch {
            throw ReadyZipImportError.unreadableArchive(error.localizedDescription)
        }

        let metaURL = capture.appendingPathComponent(AssetLayout.metaFile)
        guard fm.fileExists(atPath: metaURL.path) else { throw ReadyZipImportError.missingMeta }
        let metaData: Data
        do {
            metaData = try Data(contentsOf: metaURL)
        } catch {
            throw ReadyZipImportError.unreadableArchive("读不到 meta.json：\(error.localizedDescription)")
        }
        let checked = try validate(metaData: metaData, captureRoot: capture)
        let folder = try folderName(metaFolder: checked.meta.folder, wrapper: wrapper)
        var meta = checked.meta
        if meta.folder != folder {
            let rewritten = try rewritingFolder(checked.object, to: folder)
            do {
                try rewritten.write(to: metaURL, options: .atomic)
                meta = try AssetMeta.decode(rewritten)
            } catch let error as ReadyZipImportError {
                throw error
            } catch {
                throw ReadyZipImportError.metaUndecodable(error.localizedDescription)
            }
        }

        if !fm.fileExists(atPath: libraryRoot.path) {
            do {
                try fm.createDirectory(at: libraryRoot, withIntermediateDirectories: true)
            } catch {
                throw ReadyZipImportError.io("无法创建资料库目录：\(error.localizedDescription)")
            }
        }

        let destination = libraryRoot.appendingPathComponent(folder, isDirectory: true)
        let existed = itemExists(at: destination)
        if existed && !replaceExisting {
            throw ReadyZipImportError.alreadyExists(folder: folder, name: meta.name)
        }

        let staging = libraryRoot.appendingPathComponent(".import-\(UUID().uuidString)", isDirectory: true)
        defer {
            if fm.fileExists(atPath: staging.path) {
                try? fm.removeItem(at: staging)
            }
        }
        try relocate(capture, to: staging)

        if existed {
            let backup = libraryRoot.appendingPathComponent(".replaced-\(UUID().uuidString)", isDirectory: true)
            do {
                try fm.moveItem(at: destination, to: backup)
            } catch {
                throw ReadyZipImportError.io("无法移开已有文件夹 \(folder)：\(error.localizedDescription)")
            }
            do {
                try fm.moveItem(at: staging, to: destination)
            } catch {
                try? fm.moveItem(at: backup, to: destination)
                throw ReadyZipImportError.io("无法写入 \(folder)：\(error.localizedDescription)")
            }
            try? fm.removeItem(at: backup)
        } else {
            do {
                try fm.moveItem(at: staging, to: destination)
            } catch {
                try? fm.removeItem(at: staging)
                if itemExists(at: destination) {
                    throw ReadyZipImportError.alreadyExists(folder: folder, name: meta.name)
                }
                throw ReadyZipImportError.io("无法写入 \(folder)：\(error.localizedDescription)")
            }
        }
        return ReadyZipImportResult(folder: folder, meta: meta, replacedExisting: existed)
    }

    /// `v001` … `v999`, ASCII digits only. `v000` matches the Mac `vNNN` pattern.
    public static func isSplatVersion(_ name: String) -> Bool {
        guard name.utf8.count == 4, name.utf8.first == UInt8(ascii: "v") else { return false }
        return name.utf8.dropFirst().allSatisfy { $0 >= UInt8(ascii: "0") && $0 <= UInt8(ascii: "9") }
    }

    static func folderName(metaFolder: String, wrapper: String?) throws -> String {
        if isSafeFolderName(metaFolder) { return metaFolder }
        if let wrapper, isSafeFolderName(wrapper) { return wrapper }
        throw ReadyZipImportError.unsafeFolderName
    }

    /// One path component the library can list. Hidden names are rejected because
    /// `AssetStore` skips dot-entries.
    static func isSafeFolderName(_ name: String) -> Bool {
        if name.isEmpty || name == "." || name == ".." || name.hasPrefix(".") { return false }
        if name.count > 255 { return false }
        if name.contains("/") || name.contains("\\") || name.contains(":") || name.contains("\0") { return false }
        if name.unicodeScalars.contains(where: { $0.value < 0x20 || $0.value == 0x7F }) { return false }
        return true
    }

    private struct CheckedMeta {
        var object: [String: Any]
        var meta: AssetMeta
    }

    private static func validate(metaData: Data, captureRoot: URL) throws -> CheckedMeta {
        let object: Any
        do {
            object = try JSONSerialization.jsonObject(with: metaData)
        } catch {
            throw ReadyZipImportError.metaNotJSON(error.localizedDescription)
        }
        guard let dict = object as? [String: Any] else { throw ReadyZipImportError.metaNotObject }

        let mode = (dict["captureMode"] as? String) ?? (dict["capture_mode"] as? String)
        if mode == CaptureMode.cdFaces.rawValue { throw ReadyZipImportError.cdFaces }

        let status = dict["status"]
        if status == nil || status is NSNull {
            throw ReadyZipImportError.statusNotReady(found: "缺失")
        }
        guard let statusText = status as? String else {
            throw ReadyZipImportError.statusNotReady(found: String(describing: status!))
        }
        if statusText != AssetStatus.ready.rawValue {
            throw ReadyZipImportError.statusNotReady(found: statusText)
        }

        let versionValue = dict["splatVersion"]
        guard let version = versionValue as? String else {
            throw ReadyZipImportError.invalidSplatVersion(describeVersion(versionValue))
        }
        guard isSplatVersion(version) else {
            throw ReadyZipImportError.invalidSplatVersion(version.isEmpty ? "空字符串" : version)
        }
        try requirePly(in: captureRoot, version: version)

        let meta: AssetMeta
        do {
            meta = try AssetMeta.decode(metaData)
        } catch {
            throw ReadyZipImportError.metaUndecodable(error.localizedDescription)
        }
        guard meta.status == .ready else {
            throw ReadyZipImportError.statusNotReady(found: meta.status.rawValue)
        }
        guard meta.splatVersion == version else {
            throw ReadyZipImportError.invalidSplatVersion(meta.splatVersion ?? "null")
        }
        return CheckedMeta(object: dict, meta: meta)
    }

    private static func describeVersion(_ value: Any?) -> String {
        if value == nil || value is NSNull { return "null" }
        if let text = value as? String { return text.isEmpty ? "空字符串" : text }
        return String(describing: value!)
    }

    private static func requirePly(in capture: URL, version: String) throws {
        let splat = capture.appendingPathComponent(AssetLayout.splatFolder, isDirectory: true)
        let versionDir = splat.appendingPathComponent(version, isDirectory: true)
        let ply = versionDir.appendingPathComponent("splat.ply")
        try requireDirectory(splat, version: version)
        try requireDirectory(versionDir, version: version)
        let attrs: [FileAttributeKey: Any]
        do {
            attrs = try FileManager.default.attributesOfItem(atPath: ply.path)
        } catch {
            throw ReadyZipImportError.missingPly(version: version)
        }
        let type = attrs[.type] as? FileAttributeType
        if type == .typeSymbolicLink || type != .typeRegular {
            throw ReadyZipImportError.plyNotRegularFile(version: version)
        }
        if byteSize(attrs) == 0 {
            throw ReadyZipImportError.emptyPly(version: version)
        }
    }

    private static func requireDirectory(_ url: URL, version: String) throws {
        let attrs: [FileAttributeKey: Any]
        do {
            attrs = try FileManager.default.attributesOfItem(atPath: url.path)
        } catch {
            throw ReadyZipImportError.missingPly(version: version)
        }
        let type = attrs[.type] as? FileAttributeType
        if type == .typeSymbolicLink || type != .typeDirectory {
            throw ReadyZipImportError.plyNotRegularFile(version: version)
        }
    }

    private static func byteSize(_ attrs: [FileAttributeKey: Any]) -> UInt64 {
        if let number = attrs[.size] as? NSNumber { return number.uint64Value }
        if let number = attrs[.size] as? UInt64 { return number }
        if let number = attrs[.size] as? Int { return UInt64(number) }
        return 0
    }

    private static func rewritingFolder(_ object: [String: Any], to folder: String) throws -> Data {
        var copy = object
        copy["folder"] = folder
        guard JSONSerialization.isValidJSONObject(copy) else {
            throw ReadyZipImportError.metaUndecodable("改写 folder 后的 meta.json 不是 JSON")
        }
        do {
            return try JSONSerialization.data(withJSONObject: copy, options: [.prettyPrinted, .sortedKeys])
        } catch {
            throw ReadyZipImportError.metaUndecodable(error.localizedDescription)
        }
    }

    private static func itemExists(at url: URL) -> Bool {
        (try? FileManager.default.attributesOfItem(atPath: url.path)) != nil
    }

    /// `moveItem` across volumes (tmp → Documents) falls back to copy.
    /// The final swap inside the library uses `moveItem`, which is a rename.
    private static func relocate(_ source: URL, to destination: URL) throws {
        let fm = FileManager.default
        do {
            try fm.moveItem(at: source, to: destination)
        } catch {
            do {
                try fm.copyItem(at: source, to: destination)
                try? fm.removeItem(at: source)
            } catch {
                try? fm.removeItem(at: destination)
                throw ReadyZipImportError.io(error.localizedDescription)
            }
        }
    }
}
