import SplattyCore
import SwiftUI
import UIKit
import UniformTypeIdentifiers

struct LibraryView: View {
    @Environment(AssetStore.self) private var store
    @State private var showingNew = false
    @State private var showingImporter = false
    @State private var showingLan = false
    @State private var pendingDelete: AssetMeta?
    @State private var path: [String] = []
    @State private var pendingZip: URL?
    @State private var conflict: ImportConflict?
    @State private var replaceChosen = false
    @State private var importError: String?
    @State private var importBusy = false

    var body: some View {
        NavigationStack(path: $path) {
            Group {
                if store.assets.isEmpty {
                    ContentUnavailableView {
                        Label("还没有物体", systemImage: "cube.transparent")
                    } description: {
                        Text("新建一个物体，或导入 Mac 传回的训练结果。手办可以转着拍；光盘拍正面、背面和书脊。")
                    } actions: {
                        Button("新建物体") { showingNew = true }.buttonStyle(.borderedProminent)
                        Button("导入训练结果") { showingImporter = true }
                        Button("从局域网导入") { showingLan = true }
                    }
                } else {
                    List {
                        ForEach(store.assets) { meta in
                            NavigationLink(value: meta.id) {
                                AssetRow(meta: meta, coverURL: store.layout(for: meta).cover, revision: store.revision)
                            }
                            .swipeActions {
                                Button(role: .destructive) { pendingDelete = meta } label: {
                                    Label("删除", systemImage: "trash")
                                }
                            }
                        }
                    }
                    .refreshable { store.reload() }
                }
            }
            .navigationTitle("Splatty")
            .toolbar {
                ToolbarItem(placement: .primaryAction) {
                    Menu {
                        Button("新建物体", systemImage: "plus") { showingNew = true }
                        Button("导入训练结果", systemImage: "square.and.arrow.down") { showingImporter = true }
                        Button("从局域网导入", systemImage: "network") { showingLan = true }
                    } label: {
                        Label("新建或导入", systemImage: "plus")
                    }
                    .disabled(importBusy || conflict != nil)
                }
            }
            .overlay {
                if importBusy {
                    ProgressView("正在导入…")
                        .padding()
                        .background(.regularMaterial, in: RoundedRectangle(cornerRadius: 12))
                }
            }
            .navigationDestination(for: String.self) { id in
                ObjectDetailView(assetID: id)
            }
            .sheet(isPresented: $showingNew) {
                NewObjectSheet { name, category in
                    do {
                        let meta = try store.create(name: name, category: category)
                        path.append(meta.id)
                    } catch {
                        // Surface via store error banner on next render.
                    }
                }
            }
            .confirmationDialog(
                "删除「\(pendingDelete?.name ?? "")」？",
                isPresented: Binding(get: { pendingDelete != nil }, set: { if !$0 { pendingDelete = nil } }),
                titleVisibility: .visible
            ) {
                Button("删除物体和全部照片", role: .destructive) {
                    if let m = pendingDelete { store.delete(m) }
                    pendingDelete = nil
                }
            }
            .onAppear { store.reload() }
            .sheet(isPresented: $showingLan) {
                LanImportSheet { url in
                    showingLan = false
                    Task { await importDownloaded(url) }
                }
            }
            .fileImporter(isPresented: $showingImporter, allowedContentTypes: [.zip], allowsMultipleSelection: false) { result in
                switch result {
                case .failure(let error):
                    if !Self.isCancellation(error) { importError = error.localizedDescription }
                case .success(let url):
                    Task { await importPicked(url) }
                }
            }
            .alert("无法导入", isPresented: Binding(get: { importError != nil }, set: { if !$0 { importError = nil } })) {
                Button("好", role: .cancel) { importError = nil }
            } message: {
                Text(importError ?? "")
            }
            .confirmationDialog(
                "已经有同名物体",
                isPresented: Binding(
                    get: { conflict != nil },
                    set: { presented in
                        if !presented {
                            conflict = nil
                            if !replaceChosen { discardPendingZip() }
                        }
                    }
                ),
                titleVisibility: .visible
            ) {
                Button("替换", role: .destructive) {
                    replaceChosen = true
                    conflict = nil
                    Task { await commitImport(replace: true) }
                }
                Button("取消", role: .cancel) {}
            } message: {
                Text("资料库里已有文件夹 \(conflict?.folder ?? "")（\(conflict?.name ?? "")）。替换会删掉里面现有的文件。不替换则这次导入不会写入任何东西。")
            }
        }
        .onOpenURL { url in
            guard url.pathExtension.lowercased() == "zip" else { return }
            Task { await importPicked(url) }
        }
    }

    /// The sheet already saved a complete zip in a temp file. Same-name policy
    /// matches a file import: refuse first, replace only after 替换.
    private func importDownloaded(_ url: URL) async {
        discardPendingZip()
        replaceChosen = false
        pendingZip = url
        await commitImport(replace: false)
    }

    /// Copy the picked zip while its security scope is open, then import it.
    /// An existing folder is left untouched until the user confirms 替换.
    private func importPicked(_ url: URL) async {
        discardPendingZip()
        replaceChosen = false
        let scratch = FileManager.default.temporaryDirectory.appendingPathComponent("splatty-picked-\(UUID().uuidString).zip")
        let accessing = url.startAccessingSecurityScopedResource()
        defer { if accessing { url.stopAccessingSecurityScopedResource() } }
        do {
            try FileManager.default.copyItem(at: url, to: scratch)
        } catch {
            if !Self.isCancellation(error) { importError = error.localizedDescription }
            return
        }
        pendingZip = scratch
        await commitImport(replace: false)
    }

    private func commitImport(replace: Bool) async {
        guard let zip = pendingZip else { return }
        importBusy = true
        defer { importBusy = false }
        do {
            let meta = try await store.importReadyZip(from: zip, replaceExisting: replace)
            discardPendingZip()
            conflict = nil
            replaceChosen = false
            path.append(meta.id)
        } catch let error as ReadyZipImportError {
            if case .alreadyExists(let folder, let name) = error, !replace {
                conflict = ImportConflict(folder: folder, name: name)
                return
            }
            discardPendingZip()
            conflict = nil
            replaceChosen = false
            importError = error.localizedDescription
        } catch {
            discardPendingZip()
            conflict = nil
            replaceChosen = false
            importError = error.localizedDescription
        }
    }

    private func discardPendingZip() {
        if let pendingZip {
            try? FileManager.default.removeItem(at: pendingZip)
        }
        pendingZip = nil
    }

    private static func isCancellation(_ error: Error) -> Bool {
        if error is CancellationError { return true }
        if let cocoa = error as? CocoaError, cocoa.code == .userCancelled { return true }
        return false
    }
}

private struct ImportConflict: Identifiable {
    let id = UUID()
    let folder: String
    let name: String
}

struct AssetRow: View {
    let meta: AssetMeta
    let coverURL: URL
    let revision: Int

    var body: some View {
        HStack(spacing: 12) {
            CoverImage(url: coverURL, revision: revision)
                .frame(width: 56, height: 56)
                .clipShape(RoundedRectangle(cornerRadius: 8))
            VStack(alignment: .leading, spacing: 2) {
                Text(meta.name).font(.headline)
                Text(meta.category.label).font(.caption).foregroundStyle(.secondary)
                if meta.status == .ready {
                    Text("ready · \(meta.splatVersion ?? "—")")
                        .font(.caption).foregroundStyle(.secondary)
                } else {
                    Text("\(meta.counts.images) 张" + (meta.counts.depth > 0 ? " · \(meta.counts.depth) 深度" : ""))
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer()
            StatusBadge(status: meta.status)
        }
    }
}

struct CoverImage: View {
    let url: URL
    let revision: Int

    var body: some View {
        if let img = UIImage(contentsOfFile: url.path) {
            Image(uiImage: img).resizable().scaledToFill()
        } else {
            ZStack {
                Color.secondary.opacity(0.15)
                Image(systemName: "camera.viewfinder").foregroundStyle(.secondary)
            }
        }
    }
}

struct StatusBadge: View {
    let status: AssetStatus

    var body: some View {
        Text(label)
            .font(.caption2.bold())
            .padding(.horizontal, 8).padding(.vertical, 3)
            .background(color.opacity(0.2), in: Capsule())
            .foregroundStyle(color)
    }

    private var label: String {
        switch status {
        case .draft: "未拍"
        case .captured: "已拍"
        case .processing: "训练中"
        case .ready: "完成"
        case .failed: "失败"
        }
    }

    private var color: Color {
        switch status {
        case .draft: .gray
        case .captured: .blue
        case .processing: .orange
        case .ready: .green
        case .failed: .red
        }
    }
}
