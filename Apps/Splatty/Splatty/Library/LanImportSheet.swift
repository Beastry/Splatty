import SplattyCore
import SwiftUI

/// Library sheet: type `http://host:port`, pick a packable capture, download its zip.
///
/// There is no Bonjour lookup. The zip is passed to the same importer as a
/// file picked from Files. A failed fetch does not call that importer.
struct LanImportSheet: View {
    var onZip: (URL) -> Void

    @Environment(\.dismiss) private var dismiss
    @State private var address = UserDefaults.standard.string(forKey: Self.addressKey) ?? ""
    @State private var entries: [LanCaptureEntry] = []
    @State private var fetched = false
    @State private var busy = false
    @State private var statusLine = ""
    @State private var errorText: String?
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
                        .onSubmit { start { await fetchList() } }
                    Button(busy ? "正在连接…" : "获取列表") { start { await fetchList() } }
                        .disabled(busy || address.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                } footer: {
                    Text("只在受信的家庭局域网上使用。传输没有加密，也没有登录。手机不会自动搜索 Mac，需要你自己填写地址。")
                }
                if fetched {
                    Section {
                        if entries.isEmpty {
                            Text("这个地址上没有可以导入的训练结果。")
                                .foregroundStyle(.secondary)
                        } else {
                            ForEach(entries, id: \.name) { entry in
                                Button {
                                    start { await download(entry) }
                                } label: {
                                    VStack(alignment: .leading, spacing: 2) {
                                        Text(entry.name)
                                        Text(subtitle(entry))
                                            .font(.caption)
                                            .foregroundStyle(.secondary)
                                    }
                                }
                                .disabled(busy)
                            }
                        }
                    } header: {
                        Text("可导入")
                    }
                }
            }
            .navigationTitle("从局域网导入")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("关闭") { dismiss() }
                }
            }
            .overlay {
                if busy {
                    ProgressView(statusLine.isEmpty ? "请稍候…" : statusLine)
                        .padding()
                        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
                }
            }
            .alert("无法从局域网导入", isPresented: Binding(get: { errorText != nil }, set: { if !$0 { errorText = nil } })) {
                Button("好", role: .cancel) { errorText = nil }
            } message: {
                Text(errorText ?? "")
            }
        }
        .onDisappear { task?.cancel() }
    }

    private func subtitle(_ entry: LanCaptureEntry) -> String {
        let status = entry.status ?? "ready"
        let version = entry.splatVersion ?? "—"
        return "\(status) · \(version)"
    }

    private func start(_ work: @escaping () async -> Void) {
        task?.cancel()
        task = Task { await work() }
    }

    private func fetchList() async {
        entries = []
        fetched = false
        busy = true
        statusLine = "正在获取列表…"
        defer {
            busy = false
            statusLine = ""
        }
        do {
            let base = try LanTransfer.parseBaseURL(address)
            let rows = try await LanTransfer.fetchList(base: base)
            if Task.isCancelled { return }
            entries = rows
            fetched = true
            UserDefaults.standard.set(address.trimmingCharacters(in: .whitespacesAndNewlines), forKey: Self.addressKey)
        } catch is CancellationError {
            return
        } catch {
            if Task.isCancelled { return }
            errorText = describe(error)
        }
    }

    private func download(_ entry: LanCaptureEntry) async {
        busy = true
        statusLine = "正在下载…"
        defer {
            busy = false
            statusLine = ""
        }
        let destination = FileManager.default.temporaryDirectory
            .appendingPathComponent("splatty-lan-\(UUID().uuidString).zip")
        var published = false
        defer {
            if !published { try? FileManager.default.removeItem(at: destination) }
        }
        do {
            let base = try LanTransfer.parseBaseURL(address)
            try await LanTransfer.downloadZip(base: base, name: entry.name, to: destination)
            if Task.isCancelled { return }
            published = true
            onZip(destination)
            dismiss()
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
