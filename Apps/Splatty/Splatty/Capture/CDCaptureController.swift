@preconcurrency import AVFoundation
import Observation
import SplattyCore
import UIKit

/// Face photos of a jewel case. Three case faces unlock export; the disc never blocks it.
/// Nothing here runs COLMAP or trains a splat.
@MainActor
@Observable
final class CDCaptureController: NSObject {
    private(set) var step: CDFace = .front
    private(set) var present: Set<CDFace> = []
    private(set) var thumbnails: [CDFace: UIImage] = [:]
    private(set) var isSaving = false
    private(set) var lastError: String?
    private(set) var shutterFlash = 0
    private(set) var cameraReady = false
    private(set) var lastRectifySource = ""
    /// Set by 导出. The library reads this after the cover dismisses and opens the share sheet.
    private(set) var wantsShare = false
    private(set) var meta: AssetMeta

    var canExport: Bool { CDCapture.canExport(present: present) }
    var onMetaChanged: (@MainActor (AssetMeta) -> Void)?

    @ObservationIgnored let session = AVCaptureSession()
    @ObservationIgnored private let photoOutput = AVCapturePhotoOutput()
    @ObservationIgnored private let layout: AssetLayout
    @ObservationIgnored private let device: DeviceInfo
    @ObservationIgnored private let haptics = Haptics()
    @ObservationIgnored private var log: CaptureLog
    @ObservationIgnored private var configured = false
    @ObservationIgnored private let template = JewelCaseTemplate.standard

    init(meta: AssetMeta, layout: AssetLayout) {
        self.layout = layout
        self.device = DeviceInfo.current()
        var found = Set<CDFace>()
        var thumbs: [CDFace: UIImage] = [:]
        for face in CDFace.allCases {
            let url = layout.faceImageURL(face)
            if FileManager.default.fileExists(atPath: url.path),
               let image = UIImage(contentsOfFile: url.path) {
                found.insert(face)
                thumbs[face] = image
            }
        }
        self.present = found
        self.thumbnails = thumbs
        self.step = CDFace.required.first { !found.contains($0) } ?? .disc
        self.meta = meta
        self.log = CaptureLog(
            captureMode: CaptureMode.cdFaces.rawValue,
            startedAt: AssetNaming.iso8601(Date(), timeZone: .current)
        )
        super.init()
    }

    func start() {
        guard !configured else { return }
        configured = true
        haptics.prepare()
        session.beginConfiguration()
        session.sessionPreset = .photo
        do {
            guard let camera = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .back) else {
                session.commitConfiguration()
                lastError = "这台设备没有后置相机"
                return
            }
            let input = try AVCaptureDeviceInput(device: camera)
            guard session.canAddInput(input), session.canAddOutput(photoOutput) else {
                session.commitConfiguration()
                lastError = "相机打不开"
                return
            }
            session.addInput(input)
            session.addOutput(photoOutput)
            if let connection = photoOutput.connection(with: .video), connection.isVideoRotationAngleSupported(90) {
                connection.videoRotationAngle = 90
            }
            session.commitConfiguration()
            session.startRunning()
            cameraReady = session.isRunning
            if cameraReady {
                lastError = nil
                prepareForCurrentStep()
                log.add("info", "camera ready, step \(step.rawValue)", t: 0)
            } else {
                lastError = "相机没有启动。模拟器没有相机，请用真机拍摄。"
            }
        } catch {
            session.commitConfiguration()
            lastError = "打不开相机：\(error.localizedDescription)"
            log.add("error", lastError ?? "camera", t: 0)
        }
    }

    func select(_ face: CDFace) {
        step = face
        prepareForCurrentStep()
    }

    func shutter() {
        guard cameraReady, !isSaving else {
            if !cameraReady { lastError = lastError ?? "相机还没准备好" }
            return
        }
        isSaving = true
        lastError = nil
        let settings: AVCapturePhotoSettings
        if photoOutput.availablePhotoCodecTypes.contains(.jpeg) {
            settings = AVCapturePhotoSettings(format: [AVVideoCodecKey: AVVideoCodecType.jpeg])
        } else {
            settings = AVCapturePhotoSettings()
        }
        settings.flashMode = .off
        photoOutput.capturePhoto(with: settings, delegate: self)
    }

    /// Writes `meta.json`, and `model.glb` once the three case faces exist.
    /// Returns false when the save failed and the screen should stay up.
    @discardableResult
    func finish(share: Bool) -> Bool {
        if !present.isEmpty {
            do {
                try persist(writeModel: canExport)
            } catch {
                lastError = "保存失败：\(error.localizedDescription)"
                log.add("error", lastError ?? "save", t: 0)
                writeLog()
                return false
            }
        }
        if session.isRunning { session.stopRunning() }
        wantsShare = share && canExport
        return true
    }

    private func prepareForCurrentStep() {
        guard let device = (session.inputs.first as? AVCaptureDeviceInput)?.device else { return }
        do {
            try device.lockForConfiguration()
            defer { device.unlockForConfiguration() }
            if device.isFocusPointOfInterestSupported {
                device.focusPointOfInterest = CGPoint(x: 0.5, y: 0.5)
            }
            if step == .spine, device.isFocusModeSupported(.autoFocus) {
                device.focusMode = .autoFocus
            } else if device.isFocusModeSupported(.continuousAutoFocus) {
                device.focusMode = .continuousAutoFocus
            }
        } catch {
            log.add("info", "focus lock skipped: \(error.localizedDescription)", t: 0)
        }
    }

    private func handle(data: Data?, message: String?) {
        isSaving = false
        if let message {
            lastError = "没拍下来：\(message)"
            log.add("error", lastError ?? message, t: 0)
            writeLog()
            return
        }
        guard let data, let image = UIImage(data: data) else {
            lastError = "照片是空的"
            return
        }
        let face = step
        let rectified = CDImageRectifier.rectify(image, face: face, template: template)
        lastRectifySource = rectified.source
        do {
            guard let jpeg = rectified.image.jpegData(compressionQuality: 0.92) else {
                throw CDSaveError("JPEG 编码失败")
            }
            try FileManager.default.createDirectory(at: layout.faces, withIntermediateDirectories: true)
            try jpeg.write(to: layout.faceImageURL(face), options: .atomic)
            if face == .front { writeCover(rectified.image) }
            let wasReady = canExport
            present.insert(face)
            thumbnails[face] = rectified.image
            shutterFlash += 1
            if canExport && !wasReady { haptics.success() } else { haptics.shot() }
            try persist(writeModel: canExport)
            log.add("shot", "\(face.rawValue) via \(rectified.source) \(jpeg.count) bytes", t: 0)
            if let next = CDFace.required.first(where: { !present.contains($0) }) {
                step = next
            } else {
                step = .disc
            }
            prepareForCurrentStep()
        } catch {
            lastError = "保存失败：\(error.localizedDescription)"
            log.add("error", lastError ?? "save", t: 0)
            writeLog()
        }
    }

    private func writeCover(_ image: UIImage) {
        let maxWidth: CGFloat = 480
        let scale = min(1, maxWidth / max(image.size.width, 1))
        let size = CGSize(width: image.size.width * scale, height: image.size.height * scale)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        format.opaque = true
        let small = UIGraphicsImageRenderer(size: size, format: format).image { _ in
            image.draw(in: CGRect(origin: .zero, size: size))
        }
        if let data = small.jpegData(compressionQuality: 0.82) {
            try? data.write(to: layout.cover, options: .atomic)
        }
    }

    private func persist(writeModel: Bool) throws {
        meta.applyCDCapture(
            present: present,
            template: template,
            capturedAt: AssetNaming.iso8601(Date(), timeZone: .current),
            device: device,
            appVersion: DeviceInfo.appVersion
        )
        if writeModel {
            var textures: [CDFace: Data] = [:]
            for face in CDFace.allCases {
                let url = layout.faceImageURL(face)
                if let data = try? Data(contentsOf: url), !data.isEmpty {
                    textures[face] = data
                }
            }
            let glb = JewelCaseModel.glb(template: template, jpegTextures: textures)
            try glb.write(to: layout.model, options: .atomic)
            log.add("info", "model.glb \(glb.count) bytes", t: 0)
        }
        try meta.jsonData().write(to: layout.meta, options: .atomic)
        writeLog()
        onMetaChanged?(meta)
    }

    private func writeLog() {
        if let data = try? log.jsonData() {
            try? data.write(to: layout.log, options: .atomic)
        }
    }
}

private struct CDSaveError: LocalizedError {
    var message: String
    init(_ message: String) { self.message = message }
    var errorDescription: String? { message }
}

extension CDCaptureController: AVCapturePhotoCaptureDelegate {
    nonisolated func photoOutput(_ output: AVCapturePhotoOutput, didFinishProcessingPhoto photo: AVCapturePhoto, error: Error?) {
        let data = photo.fileDataRepresentation()
        let message = error?.localizedDescription
        Task { @MainActor in
            self.handle(data: data, message: message)
        }
    }
}

extension CDCaptureController: Identifiable {
    nonisolated var id: ObjectIdentifier { ObjectIdentifier(self) }
}
