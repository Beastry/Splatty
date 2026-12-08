import Foundation
import SplattyZlib

/// Minimal ZIP reader for Mac `pack_ready_capture_zip.py` archives.
///
/// Supports store (method 0) and raw DEFLATE (method 8), including ZIP64 size
/// fields. Encryption, multi-disk archives, and symlinks are rejected.
/// `__MACOSX` and dotfiles are ignored, matching the packer.
enum ZipArchive {
    static let maxEntries = 10_000
    static let maxCentralDirectoryBytes: UInt64 = 32 * 1024 * 1024
    static let maxUncompressedFile: UInt64 = 1_500_000_000
    static let maxTotalUncompressed: UInt64 = 2_000_000_000

    struct Entry {
        var name: String
        var method: UInt16
        var flags: UInt16
        var crc32: UInt32
        var compressedSize: UInt64
        var uncompressedSize: UInt64
        var localHeaderOffset: UInt64
        var externalAttributes: UInt32
        var parts: [String]
        var isDirectory: Bool
        var isSymlink: Bool
        /// `__MACOSX` and dotfiles. Not extracted and not treated as the wrapper.
        var ignored: Bool
    }

    /// Files that belong to the capture, with one wrapper directory removed when
    /// every remaining file lives under that single top folder.
    static func extractCapture(at zipURL: URL, to captureRoot: URL) throws -> String? {
        let handle = try FileHandle(forReadingFrom: zipURL)
        defer { try? handle.close() }
        let entries = try readEntries(handle)
        let kept = try captureEntries(entries)
        try extract(kept.files, from: handle, to: captureRoot)
        return kept.wrapper
    }

    private struct Kept {
        var wrapper: String?
        var files: [(entry: Entry, parts: [String])]
    }

    private static func captureEntries(_ entries: [Entry]) throws -> Kept {
        var files: [Entry] = []
        for entry in entries {
            if entry.ignored { continue }
            if entry.isSymlink {
                throw ReadyZipImportError.symlinkRejected(entry.name)
            }
            if entry.isDirectory { continue }
            if entry.flags & 1 != 0 { throw ReadyZipImportError.encryptedArchive }
            guard !entry.parts.isEmpty else { throw ReadyZipImportError.unsafePath(entry.name) }
            files.append(entry)
        }
        guard !files.isEmpty else { throw ReadyZipImportError.missingMeta }

        let tops = Set(files.map { $0.parts[0] })
        let peel = files.allSatisfy { $0.parts.count >= 2 } && tops.count == 1
        let wrapper = peel ? tops.first : nil
        var relative: [(entry: Entry, parts: [String])] = []
        var seen = Set<String>()
        for entry in files {
            let parts = peel ? Array(entry.parts.dropFirst()) : entry.parts
            if parts.isEmpty { throw ReadyZipImportError.unsafePath(entry.name) }
            let key = parts.joined(separator: "/")
            if seen.contains(key) {
                throw ReadyZipImportError.invalidArchive("重复的文件：\(key)")
            }
            seen.insert(key)
            relative.append((entry, parts))
        }
        return Kept(wrapper: wrapper, files: relative)
    }

    private static func extract(_ files: [(entry: Entry, parts: [String])], from handle: FileHandle, to root: URL) throws {
        var total: UInt64 = 0
        for item in files {
            let entry = item.entry
            if entry.uncompressedSize > maxUncompressedFile || entry.compressedSize > maxUncompressedFile {
                throw ReadyZipImportError.tooLarge("\(item.parts.joined(separator: "/")) 超过单文件上限")
            }
            if total > maxTotalUncompressed || entry.uncompressedSize > maxTotalUncompressed - total {
                throw ReadyZipImportError.tooLarge("解压后的总体积超过上限")
            }
            total += entry.uncompressedSize
            if entry.method != 0 && entry.method != 8 {
                throw ReadyZipImportError.unsupportedCompression(method: Int(entry.method), path: entry.name)
            }
            if entry.method == 0 && entry.compressedSize != entry.uncompressedSize {
                throw ReadyZipImportError.invalidArchive("\(entry.name) 的 store 大小不一致")
            }
            let dest = try destination(root: root, parts: item.parts)
            let out = try openNewFile(at: dest)
            defer { try? out.close() }
            try handle.seek(toOffset: entry.localHeaderOffset)
            let dataOffset = try localDataOffset(handle, entry: entry)
            try handle.seek(toOffset: dataOffset)
            if entry.method == 0 {
                try copyStored(handle, entry: entry, to: out, path: item.parts.joined(separator: "/"))
            } else {
                try inflate(handle, entry: entry, to: out, path: item.parts.joined(separator: "/"))
            }
        }
    }

    private static func destination(root: URL, parts: [String]) throws -> URL {
        let fm = FileManager.default
        var dir = root
        for part in parts.dropLast() {
            dir = dir.appendingPathComponent(part, isDirectory: true)
            if fm.fileExists(atPath: dir.path) || ((try? fm.attributesOfItem(atPath: dir.path)) != nil) {
                let attrs = try fm.attributesOfItem(atPath: dir.path)
                let type = attrs[.type] as? FileAttributeType
                if type == .typeSymbolicLink {
                    throw ReadyZipImportError.symlinkRejected(parts.joined(separator: "/"))
                }
                if type != .typeDirectory {
                    throw ReadyZipImportError.invalidArchive("路径被文件挡住：\(parts.joined(separator: "/"))")
                }
            } else {
                try fm.createDirectory(at: dir, withIntermediateDirectories: false)
            }
        }
        let file = dir.appendingPathComponent(parts[parts.count - 1])
        if fm.fileExists(atPath: file.path) || ((try? fm.attributesOfItem(atPath: file.path)) != nil) {
            throw ReadyZipImportError.invalidArchive("重复的文件：\(parts.joined(separator: "/"))")
        }
        guard isInside(root: root, candidate: file) else {
            throw ReadyZipImportError.unsafePath(parts.joined(separator: "/"))
        }
        return file
    }

    private static func isInside(root: URL, candidate: URL) -> Bool {
        let rootPath = root.standardizedFileURL.path
        let path = candidate.standardizedFileURL.path
        let prefix = rootPath.hasSuffix("/") ? rootPath : rootPath + "/"
        return path == rootPath || path.hasPrefix(prefix)
    }

    private static func openNewFile(at url: URL) throws -> FileHandle {
        let fm = FileManager.default
        if !fm.createFile(atPath: url.path, contents: nil) {
            throw ReadyZipImportError.io("无法创建 \(url.lastPathComponent)")
        }
        return try FileHandle(forWritingTo: url)
    }

    private static func localDataOffset(_ handle: FileHandle, entry: Entry) throws -> UInt64 {
        let header = try readExact(handle, 30)
        let sig = ByteReader(data: header).peekU32(0)
        guard sig == 0x0403_4b50 else {
            throw ReadyZipImportError.invalidArchive("\(entry.name) 的本地文件头无效")
        }
        let flags = ByteReader(data: header).peekU16(6)
        if flags & 1 != 0 { throw ReadyZipImportError.encryptedArchive }
        let method = ByteReader(data: header).peekU16(8)
        if flags & (1 << 3) == 0 && method != entry.method {
            throw ReadyZipImportError.invalidArchive("\(entry.name) 的压缩方式前后不一致")
        }
        let nameLen = ByteReader(data: header).peekU16(26)
        let extraLen = ByteReader(data: header).peekU16(28)
        let start = entry.localHeaderOffset + 30 + UInt64(nameLen) + UInt64(extraLen)
        if flags & (1 << 3) == 0 {
            let localComp = ByteReader(data: header).peekU32(18)
            let localUncomp = ByteReader(data: header).peekU32(22)
            if UInt64(localComp) != entry.compressedSize && entry.compressedSize < 0xFFFF_FFFF {
                throw ReadyZipImportError.invalidArchive("\(entry.name) 的压缩大小前后不一致")
            }
            if UInt64(localUncomp) != entry.uncompressedSize && entry.uncompressedSize < 0xFFFF_FFFF {
                throw ReadyZipImportError.invalidArchive("\(entry.name) 的原始大小前后不一致")
            }
        }
        return start
    }

    private static func copyStored(_ handle: FileHandle, entry: Entry, to out: FileHandle, path: String) throws {
        var left = entry.compressedSize
        var crc: UInt32 = 0
        while left > 0 {
            let want = Int(min(left, 1024 * 1024))
            let chunk = try readExact(handle, want)
            crc = chunk.withUnsafeBytes { raw in
                splatty_crc32(crc, raw.bindMemory(to: UInt8.self).baseAddress, chunk.count)
            }
            try out.write(contentsOf: chunk)
            left -= UInt64(chunk.count)
        }
        guard crc == entry.crc32 else { throw ReadyZipImportError.checksumMismatch(path: path) }
    }

    private static func inflate(_ handle: FileHandle, entry: Entry, to out: FileHandle, path: String) throws {
        var crc: UInt32 = 0
        var produced: UInt64 = 0
        let rc = splatty_inflate_raw_fd(
            handle.fileDescriptor,
            entry.compressedSize,
            out.fileDescriptor,
            entry.uncompressedSize,
            &crc,
            &produced
        )
        switch rc {
        case 0:
            break
        case 2:
            throw ReadyZipImportError.tooLarge("\(path) 解压后超过声明的大小")
        default:
            throw ReadyZipImportError.inflateFailed(path: path)
        }
        guard produced == entry.uncompressedSize else {
            throw ReadyZipImportError.invalidArchive("\(path) 解压后大小是 \(produced)，zip 里写的是 \(entry.uncompressedSize)")
        }
        guard crc == entry.crc32 else { throw ReadyZipImportError.checksumMismatch(path: path) }
    }

    private static func readEntries(_ handle: FileHandle) throws -> [Entry] {
        let fileSize = try handle.seekToEnd()
        guard fileSize >= 22 else { throw ReadyZipImportError.invalidArchive("文件太小，不是 zip") }
        let window = min(fileSize, 22 + 65_535)
        try handle.seek(toOffset: fileSize - window)
        let tail = try readExact(handle, Int(window))
        let eocd = try findEOCD(in: tail)
        let eocdFileOffset = fileSize - window + UInt64(eocd)
        var cdOffset = UInt64(ByteReader(data: tail).peekU32(eocd + 16))
        var cdSize = UInt64(ByteReader(data: tail).peekU32(eocd + 12))
        var total = UInt64(ByteReader(data: tail).peekU16(eocd + 10))
        let disk = ByteReader(data: tail).peekU16(eocd + 4)
        if disk != 0 && disk != 0xFFFF {
            throw ReadyZipImportError.invalidArchive("不支持分卷 zip")
        }
        if cdOffset == 0xFFFF_FFFF || cdSize == 0xFFFF_FFFF || total == 0xFFFF || disk == 0xFFFF {
            let zip64 = try readZIP64(handle, tail: tail, eocdIndex: eocd, eocdFileOffset: eocdFileOffset)
            cdOffset = zip64.offset
            cdSize = zip64.size
            total = zip64.total
        }
        if total > UInt64(maxEntries) { throw ReadyZipImportError.tooLarge("zip 里的文件项太多") }
        if cdSize > maxCentralDirectoryBytes { throw ReadyZipImportError.tooLarge("zip 中央目录太大") }
        if cdOffset > fileSize || cdSize > fileSize - cdOffset {
            throw ReadyZipImportError.invalidArchive("zip 中央目录超出文件")
        }
        try handle.seek(toOffset: cdOffset)
        let cd = try readExact(handle, Int(cdSize))
        var reader = ByteReader(data: cd)
        var entries: [Entry] = []
        entries.reserveCapacity(Int(total))
        while reader.remaining > 0 {
            entries.append(try readCentralEntry(&reader))
            if entries.count > maxEntries { throw ReadyZipImportError.tooLarge("zip 里的文件项太多") }
        }
        if UInt64(entries.count) != total {
            throw ReadyZipImportError.invalidArchive("zip 中央目录的文件数对不上")
        }
        return entries
    }

    private struct ZIP64Location {
        var offset: UInt64
        var size: UInt64
        var total: UInt64
    }

    private static func readZIP64(_ handle: FileHandle, tail: Data, eocdIndex: Int, eocdFileOffset: UInt64) throws -> ZIP64Location {
        guard eocdIndex >= 20 else { throw ReadyZipImportError.invalidArchive("缺少 ZIP64 目录") }
        let loc = eocdIndex - 20
        guard ByteReader(data: tail).peekU32(loc) == 0x0706_4b50 else {
            throw ReadyZipImportError.invalidArchive("缺少 ZIP64 定位记录")
        }
        let recordOffset = ByteReader(data: tail).peekU64(loc + 8)
        try handle.seek(toOffset: recordOffset)
        let record = try readExact(handle, 56)
        guard ByteReader(data: record).peekU32(0) == 0x0606_4b50 else {
            throw ReadyZipImportError.invalidArchive("ZIP64 目录无效")
        }
        _ = eocdFileOffset
        return ZIP64Location(
            offset: ByteReader(data: record).peekU64(48),
            size: ByteReader(data: record).peekU64(40),
            total: ByteReader(data: record).peekU64(32)
        )
    }

    private static func readCentralEntry(_ reader: inout ByteReader) throws -> Entry {
        let start = reader.offset
        guard try reader.u32() == 0x0201_4b50 else {
            throw ReadyZipImportError.invalidArchive("zip 中央目录损坏")
        }
        _ = try reader.u16() // version made
        _ = try reader.u16() // version needed
        let flags = try reader.u16()
        let method = try reader.u16()
        _ = try reader.u16() // time
        _ = try reader.u16() // date
        let crc = try reader.u32()
        var compressed = UInt64(try reader.u32())
        var uncompressed = UInt64(try reader.u32())
        let nameLen = Int(try reader.u16())
        let extraLen = Int(try reader.u16())
        let commentLen = Int(try reader.u16())
        let diskStart = try reader.u16()
        _ = try reader.u16() // internal
        let external = try reader.u32()
        var localOffset = UInt64(try reader.u32())
        let nameData = try reader.bytes(nameLen)
        let extra = try reader.bytes(extraLen)
        _ = try reader.bytes(commentLen)
        if diskStart != 0 && diskStart != 0xFFFF {
            throw ReadyZipImportError.invalidArchive("不支持分卷 zip")
        }
        if compressed == 0xFFFF_FFFF || uncompressed == 0xFFFF_FFFF || localOffset == 0xFFFF_FFFF || diskStart == 0xFFFF {
            try applyZIP64Extra(extra, compressed: &compressed, uncompressed: &uncompressed, localOffset: &localOffset, diskStart: diskStart)
        }
        guard let name = String(data: nameData, encoding: .utf8), !name.isEmpty else {
            throw ReadyZipImportError.invalidArchive("zip 文件名不是 UTF-8（偏移 \(start)）")
        }
        let parsed = try parsePath(name)
        let mode = external >> 16
        let isLink = (mode & 0o170000) == 0o120000
        let isDir = parsed?.isDirectory == true || (mode & 0o170000) == 0o040000
        return Entry(
            name: name,
            method: method,
            flags: flags,
            crc32: crc,
            compressedSize: compressed,
            uncompressedSize: uncompressed,
            localHeaderOffset: localOffset,
            externalAttributes: external,
            parts: parsed?.parts ?? [],
            isDirectory: parsed == nil ? false : isDir,
            isSymlink: parsed == nil ? false : isLink,
            ignored: parsed == nil
        )
    }

    /// nil means "ignore this entry" (`__MACOSX`, dotfiles). A thrown error is unsafe.
    private static func parsePath(_ name: String) throws -> (parts: [String], isDirectory: Bool)? {
        var text = name.replacingOccurrences(of: "\\", with: "/")
        if text.hasPrefix("/") || (text.count >= 2 && text.dropFirst().first == ":" && (text.first?.isASCII == true) && (text.first?.isLetter == true)) {
            throw ReadyZipImportError.unsafePath(name)
        }
        let isDirectory = text.hasSuffix("/")
        if isDirectory { text.removeLast() }
        if text.isEmpty { throw ReadyZipImportError.unsafePath(name) }
        let raw = text.split(separator: "/", omittingEmptySubsequences: false).map(String.init)
        if raw.isEmpty { throw ReadyZipImportError.unsafePath(name) }
        for part in raw {
            if part.isEmpty || part == "." || part == ".." || part.contains("\0") {
                throw ReadyZipImportError.unsafePath(name)
            }
        }
        if raw.contains(where: { $0 == "__MACOSX" || $0.hasPrefix(".") }) {
            return nil
        }
        return (raw, isDirectory)
    }

    private static func applyZIP64Extra(_ extra: Data, compressed: inout UInt64, uncompressed: inout UInt64, localOffset: inout UInt64, diskStart: UInt16) throws {
        var reader = ByteReader(data: extra)
        while reader.remaining >= 4 {
            let id = try reader.u16()
            let size = Int(try reader.u16())
            let payload = try reader.bytes(size)
            guard id == 0x0001 else { continue }
            var values = ByteReader(data: payload)
            if uncompressed == 0xFFFF_FFFF { uncompressed = try values.u64() }
            if compressed == 0xFFFF_FFFF { compressed = try values.u64() }
            if localOffset == 0xFFFF_FFFF { localOffset = try values.u64() }
            if diskStart == 0xFFFF {
                let disk = try values.u32()
                if disk != 0 { throw ReadyZipImportError.invalidArchive("不支持分卷 zip") }
            }
            return
        }
        throw ReadyZipImportError.invalidArchive("ZIP64 扩展字段缺失")
    }

    private static func findEOCD(in tail: Data) throws -> Int {
        guard tail.count >= 22 else { throw ReadyZipImportError.invalidArchive("文件太小，不是 zip") }
        var index = tail.count - 22
        while index >= 0 {
            if ByteReader(data: tail).peekU32(index) == 0x0605_4b50 {
                let comment = Int(ByteReader(data: tail).peekU16(index + 20))
                if index + 22 + comment == tail.count { return index }
            }
            if index == 0 { break }
            index -= 1
        }
        throw ReadyZipImportError.invalidArchive("找不到 zip 目录尾")
    }

    private static func readExact(_ handle: FileHandle, _ count: Int) throws -> Data {
        if count == 0 { return Data() }
        var result = Data()
        result.reserveCapacity(count)
        while result.count < count {
            let need = count - result.count
            guard let chunk = try handle.read(upToCount: need), !chunk.isEmpty else {
                throw ReadyZipImportError.invalidArchive("zip 在读到 \(count) 字节前提前结束")
            }
            result.append(chunk)
        }
        return result
    }
}

struct ByteReader {
    let data: Data
    var offset: Int = 0

    var remaining: Int { data.count - offset }

    mutating func u16() throws -> UInt16 {
        let value = try boundedU16(offset)
        offset += 2
        return value
    }

    mutating func u32() throws -> UInt32 {
        let value = try boundedU32(offset)
        offset += 4
        return value
    }

    mutating func u64() throws -> UInt64 {
        let value = try boundedU64(offset)
        offset += 8
        return value
    }

    mutating func bytes(_ count: Int) throws -> Data {
        guard count >= 0, offset + count <= data.count else {
            throw ReadyZipImportError.invalidArchive("zip 结构被截断")
        }
        let slice = data.subdata(in: offset..<(offset + count))
        offset += count
        return slice
    }

    func boundedU16(_ index: Int) throws -> UInt16 {
        guard index >= 0, index + 2 <= data.count else {
            throw ReadyZipImportError.invalidArchive("zip 结构被截断")
        }
        return peekU16(index)
    }

    func boundedU32(_ index: Int) throws -> UInt32 {
        guard index >= 0, index + 4 <= data.count else {
            throw ReadyZipImportError.invalidArchive("zip 结构被截断")
        }
        return peekU32(index)
    }

    func boundedU64(_ index: Int) throws -> UInt64 {
        guard index >= 0, index + 8 <= data.count else {
            throw ReadyZipImportError.invalidArchive("zip 结构被截断")
        }
        return peekU64(index)
    }

    func peekU16(_ index: Int) -> UInt16 {
        guard index >= 0, index + 2 <= data.count else { return 0 }
        return UInt16(data[data.startIndex + index]) | (UInt16(data[data.startIndex + index + 1]) << 8)
    }

    func peekU32(_ index: Int) -> UInt32 {
        guard index >= 0, index + 4 <= data.count else { return 0 }
        let b0 = UInt32(data[data.startIndex + index])
        let b1 = UInt32(data[data.startIndex + index + 1])
        let b2 = UInt32(data[data.startIndex + index + 2])
        let b3 = UInt32(data[data.startIndex + index + 3])
        return b0 | (b1 << 8) | (b2 << 16) | (b3 << 24)
    }

    func peekU64(_ index: Int) -> UInt64 {
        guard index >= 0, index + 8 <= data.count else { return 0 }
        var value: UInt64 = 0
        for shift in 0..<8 {
            value |= UInt64(data[data.startIndex + index + shift]) << (8 * shift)
        }
        return value
    }
}

enum ZipCodec {
    static func crc32(of data: Data) -> UInt32 {
        data.withUnsafeBytes { raw in
            splatty_crc32(0, raw.bindMemory(to: UInt8.self).baseAddress, data.count)
        }
    }

    /// Raw DEFLATE (ZIP method 8) for fixtures. Imports use `splatty_inflate_raw_fd`.
    static func rawDeflate(_ data: Data) throws -> Data {
        let fm = FileManager.default
        let dir = fm.temporaryDirectory.appendingPathComponent("splatty-deflate-\(UUID().uuidString)", isDirectory: true)
        try fm.createDirectory(at: dir, withIntermediateDirectories: true)
        defer { try? fm.removeItem(at: dir) }
        let src = dir.appendingPathComponent("in")
        let dst = dir.appendingPathComponent("out")
        try data.write(to: src)
        guard fm.createFile(atPath: dst.path, contents: nil) else {
            throw ReadyZipImportError.io("无法创建 deflate 临时文件")
        }
        let input = try FileHandle(forReadingFrom: src)
        let output = try FileHandle(forWritingTo: dst)
        defer { try? input.close(); try? output.close() }
        var produced: UInt64 = 0
        let rc = splatty_deflate_raw_fd(input.fileDescriptor, UInt64(data.count), output.fileDescriptor, &produced)
        guard rc == 0 else { throw ReadyZipImportError.io("deflate 失败（\(rc)）") }
        let written = try Data(contentsOf: dst)
        guard UInt64(written.count) == produced else {
            throw ReadyZipImportError.io("deflate 写出的长度对不上")
        }
        return written
    }
}
