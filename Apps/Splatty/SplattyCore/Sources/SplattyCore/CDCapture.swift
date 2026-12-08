import Foundation

/// One photograph of a CD jewel case. The disc label is optional and never blocks export.
public enum CDFace: String, Codable, CaseIterable, Sendable, Identifiable {
    case front, back, spine, disc
    public var id: String { rawValue }

    public static let required: [CDFace] = [.front, .back, .spine]

    public var isRequired: Bool { self != .disc }

    /// File name inside `faces/`.
    public var fileName: String {
        switch self {
        case .front: "front.jpg"
        case .back: "back.jpg"
        case .spine: "spine.jpg"
        case .disc: "disc.jpg"
        }
    }
}

/// Standard jewel case, about 142×125×10 mm. Slim cases and paper sleeves share this mesh in v1.
public struct JewelCaseTemplate: Equatable, Sendable, Codable {
    public var id: String
    public var widthMM: Double
    public var heightMM: Double
    public var depthMM: Double

    public init(id: String, widthMM: Double, heightMM: Double, depthMM: Double) {
        self.id = id
        self.widthMM = widthMM
        self.heightMM = heightMM
        self.depthMM = depthMM
    }

    public static let standard = JewelCaseTemplate(id: "jewel_case", widthMM: 142, heightMM: 125, depthMM: 10)

    public var widthMeters: Double { widthMM / 1000 }
    public var heightMeters: Double { heightMM / 1000 }
    public var depthMeters: Double { depthMM / 1000 }
}

public struct CDFaceMap: Codable, Equatable, Sendable {
    public var front: Bool
    public var back: Bool
    public var spine: Bool
    public var disc: Bool

    public init(front: Bool = false, back: Bool = false, spine: Bool = false, disc: Bool = false) {
        self.front = front
        self.back = back
        self.spine = spine
        self.disc = disc
    }

    public init(present: Set<CDFace>) {
        self.init(
            front: present.contains(.front),
            back: present.contains(.back),
            spine: present.contains(.spine),
            disc: present.contains(.disc)
        )
    }

    public var set: Set<CDFace> {
        var s = Set<CDFace>()
        if front { s.insert(.front) }
        if back { s.insert(.back) }
        if spine { s.insert(.spine) }
        if disc { s.insert(.disc) }
        return s
    }

    /// Front, back, and spine. The disc is not required.
    public var canExport: Bool { front && back && spine }
}

public struct CDFileMap: Codable, Equatable, Sendable {
    public var front: String?
    public var back: String?
    public var spine: String?
    public var disc: String?

    public init(front: String? = nil, back: String? = nil, spine: String? = nil, disc: String? = nil) {
        self.front = front
        self.back = back
        self.spine = spine
        self.disc = disc
    }

    public func path(for face: CDFace) -> String? {
        switch face {
        case .front: front
        case .back: back
        case .spine: spine
        case .disc: disc
        }
    }
}

/// `cd` object inside `meta.json` for `captureMode == cd_faces`.
public struct CDCaptureRecord: Codable, Equatable, Sendable {
    public var template: String
    public var widthMM: Double
    public var heightMM: Double
    public var depthMM: Double
    public var present: CDFaceMap
    public var files: CDFileMap
    /// Mirrors `present.canExport` so a viewer does not re-derive the rule.
    public var canExport: Bool

    public init(template: String, widthMM: Double, heightMM: Double, depthMM: Double,
                present: CDFaceMap, files: CDFileMap, canExport: Bool) {
        self.template = template
        self.widthMM = widthMM
        self.heightMM = heightMM
        self.depthMM = depthMM
        self.present = present
        self.files = files
        self.canExport = canExport
    }
}

public enum CDCapture {
    /// Soft complete: the three case faces are enough. A missing disc must not block export.
    public static func canExport(present: Set<CDFace>) -> Bool {
        CDFace.required.allSatisfy { present.contains($0) }
    }

    public static func record(template: JewelCaseTemplate = .standard, present faces: Set<CDFace>) -> CDCaptureRecord {
        var files = CDFileMap()
        if faces.contains(.front) { files.front = AssetLayout.relativeFacePath(.front) }
        if faces.contains(.back) { files.back = AssetLayout.relativeFacePath(.back) }
        if faces.contains(.spine) { files.spine = AssetLayout.relativeFacePath(.spine) }
        if faces.contains(.disc) { files.disc = AssetLayout.relativeFacePath(.disc) }
        let present = CDFaceMap(present: faces)
        return CDCaptureRecord(
            template: template.id,
            widthMM: template.widthMM,
            heightMM: template.heightMM,
            depthMM: template.depthMM,
            present: present,
            files: files,
            canExport: present.canExport
        )
    }
}

extension AssetMeta {
    /// Schema used by CD face captures. Turntable / orbit captures stay on schema 2.
    public static let cdSchemaVersion = 3

    /// Fill meta for a `cd_faces` export. Category becomes `cd`. Disc presence does not affect `canExport`.
    public mutating func applyCDCapture(
        present: Set<CDFace>,
        template: JewelCaseTemplate = .standard,
        capturedAt: String,
        device: DeviceInfo?,
        appVersion: String?
    ) {
        let record = CDCapture.record(template: template, present: present)
        schemaVersion = Self.cdSchemaVersion
        captureMode = .cdFaces
        category = .cd
        cd = record
        counts = AssetCounts(images: present.count, depth: 0)
        status = present.isEmpty ? .draft : .captured
        self.capturedAt = present.isEmpty ? nil : capturedAt
        posesValid = false
        masks = nil
        if let device { self.device = device }
        if let appVersion { self.appVersion = appVersion }
        var settings = CaptureSettingsRecord(
            targetShots: CDFace.required.count,
            imageFormat: "jpeg",
            highResolutionFrames: true,
            depthEnabled: false,
            videoFormat: nil,
            exposureLocked: false
        )
        settings.captureMode = .cdFaces
        settings.preset = template.id
        settings.focusLocked = true
        capture = settings
    }
}

// MARK: - Guide + perspective

public struct CDPoint: Equatable, Sendable {
    public var x: Double
    public var y: Double
    public init(_ x: Double, _ y: Double) {
        self.x = x
        self.y = y
    }
}

/// Image-space quad, origin top-left, +x right, +y down.
/// Order is topLeft, topRight, bottomRight, bottomLeft.
public struct CDQuad: Equatable, Sendable {
    public var topLeft: CDPoint
    public var topRight: CDPoint
    public var bottomRight: CDPoint
    public var bottomLeft: CDPoint

    public init(topLeft: CDPoint, topRight: CDPoint, bottomRight: CDPoint, bottomLeft: CDPoint) {
        self.topLeft = topLeft
        self.topRight = topRight
        self.bottomRight = bottomRight
        self.bottomLeft = bottomLeft
    }

    public var corners: [CDPoint] { [topLeft, topRight, bottomRight, bottomLeft] }

    public static func rectangle(x: Double, y: Double, width: Double, height: Double) -> CDQuad {
        CDQuad(
            topLeft: CDPoint(x, y),
            topRight: CDPoint(x + width, y),
            bottomRight: CDPoint(x + width, y + height),
            bottomLeft: CDPoint(x, y + height)
        )
    }
}

/// Normalized alignment guide in a view (origin top-left, 0...1).
public struct CDGuideFrame: Equatable, Sendable {
    public var originX: Double
    public var originY: Double
    public var width: Double
    public var height: Double
    /// Disc shots draw a circle inscribed in this square.
    public var isCircle: Bool

    public init(originX: Double, originY: Double, width: Double, height: Double, isCircle: Bool) {
        self.originX = originX
        self.originY = originY
        self.width = width
        self.height = height
        self.isCircle = isCircle
    }
}

public enum CDGuide {
    /// Output textures are about this many pixels per millimetre of the case.
    public static let pixelsPerMM: Double = 8

    /// Width / height of the photographed face.
    public static func faceAspect(_ face: CDFace, template: JewelCaseTemplate = .standard) -> Double {
        switch face {
        case .front, .back: template.widthMM / template.heightMM
        case .spine: template.depthMM / template.heightMM
        case .disc: 1
        }
    }

    public static func outputPixels(face: CDFace, template: JewelCaseTemplate = .standard,
                                    pixelsPerMM: Double = CDGuide.pixelsPerMM) -> (width: Int, height: Int) {
        switch face {
        case .front, .back:
            return (max(1, Int((template.widthMM * pixelsPerMM).rounded())),
                    max(1, Int((template.heightMM * pixelsPerMM).rounded())))
        case .spine:
            return (max(1, Int((template.depthMM * pixelsPerMM).rounded())),
                    max(1, Int((template.heightMM * pixelsPerMM).rounded())))
        case .disc:
            let d = max(1, Int((120.0 * pixelsPerMM).rounded()))
            return (d, d)
        }
    }

    /// `viewAspect` is viewWidth / viewHeight. The frame stays inside `fill` of the view and is centered.
    public static func frame(face: CDFace, template: JewelCaseTemplate = .standard,
                             viewAspect: Double, fill: Double = 0.78) -> CDGuideFrame {
        let aspect = faceAspect(face, template: template)
        let safeAspect = max(aspect, 1e-4)
        let safeView = max(viewAspect, 1e-4)
        var wN = fill
        var hN = wN * safeView / safeAspect
        if hN > fill {
            hN = fill
            wN = hN * safeAspect / safeView
        }
        return CDGuideFrame(
            originX: (1 - wN) / 2,
            originY: (1 - hN) / 2,
            width: wN,
            height: hN,
            isCircle: face == .disc
        )
    }

    /// Guide rectangle in photo pixels (origin top-left), centered the same way as `frame` on an image of this size.
    public static func guideQuad(face: CDFace, template: JewelCaseTemplate = .standard,
                                 imageWidth: Int, imageHeight: Int) -> CDQuad {
        let aspect = Double(imageWidth) / Double(max(imageHeight, 1))
        let frame = frame(face: face, template: template, viewAspect: aspect)
        return CDQuad.rectangle(
            x: frame.originX * Double(imageWidth),
            y: frame.originY * Double(imageHeight),
            width: frame.width * Double(imageWidth),
            height: frame.height * Double(imageHeight)
        )
    }
}

public enum CDRectify {
    /// Average of the two edge pairs. Good enough to accept or reject a detected quad.
    public static func roughAspect(_ quad: CDQuad) -> Double {
        func dist(_ a: CDPoint, _ b: CDPoint) -> Double {
            let dx = a.x - b.x, dy = a.y - b.y
            return (dx * dx + dy * dy).squareRoot()
        }
        let w = (dist(quad.topLeft, quad.topRight) + dist(quad.bottomLeft, quad.bottomRight)) / 2
        let h = (dist(quad.topLeft, quad.bottomLeft) + dist(quad.topRight, quad.bottomRight)) / 2
        guard h > 1e-6 else { return 0 }
        return w / h
    }

    /// Use a detected document quad when its aspect is close to the face; otherwise the on-screen guide.
    public static func chooseQuad(face: CDFace, template: JewelCaseTemplate = .standard,
                                  detected: CDQuad?, guide: CDQuad, tolerance: Double = 0.30) -> CDQuad {
        guard let detected else { return guide }
        let target = CDGuide.faceAspect(face, template: template)
        let got = roughAspect(detected)
        guard target > 1e-6, got > 1e-6 else { return guide }
        let ratio = got / target
        if ratio < (1 - tolerance) || ratio > (1 + tolerance) { return guide }
        return detected
    }
}

/// 3×3 homography mapping source pixels to destination pixels. Row-major, last element is 1.
public struct CDHomography: Equatable, Sendable {
    public var m: [Double]

    public init?(from src: CDQuad, to dst: CDQuad) {
        var a: [[Double]] = []
        var b: [Double] = []
        a.reserveCapacity(8)
        b.reserveCapacity(8)
        for (s, d) in zip(src.corners, dst.corners) {
            a.append([s.x, s.y, 1, 0, 0, 0, -d.x * s.x, -d.x * s.y])
            b.append(d.x)
            a.append([0, 0, 0, s.x, s.y, 1, -d.y * s.x, -d.y * s.y])
            b.append(d.y)
        }
        guard let h = LinearSolve.solve(a, b), h.count == 8 else { return nil }
        m = h + [1]
    }

    public func apply(_ p: CDPoint) -> CDPoint? {
        let x = p.x, y = p.y
        let w = m[6] * x + m[7] * y + m[8]
        guard abs(w) > 1e-12 else { return nil }
        return CDPoint((m[0] * x + m[1] * y + m[2]) / w, (m[3] * x + m[4] * y + m[5]) / w)
    }
}

enum LinearSolve {
    /// Solve a square system. Nil when the matrix is singular.
    static func solve(_ matrix: [[Double]], _ rhs: [Double]) -> [Double]? {
        let n = rhs.count
        guard matrix.count == n, matrix.allSatisfy({ $0.count == n }) else { return nil }
        var a = matrix
        var b = rhs
        for col in 0..<n {
            var pivot = col
            var best = abs(a[col][col])
            if col + 1 < n {
                for row in (col + 1)..<n where abs(a[row][col]) > best {
                    best = abs(a[row][col])
                    pivot = row
                }
            }
            if best < 1e-10 { return nil }
            if pivot != col {
                a.swapAt(col, pivot)
                b.swapAt(col, pivot)
            }
            let div = a[col][col]
            for c in col..<n { a[col][c] /= div }
            b[col] /= div
            for row in 0..<n where row != col {
                let factor = a[row][col]
                if factor == 0 { continue }
                for c in col..<n { a[row][c] -= factor * a[col][c] }
                b[row] -= factor * b[col]
            }
        }
        return b
    }
}
