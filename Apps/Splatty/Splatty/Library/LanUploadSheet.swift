import SplattyCore
import SwiftUI

/// Object-page sheet: type `http://host:port` and upload this capture's Share zip.
///
/// There is no Bonjour lookup. The zip is the same archive as Share
/// (`NSFileCoordinator` `.forUploading`). A failed upload does not change the
/// library. The Mac is what refuses a bad zip and deletes its temp files.
struct LanUploadSheet: View {
    let folder: URL

    @Environment(\.dismiss) private var dismiss
    @State private var address = UserDefaults.standard.string(forKey: Self.addressKey) ?? ""
    @State private var busy = false
    @State private var statusLine = ""
    @State private var errorText: String?
    @State private var successText: String?
    @State private var task: Task<Void, Never>?

    static let addressKey = "splatty.lanBaseURL"

    var body: some View {
        NavigationStack {
            List {
                Section {
                    TextField("http://192.168.1.10:8787", text: $address)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .keyboardType(.URL)
                        .textContentType(.URL)
                        .submitLabel(.go)
                        .disabled(busy)
                        .onSubmit { startUpload() }
                    Button(busy ? "正在上传…" : "上传当前拍摄") { startUpload() }
                        .disabled(busy || address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                } footer: {
                    Text("只在受信的家庭局域网上使用。传输没有加密，也没有登录。手机不会自动搜索 Mac，需要你自己填写地址。上传的是当前物体的 Share .zip。")
                }
            }
            .navigationTitle("上传到局域网 Mac")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                        .disabled(busy)
                }
            }
            .overlay {
                if busy {
                    ProgressView(statusLine.isEmpty ? "请稍候…" : statusLine)
                        .padding()
                        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
                }
            }
            .alert(errorText == nil ? "已上传" : "上传失败", isPresented: Binding(
                get: { errorText != nil || successText != nil },
                set: { if !$0 { errorText = nil; successText = nil } }
            )) {
                Button("好") {
                    let uploaded = successText != nil && errorText == nil
                    errorText = nil
                    successText = nil
                    if uploaded { dismiss() }
                }
            } message: {
                Text(errorText ?? successText ?? "")
            }
            .interactiveDismissDisabled(busy)
        }
        .onDisappear { task?.cancel() }
    }

    private func startUpload() {
        task?.cancel()
        task = Task { await upload() }
    }

    private func upload() async {
        busy = true
        statusLine = "正在打包…"
        defer {
            busy = false
            statusLine = ""
        }
        let zip: URL
        do {
            zip = try await Exporter.zip(folder: folder)
        } catch is CancellationError {
            return
        } catch {
            if Task.isCancelled { return }
            errorText = "打包失败：\(error.localizedDescription)"
            return
        }
        defer { try? FileManager.default.removeItem(at: zip) }
        if Task.isCancelled { return }
        statusLine = "正在上传…"
        do {
            let base = try LanTransfer.parseBaseURL(address)
            UserDefaults.standard.set(address.trimmingCharacters(in: .whitespacesAndNewlines), forKey: Self.addressKey)
            let receipt = try await LanTransfer.uploadShareZip(base: base, file: zip)
            if Task.isCancelled { return }
            successText = "Mac 上的捕获是 \(receipt.name)。\n\(receipt.path)"
        } catch is CancellationError {
            return
        } catch {
            if Task.isCancelled { return }
            errorText = describe(error)
        }
    }

    private func describe(_ error: Error) -> String {
        if let localized = error as? LocalizedError, let text = localized.errorDescription, !text.isEmpty {
            return text
        }
        return error.localizedDescription
    }
}
