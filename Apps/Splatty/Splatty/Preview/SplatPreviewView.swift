import Metal
@preconcurrency import MetalKit
import MetalSplatter
import os
import SplatIO
import SplattyCore
import SwiftUI
import simd

private let previewLog = Logger(subsystem: "com.neardws.splatty", category: "SplatPreview")

/// Full-screen MetalSplatter view for one `splat/<version>/splat.ply`.
/// Reads that file and nothing else: no training, no COLMAP, no upload.
struct SplatPreviewView: View {
    let url: URL
    let relativePath: String

    @Environment(\.dismiss) private var dismiss
    @State private var orbit = SplatOrbit()
    @State private var loading: Bool
    @State private var failure: String?
    private let inspection: SplatPreviewDecision

    init(url: URL, relativePath: String) {
        self.url = url
        self.relativePath = relativePath
        let inspection = SplatPreviewGate.inspectFile(at: url, relativePath: relativePath)
        self.inspection = inspection
        switch inspection {
        case .unavailable:
            _loading = State(initialValue: false)
        case .open:
            _loading = State(initialValue: true)
        }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                Color.black.ignoresSafeArea()
                switch inspection {
                case .unavailable(let block):
                    failureView(block.message)
                case .open:
                    SplatMetalView(url: url, relativePath: relativePath, orbit: orbit, onFailure: { message in
                        failure = message
                        loading = false
                    }, onLoaded: {
                        loading = false
                    })
                    .ignoresSafeArea()
                    .gesture(drag)
                    .simultaneousGesture(pinch)
                    .onTapGesture(count: 2) { orbit.reset() }
                    if let failure {
                        failureView(failure).padding()
                    } else if loading {
                        ProgressView("正在读取 splat.ply…")
                            .padding(20)
                            .background(.ultraThinMaterial, in: RoundedRectangle(cornerRadius: 12))
                    } else {
                        VStack {
                            Spacer()
                            Text("单指旋转 · 双指缩放 · 双击复位")
                                .font(.caption)
                                .padding(.horizontal, 12)
                                .padding(.vertical, 6)
                                .background(.black.opacity(0.45), in: Capsule())
                                .padding(.bottom, 8)
                        }
                    }
                }
            }
            .navigationTitle("预览")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
                ToolbarItem(placement: .primaryAction) {
                    Button("复位") { orbit.reset() }
                        .disabled(failure != nil || loading)
                }
            }
            .toolbarBackground(.visible, for: .navigationBar)
        }
        .preferredColorScheme(.dark)
    }

    private var drag: some Gesture {
        DragGesture(minimumDistance: 4)
            .onChanged { value in orbit.drag(translation: value.translation) }
            .onEnded { _ in orbit.dragEnded() }
    }

    private var pinch: some Gesture {
        MagnifyGesture()
            .onChanged { value in orbit.pinchChanged(value.magnification) }
            .onEnded { _ in orbit.pinchEnded() }
    }

    private func failureView(_ message: String) -> some View {
        ContentUnavailableView {
            Label("无法预览", systemImage: "exclamationmark.triangle")
        } description: {
            Text(message)
        }
    }
}

@MainActor
private final class SplatOrbit {
    var yaw: Float = 0
    var pitch: Float = 0
    var zoom: Float = 1
    private var lastDrag: CGSize = .zero
    private var pinching = false
    private var zoomAtPinchStart: Float = 1

    func reset() {
        yaw = 0
        pitch = 0
        zoom = 1
        lastDrag = .zero
        pinching = false
        zoomAtPinchStart = 1
    }

    func drag(translation: CGSize) {
        let delta = CGSize(width: translation.width - lastDrag.width, height: translation.height - lastDrag.height)
        lastDrag = translation
        yaw += Float(delta.width) * 0.01
        pitch = min(max(pitch + Float(delta.height) * 0.01, -1.2), 1.2)
    }

    func dragEnded() { lastDrag = .zero }

    func pinchChanged(_ magnification: CGFloat) {
        if !pinching {
            pinching = true
            zoomAtPinchStart = zoom
        }
        zoom = min(max(zoomAtPinchStart * Float(magnification), 0.4), 4)
    }

    func pinchEnded() { pinching = false }
}

private struct SplatMetalView: UIViewRepresentable {
    var url: URL
    var relativePath: String
    var orbit: SplatOrbit
    var onFailure: (String) -> Void
    var onLoaded: () -> Void

    func makeCoordinator() -> Coordinator { Coordinator(orbit: orbit) }

    func makeUIView(context: Context) -> MTKView {
        let view = MTKView(frame: .zero)
        view.backgroundColor = .black
        view.isOpaque = true
        view.colorPixelFormat = .bgra8Unorm_srgb
        view.depthStencilPixelFormat = .depth32Float
        view.sampleCount = 1
        view.clearColor = MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
        view.isMultipleTouchEnabled = true
        view.preferredFramesPerSecond = SplatPreviewLimits.phone.targetFramesPerSecond
        view.isPaused = true
        view.enableSetNeedsDisplay = false
        applyScale(view)
        context.coordinator.bind(onFailure: onFailure, onLoaded: onLoaded)
        context.coordinator.attach(to: view, url: url, relativePath: relativePath)
        return view
    }

    func updateUIView(_ view: MTKView, context: Context) {
        applyScale(view)
        context.coordinator.bind(onFailure: onFailure, onLoaded: onLoaded)
        context.coordinator.controller.orbit = orbit
    }

    static func dismantleUIView(_ uiView: MTKView, coordinator: Coordinator) {
        coordinator.cancel()
        uiView.isPaused = true
        uiView.delegate = nil
    }

    private func applyScale(_ view: MTKView) {
        let native = Double(view.traitCollection.displayScale)
        let cap = SplatPreviewLimits.phone.maxContentScale
        let resolved = native > 0 ? native : cap
        view.contentScaleFactor = CGFloat(min(resolved, cap))
    }
}

@MainActor
private final class Coordinator {
    let controller: SplatMetalController

    init(orbit: SplatOrbit) {
        controller = SplatMetalController(orbit: orbit)
    }

    func bind(onFailure: @escaping (String) -> Void, onLoaded: @escaping () -> Void) {
        controller.onFailure = onFailure
        controller.onLoaded = onLoaded
    }

    func attach(to view: MTKView, url: URL, relativePath: String) {
        controller.attach(to: view, url: url, relativePath: relativePath)
    }

    func cancel() { controller.cancel() }
}

/// MetalKit delegate. Draw stays on the main actor with the rest of the UI.
/// `FrameGate` is the only object the GPU completion handler touches.
@MainActor
private final class SplatMetalController: NSObject, MTKViewDelegate {
    var orbit: SplatOrbit
    var onFailure: (String) -> Void = { _ in }
    var onLoaded: () -> Void = {}

    private var renderer: SplatRenderer?
    private var commandQueue: MTLCommandQueue?
    private var framing: SplatFraming?
    private var loadTask: Task<Void, Never>?
    private var started = false
    private var reportedFailure = false
    private var announcedFrame = false
    private let frameGate = FrameGate()
    private weak var view: MTKView?

    init(orbit: SplatOrbit) {
        self.orbit = orbit
    }

    func attach(to view: MTKView, url: URL, relativePath: String) {
        guard !started else { return }
        started = true
        self.view = view
        guard let device = view.device ?? MTLCreateSystemDefaultDevice() else {
            fail("这台设备不支持 Metal，无法预览高斯点。")
            return
        }
        view.device = device
        view.delegate = self
        guard let queue = device.makeCommandQueue() else {
            fail("Metal 命令队列创建失败，无法预览。")
            return
        }
        commandQueue = queue
        do {
            renderer = try SplatRenderer(
                device: device,
                colorFormat: view.colorPixelFormat,
                depthFormat: view.depthStencilPixelFormat,
                sampleCount: view.sampleCount,
                maxViewCount: 1,
                maxSimultaneousRenders: 3,
                clearColor: MTLClearColor(red: 0, green: 0, blue: 0, alpha: 1)
            )
        } catch {
            fail("无法创建高斯渲染器：\(previewDetail(error))")
            return
        }
        loadTask = Task { @MainActor [weak self] in
            await self?.load(url: url, relativePath: relativePath)
        }
    }

    func cancel() {
        loadTask?.cancel()
        view?.isPaused = true
    }

    func mtkView(_ view: MTKView, drawableSizeWillChange size: CGSize) {}

    func draw(in view: MTKView) {
        guard !reportedFailure, let renderer, let framing, let commandQueue else { return }
        guard renderer.isReadyToRender else { return }
        let size = view.drawableSize
        guard size.width > 1, size.height > 1 else { return }
        guard frameGate.semaphore.wait(timeout: .now() + .milliseconds(80)) == .success else { return }
        guard let drawable = view.currentDrawable, let commandBuffer = commandQueue.makeCommandBuffer() else {
            frameGate.semaphore.signal()
            return
        }
        let gate = frameGate
        commandBuffer.addCompletedHandler { _ in
            gate.semaphore.signal()
        }

        let aspect = Float(size.width / size.height)
        let fovy = Float(65 * Double.pi / 180)
        let distance = framing.distance(zoom: orbit.zoom, aspect: aspect, fovy: fovy)
        let near = max(0.01, distance * 0.02)
        let far = max(50, distance + framing.radius * 8)
        let viewport = MTLViewport(originX: 0, originY: 0, width: size.width, height: size.height, znear: 0, zfar: 1)
        let descriptor = SplatRenderer.ViewportDescriptor(
            viewport: viewport,
            projectionMatrix: perspective(fovyRadians: fovy, aspect: aspect, nearZ: near, farZ: far),
            viewMatrix: viewMatrix(framing: framing, distance: distance),
            screenSize: SIMD2<Int>(x: Int(size.width), y: Int(size.height))
        )
        let didRender: Bool
        do {
            didRender = try renderer.render(
                viewports: [descriptor],
                colorTexture: drawable.texture,
                colorStoreAction: .store,
                depthTexture: view.depthStencilTexture,
                rasterizationRateMap: nil,
                renderTargetArrayLength: 0,
                to: commandBuffer
            )
        } catch {
            didRender = false
            fail("渲染中断：\(previewDetail(error))")
            view.isPaused = true
        }
        if didRender {
            commandBuffer.present(drawable)
            if !announcedFrame {
                announcedFrame = true
                Task { @MainActor in self.onLoaded() }
            }
        }
        commandBuffer.commit()
    }

    private func load(url: URL, relativePath: String) async {
        let inspection = SplatPreviewGate.inspectFile(at: url, relativePath: relativePath)
        guard case .open(_, let vertexCount, let fileBytes) = inspection else {
            if case .unavailable(let block) = inspection { fail(block.message) }
            return
        }
        guard let device = view?.device, let renderer else {
            fail("无法创建高斯渲染器。")
            return
        }
        previewLog.info("loading \(relativePath, privacy: .public) vertices=\(vertexCount) bytes=\(fileBytes)")
        do {
            let reader = try AutodetectSceneReader(url)
            let points = try await reader.readAll()
            try Task.checkCancellation()
            guard !points.isEmpty else {
                fail("\(relativePath) 里没有高斯点。")
                return
            }
            let chunk = try SplatChunk(device: device, from: points)
            try Task.checkCancellation()
            await renderer.addChunk(chunk)
            try Task.checkCancellation()
            framing = SplatFraming(points: points)
            view?.isPaused = false
            previewLog.info("loaded \(points.count) splats from \(relativePath, privacy: .public)")
        } catch is CancellationError {
            return
        } catch let error as AutodetectSceneReader.Error {
            switch error {
            case .cannotDetermineFormat:
                fail("无法判断 \(relativePath) 的格式。预览需要高斯 .ply。")
            }
        } catch {
            fail("无法读取 \(relativePath)：\(previewDetail(error))")
        }
    }

    /// MetalSplatter's sample turns common gaussian PLYs upright with a half-turn about Z.
    /// The user's yaw/pitch orbit is applied after that, around the ply's bounding centre.
    private func viewMatrix(framing: SplatFraming, distance: Float) -> simd_float4x4 {
        let upright = rotation(radians: .pi, axis: SIMD3(0, 0, 1))
        let pitch = rotation(radians: orbit.pitch, axis: SIMD3(1, 0, 0))
        let yaw = rotation(radians: orbit.yaw, axis: SIMD3(0, 1, 0))
        let center = framing.center
        return translation(0, 0, -distance)
            * yaw * pitch * upright
            * translation(-center.x, -center.y, -center.z)
    }

    private func fail(_ message: String) {
        guard !reportedFailure else { return }
        reportedFailure = true
        previewLog.error("\(message, privacy: .public)")
        Task { @MainActor in self.onFailure(message) }
    }
}

private struct SplatFraming {
    var center: SIMD3<Float>
    var radius: Float

    init(points: [SplatPoint]) {
        var minP = SIMD3<Float>(repeating: .greatestFiniteMagnitude)
        var maxP = SIMD3<Float>(repeating: -.greatestFiniteMagnitude)
        var any = false
        for point in points {
            let p = point.position
            guard p.x.isFinite, p.y.isFinite, p.z.isFinite else { continue }
            minP = SIMD3(min(minP.x, p.x), min(minP.y, p.y), min(minP.z, p.z))
            maxP = SIMD3(max(maxP.x, p.x), max(maxP.y, p.y), max(maxP.z, p.z))
            any = true
        }
        if any {
            center = (minP + maxP) * 0.5
            radius = max(simd_length(maxP - minP) * 0.5, 0.02)
        } else {
            center = .zero
            radius = 0.2
        }
    }

    func distance(zoom: Float, aspect: Float, fovy: Float) -> Float {
        let safeAspect = max(aspect, 0.05)
        let factor = max(radius, radius / safeAspect)
        let fit = factor / tan(fovy * 0.5) * 1.35
        return fit / min(max(zoom, 0.4), 4)
    }
}

/// Thread-safe in-flight cap. The command-buffer completion runs off the main actor.
private final class FrameGate: @unchecked Sendable {
    let semaphore = DispatchSemaphore(value: 3)
}

private func previewDetail(_ error: Error) -> String {
    if let localized = error as? LocalizedError, let description = localized.errorDescription, !description.isEmpty {
        return description
    }
    return String(describing: error)
}

private func rotation(radians: Float, axis: SIMD3<Float>) -> simd_float4x4 {
    let unit = simd_normalize(axis)
    let c = cosf(radians)
    let s = sinf(radians)
    let ci = 1 - c
    let x = unit.x, y = unit.y, z = unit.z
    return simd_float4x4(columns: (
        SIMD4(c + x * x * ci, y * x * ci + z * s, z * x * ci - y * s, 0),
        SIMD4(x * y * ci - z * s, c + y * y * ci, z * y * ci + x * s, 0),
        SIMD4(x * z * ci + y * s, y * z * ci - x * s, c + z * z * ci, 0),
        SIMD4(0, 0, 0, 1)
    ))
}

private func translation(_ x: Float, _ y: Float, _ z: Float) -> simd_float4x4 {
    simd_float4x4(columns: (
        SIMD4(1, 0, 0, 0),
        SIMD4(0, 1, 0, 0),
        SIMD4(0, 0, 1, 0),
        SIMD4(x, y, z, 1)
    ))
}

private func perspective(fovyRadians: Float, aspect: Float, nearZ: Float, farZ: Float) -> simd_float4x4 {
    let ys = 1 / tanf(fovyRadians * 0.5)
    let xs = ys / aspect
    let zs = farZ / (nearZ - farZ)
    return simd_float4x4(columns: (
        SIMD4(xs, 0, 0, 0),
        SIMD4(0, ys, 0, 0),
        SIMD4(0, 0, zs, -1),
        SIMD4(0, 0, zs * nearZ, 0)
    ))
}
