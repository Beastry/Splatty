import CoreImage
import SplattyCore
import UIKit

/// Straightens a jewel-case photo into the canonical pixel size for that face.
/// A detected rectangle is warped when its aspect matches the face; otherwise the
/// on-screen guide rectangle is resampled. Either way the JPEG is upright.
enum CDImageRectifier {
    struct Result {
        var image: UIImage
        /// `rectangle` when a detected quad was used, `guide` when the overlay crop was used.
        var source: String
    }

    private static let context = CIContext(options: nil)

    static func rectify(_ image: UIImage, face: CDFace, template: JewelCaseTemplate = .standard) -> Result {
        let upright = normalized(image)
        guard let cg = upright.cgImage else {
            return Result(image: upright, source: "guide")
        }
        let width = cg.width
        let height = cg.height
        let ci = CIImage(cgImage: cg)
        let guide = CDGuide.guideQuad(face: face, template: template, imageWidth: width, imageHeight: height)
        let detected = detectQuad(in: ci, height: height)
        let chosen = CDRectify.chooseQuad(face: face, template: template, detected: detected, guide: guide)
        let source = detected.map { chosen == $0 } == true ? "rectangle" : "guide"
        if let warped = warp(ci, quad: chosen, imageHeight: height, face: face, template: template) {
            return Result(image: warped, source: source)
        }
        return Result(image: crop(upright, quad: guide, face: face, template: template), source: "guide")
    }

    /// Draws the camera image so pixels are `.up` (camera JPEGs often arrive rotated).
    static func normalized(_ image: UIImage) -> UIImage {
        let pixelW = max(1, image.size.width * image.scale)
        let pixelH = max(1, image.size.height * image.scale)
        if image.imageOrientation == .up, abs(image.scale - 1) < 0.01 {
            return image
        }
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: pixelW, height: pixelH), format: format)
        return renderer.image { _ in
            image.draw(in: CGRect(x: 0, y: 0, width: pixelW, height: pixelH))
        }
    }

    private static func detectQuad(in image: CIImage, height: Int) -> CDQuad? {
        guard let detector = CIDetector(ofType: CIDetectorTypeRectangle, context: context,
                                        options: [CIDetectorAccuracy: CIDetectorAccuracyHigh]) else { return nil }
        let features = detector.features(in: image) as? [CIRectangleFeature] ?? []
        guard let feature = features.max(by: { area($0) < area($1) }) else { return nil }
        func point(_ p: CGPoint) -> CDPoint {
            CDPoint(Double(p.x), Double(height) - Double(p.y))
        }
        return CDQuad(
            topLeft: point(feature.topLeft),
            topRight: point(feature.topRight),
            bottomRight: point(feature.bottomRight),
            bottomLeft: point(feature.bottomLeft)
        )
    }

    private static func area(_ feature: CIRectangleFeature) -> CGFloat {
        let w = hypot(feature.topRight.x - feature.topLeft.x, feature.topRight.y - feature.topLeft.y)
        let h = hypot(feature.bottomLeft.x - feature.topLeft.x, feature.bottomLeft.y - feature.topLeft.y)
        return w * h
    }

    private static func warp(_ image: CIImage, quad: CDQuad, imageHeight: Int, face: CDFace, template: JewelCaseTemplate) -> UIImage? {
        guard let filter = CIFilter(name: "CIPerspectiveCorrection") else { return nil }
        func vector(_ p: CDPoint) -> CIVector {
            CIVector(x: p.x, y: Double(imageHeight) - p.y)
        }
        filter.setValue(image, forKey: kCIInputImageKey)
        filter.setValue(vector(quad.topLeft), forKey: "inputTopLeft")
        filter.setValue(vector(quad.topRight), forKey: "inputTopRight")
        filter.setValue(vector(quad.bottomLeft), forKey: "inputBottomLeft")
        filter.setValue(vector(quad.bottomRight), forKey: "inputBottomRight")
        guard var output = filter.outputImage else { return nil }
        let extent = output.extent.integral
        guard extent.width > 2, extent.height > 2 else { return nil }
        let target = CDGuide.outputPixels(face: face, template: template)
        let sx = CGFloat(target.width) / extent.width
        let sy = CGFloat(target.height) / extent.height
        output = output
            .transformed(by: CGAffineTransform(translationX: -extent.origin.x, y: -extent.origin.y))
            .transformed(by: CGAffineTransform(scaleX: sx, y: sy))
        let rect = CGRect(x: 0, y: 0, width: target.width, height: target.height)
        guard let cg = context.createCGImage(output, from: rect) else { return nil }
        return UIImage(cgImage: cg, scale: 1, orientation: .up)
    }

    private static func crop(_ image: UIImage, quad: CDQuad, face: CDFace, template: JewelCaseTemplate) -> UIImage {
        let target = CDGuide.outputPixels(face: face, template: template)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let renderer = UIGraphicsImageRenderer(size: CGSize(width: target.width, height: target.height), format: format)
        let src = CGRect(x: quad.topLeft.x, y: quad.topLeft.y, width: quad.topRight.x - quad.topLeft.x, height: quad.bottomLeft.y - quad.topLeft.y)
        return renderer.image { _ in
            let scaleX = CGFloat(target.width) / max(src.width, 1)
            let scaleY = CGFloat(target.height) / max(src.height, 1)
            image.draw(in: CGRect(
                x: -src.minX * scaleX,
                y: -src.minY * scaleY,
                width: image.size.width * scaleX,
                height: image.size.height * scaleY
            ))
        }
    }
}

enum CDStrings {
    static func short(_ face: CDFace) -> String {
        switch face {
        case .front: "正面"
        case .back: "背面"
        case .spine: "书脊"
        case .disc: "碟面"
        }
    }

    static func instruction(_ face: CDFace) -> String {
        switch face {
        case .front: "把光盘盒正面放进方框，书脊在左侧"
        case .back: "翻到背面。绕竖直方向翻过来后，书脊在右侧"
        case .spine: "把盒子立起来，书脊对准细框。盒盖正面在画面右侧"
        case .disc: "取出光盘，标签对准圆圈。这一张可以不拍"
        }
    }

    static let glareTip = "避开塑料反光。拍书脊时靠近一点，让细边对上焦。"
}
