import SplattyCore
import SwiftUI

/// CD face capture. The soft 「可以导出了」 banner appears after front, back, and spine.
/// The disc shot is optional and never the thing that blocks export.
struct CDCaptureView: View {
    @State var controller: CDCaptureController
    @Environment(\.dismiss) private var dismiss
    @State private var flash = false

    var body: some View {
        ZStack {
            CDCameraPreview(session: controller.session)
                .ignoresSafeArea()
            guide
                .ignoresSafeArea()
                .allowsHitTesting(false)
            if flash {
                Color.white.opacity(0.45).ignoresSafeArea().allowsHitTesting(false)
            }
            VStack(spacing: 12) {
                topBar
                instruction
                tip
                if controller.canExport {
                    exportBanner
                        .transition(.move(edge: .top).combined(with: .opacity))
                }
                Spacer()
                if let error = controller.lastError {
                    Text(error)
                        .font(.subheadline.bold())
                        .foregroundStyle(.white)
                        .padding(10)
                        .background(.red.opacity(0.85), in: RoundedRectangle(cornerRadius: 12))
                }
                thumbnails
                shutterRow
            }
            .padding()
        }
        .animation(.easeInOut(duration: 0.25), value: controller.canExport)
        .animation(.easeInOut(duration: 0.2), value: controller.step)
        .statusBarHidden()
        .persistentSystemOverlays(.hidden)
        .onAppear { controller.start() }
        .onChange(of: controller.shutterFlash) {
            flash = true
            Task { @MainActor in
                try? await Task.sleep(for: .milliseconds(90))
                flash = false
            }
        }
    }

    private var topBar: some View {
        HStack(alignment: .center) {
            Button(action: { close(share: false) }) {
                Image(systemName: "xmark.circle.fill")
                    .font(.system(size: 32))
                    .foregroundStyle(.white, .black.opacity(0.45))
            }
            .accessibilityLabel("关闭")
            Spacer()
            HStack(spacing: 8) {
                ForEach(CDFace.allCases) { face in
                    Button { controller.select(face) } label: {
                        VStack(spacing: 2) {
                            Image(systemName: controller.present.contains(face) ? "checkmark.circle.fill" : "circle")
                                .font(.caption)
                            Text(CDStrings.short(face))
                                .font(.caption.bold())
                        }
                        .foregroundStyle(controller.step == face ? .black : .white)
                        .padding(.horizontal, 8)
                        .padding(.vertical, 6)
                        .background(controller.step == face ? Color.yellow : Color.black.opacity(0.45), in: RoundedRectangle(cornerRadius: 10))
                    }
                    .accessibilityLabel("\(CDStrings.short(face))\(controller.present.contains(face) ? "，已拍" : "，未拍")")
                }
            }
        }
    }

    private var instruction: some View {
        VStack(spacing: 4) {
            Text(CDStrings.short(controller.step))
                .font(.title2.bold())
            Text(CDStrings.instruction(controller.step))
                .font(.headline)
                .multilineTextAlignment(.center)
        }
        .foregroundStyle(.white)
        .padding(.horizontal, 16)
        .padding(.vertical, 12)
        .frame(maxWidth: .infinity)
        .background(.black.opacity(0.62), in: RoundedRectangle(cornerRadius: 16))
    }

    private var tip: some View {
        Text(CDStrings.glareTip)
            .font(.subheadline)
            .foregroundStyle(.white)
            .multilineTextAlignment(.center)
            .padding(.horizontal, 14)
            .padding(.vertical, 8)
            .background(.black.opacity(0.5), in: Capsule())
    }

    private var exportBanner: some View {
        HStack(spacing: 12) {
            Image(systemName: "checkmark.seal.fill")
                .font(.title2)
                .foregroundStyle(.green)
            VStack(alignment: .leading, spacing: 2) {
                Text("可以导出了").font(.title3.bold())
                Text(controller.present.contains(.disc)
                     ? "四面都齐了。也可以再重拍某一面。"
                     : "正面、背面、书脊已齐。碟面可选，不拍也能导出。")
                    .font(.subheadline)
                    .foregroundStyle(.white.opacity(0.9))
            }
            Spacer(minLength: 8)
            Button { close(share: true) } label: {
                Text("导出").font(.headline.bold())
                    .padding(.horizontal, 14)
                    .padding(.vertical, 8)
            }
            .buttonStyle(.borderedProminent)
            .tint(.green)
        }
        .foregroundStyle(.white)
        .padding(14)
        .background(.black.opacity(0.78), in: RoundedRectangle(cornerRadius: 16))
        .accessibilityLabel("可以导出了")
    }

    private var guide: some View {
        GeometryReader { geo in
            let aspect = geo.size.width / max(geo.size.height, 1)
            let frame = CDGuide.frame(face: controller.step, viewAspect: aspect)
            let rect = CGRect(
                x: frame.originX * geo.size.width,
                y: frame.originY * geo.size.height,
                width: frame.width * geo.size.width,
                height: frame.height * geo.size.height
            )
            Group {
                if frame.isCircle {
                    Circle()
                        .stroke(style: StrokeStyle(lineWidth: 3, dash: [7, 5]))
                        .foregroundStyle(.yellow)
                        .frame(width: rect.width, height: rect.height)
                        .position(x: rect.midX, y: rect.midY)
                } else {
                    RoundedRectangle(cornerRadius: controller.step == .spine ? 2 : 8)
                        .stroke(.yellow, lineWidth: controller.step == .spine ? 3 : 3)
                        .frame(width: rect.width, height: rect.height)
                        .position(x: rect.midX, y: rect.midY)
                }
            }
        }
    }

    private var thumbnails: some View {
        HStack(spacing: 8) {
            ForEach(CDFace.allCases) { face in
                ZStack {
                    if let image = controller.thumbnails[face] {
                        Image(uiImage: image).resizable().scaledToFill()
                    } else {
                        Color.black.opacity(0.35)
                        Image(systemName: face == .disc ? "circle" : "rectangle")
                            .foregroundStyle(.white.opacity(0.7))
                    }
                }
                .frame(width: face == .spine ? 28 : 52, height: 52)
                .clipShape(RoundedRectangle(cornerRadius: 6))
                .overlay(
                    RoundedRectangle(cornerRadius: 6)
                        .stroke(controller.step == face ? Color.yellow : Color.white.opacity(0.4), lineWidth: 2)
                )
                .onTapGesture { controller.select(face) }
                .accessibilityLabel("\(CDStrings.short(face))缩略图")
            }
        }
    }

    private var shutterRow: some View {
        HStack {
            Text(rectifyCaption)
                .font(.caption.bold())
                .foregroundStyle(.white)
                .padding(.horizontal, 10)
                .padding(.vertical, 8)
                .background(.black.opacity(0.45), in: Capsule())
            Spacer()
            Button { controller.shutter() } label: {
                ZStack {
                    Circle().stroke(.white, lineWidth: 4).frame(width: 74, height: 74)
                    Circle().fill(.white).frame(width: 60, height: 60)
                    if controller.isSaving { ProgressView() }
                }
            }
            .disabled(controller.isSaving || !controller.cameraReady)
            .accessibilityLabel("拍摄\(CDStrings.short(controller.step))")
            Spacer()
            if controller.step == .disc {
                Button { close(share: controller.canExport) } label: {
                    Text("跳过碟面")
                        .font(.headline)
                        .foregroundStyle(.white)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(.black.opacity(0.45), in: Capsule())
                }
            } else {
                Color.clear.frame(width: 88, height: 36)
            }
        }
    }

    private func close(share: Bool) {
        if controller.finish(share: share) { dismiss() }
    }

    private var rectifyCaption: String {
        switch controller.lastRectifySource {
        case "rectangle": "上一张：按边框拉正"
        case "guide": "上一张：按引导框裁切"
        default: "对准后拍摄"
        }
    }
}

struct CDCameraPreview: UIViewRepresentable {
    let session: AVCaptureSession

    func makeUIView(context: Context) -> CDPreviewUIView {
        let view = CDPreviewUIView()
        view.previewLayer.session = session
        view.previewLayer.videoGravity = .resizeAspectFill
        return view
    }

    func updateUIView(_ uiView: CDPreviewUIView, context: Context) {
        if uiView.previewLayer.session !== session {
            uiView.previewLayer.session = session
        }
        uiView.updateRotation()
    }
}

final class CDPreviewUIView: UIView {
    override class var layerClass: AnyClass { AVCaptureVideoPreviewLayer.self }
    var previewLayer: AVCaptureVideoPreviewLayer { layer as! AVCaptureVideoPreviewLayer }

    override func layoutSubviews() {
        super.layoutSubviews()
        updateRotation()
    }

    func updateRotation() {
        guard let connection = previewLayer.connection else { return }
        let angle: CGFloat = 90
        if connection.isVideoRotationAngleSupported(angle), connection.videoRotationAngle != angle {
            connection.videoRotationAngle = angle
        }
    }
}
