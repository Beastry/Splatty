# Splatty iOS app — capture MVP

SwiftUI + ARKit app that captures a collectible from many viewpoints and writes a
dataset the home Mac mini can train with [msplat](https://github.com/rayanht/msplat)
(Nerfstudio `transforms.json` format). Training stays on the Mac. When a ready capture
already has `splat/<splatVersion>/splat.ply` on disk, the object page can open a
MetalSplatter preview (rotate and pinch-zoom). The preview does not train, run COLMAP,
upload, or import a zip.

- iOS 18+, iPhone only, portrait
- Swift 6 (strict concurrency), SwiftUI, ARKit + RealityKit `ARView` for capture
- App target links [MetalSplatter](https://github.com/scier/MetalSplatter) 1.0.1 (MIT),
  including its SplatIO / PLYIO targets and the spz-swift package those pull in (MIT).
  Notices are in [`LICENSES/README.md`](../../LICENSES/README.md). `SplattyCore` has no
  third-party dependencies.
- Pure logic lives in the local Swift package [`SplattyCore/`](SplattyCore) (pose math,
  coverage binning, `transforms.json` / `meta.json` writers, naming, depth/PLY encoding,
  and the preview gate that checks a ply header without Metal)
  and is unit-tested with XCTest

## Build & run (Mac)

```bash
brew install xcodegen            # once (spec checked with XcodeGen 2.44.1)
cd Apps/Splatty
xcodegen generate                # writes Splatty.xcodeproj (git-ignored)
open Splatty.xcodeproj
```

`project.yml` already sets `DEVELOPMENT_TEAM` to `YNQ2233752` (same as MacShot / Octoshot).

The app target also fetches MetalSplatter 1.0.1. That package's manifest is Swift tools 6.1, which Xcode 26.2 can resolve. `SplattyCore` does not depend on it, so `swift test` stays on Swift 6.0.

### Simulator (verified)

```bash
xcodegen generate
xcodebuild -project Splatty.xcodeproj -scheme Splatty \
  -destination 'platform=iOS Simulator,name=iPhone 17 Pro' -configuration Debug build
```

Verified **BUILD SUCCEEDED** on Neil's Mac mini (Xcode 26.2 / iOS Simulator 26.3.1, iPhone 17 Pro) on 2026-10-17. `SplattyCore` `swift test`: 33/33 pass.

### Real iPhone

ARKit capture needs a physical device (simulator has no camera / world tracking).

1. Open `Splatty.xcodeproj` in Xcode (or run `open Splatty.xcodeproj` after `xcodegen generate`).
2. Confirm **Splatty** target → **Signing & Capabilities** → Team is **Xincao Xu (YNQ2233752)**. If the bundle id `com.neardws.splatty` clashes, change it there (or in `project.yml` and regenerate).
3. On the iPhone: **Settings → Privacy & Security → Developer Mode → On**, then reboot if prompted.
4. USB-connect (or wireless after pairing) the phone; unlock it and tap **Trust**.
5. In Xcode pick the phone as the run destination → **⌘R**.
6. First launch: allow **Camera** (and motion/AR if prompted).

CLI alternative:

```bash
xcodebuild -project Splatty.xcodeproj -scheme Splatty \
  -destination 'generic/platform=iOS' -allowProvisioningUpdates build
```

### Tests

```bash
cd Apps/Splatty/SplattyCore && swift test          # fastest, runs on macOS (or Linux)
# or in Xcode: Product → Test (⌘U) on an iOS Simulator — runs SplattyCoreTests
```

ARKit capture itself needs a real device (the simulator has no camera / ARKit tracking).

## What the app does

**Library** — list of objects (cover, name, category, view count, status). `+` creates an
object (name + category: figure / badge / brick / toy / other), imports a Mac ready zip,
or pulls one from a trusted LAN; swipe or the detail page deletes it (with confirmation).
A ready object shows `ready` and its `splatVersion` (for example `v001`). The object page
previews that ply (see Preview).

**光盘封面** is a third 拍摄方式: front, back, and spine of a jewel case, optional disc. Export is allowed after the three faces; the disc never blocks it. Files are `faces/*.jpg` and `model.glb` (no COLMAP, no 3DGS). See [`docs/cd-capture.md`](../../docs/cd-capture.md).

**Capture** (object page → *开始拍摄*): a guided flow, see [`docs/capture-ux.md`](../../docs/capture-ux.md).

- 3-page Chinese onboarding on first run (**?** to reopen)
- Tap the object centre (or **就是中间这个**). Exposure + white balance lock automatically
- 3 rings in order 中位 → 高位 → 低位. An AR ring of segments around the object (grey →
  green, yellow = next target), a 2D dial, and a big direction pill (向左/向右慢慢绕, 抬高/放低)
- **One auto-shot per uncovered bin**, never in covered bins. Bad frames are rejected with a
  reason (太快 / 太暗 / 跟踪不稳 / 太近 / 太远)
- Haptic tick per shot, success haptic + "next ring" card when a ring completes, "可以了"
  with 完成 / 继续补拍 at the end. Rings can be skipped (… menu or the ring card)
- Turntable default plan **标准**: 10 + 6 + 2 bins, done at ~18 photos (快速 ~13, 精细 ~30); soft 「可以导出了」 at ~85% azimuth + ≥12 shots — never blocks export
- Per shot (unchanged): hi-res still via `captureHighResolutionFrame` (falls back to the video
  frame), intrinsics scaled to the saved image, c2w pose, timestamps, exposure/light, tracking.
  LiDAR depth (16-bit mm PNG) + confidence when enabled. Seed points go to `arkit/points3D.ply`

**Preview** — object page, only when `status` is `ready`. The button **预览高斯点**
opens `splat/<splatVersion>/splat.ply` in MetalSplatter. Drag rotates, pinch zooms,
double-tap or **复位** resets the orbit. A missing, empty, corrupt, oversized, or
non-gaussian ply (including the ARKit seed `arkit/points3D.ply`) stays on the detail
page as a red explanation, or on a **无法预览** screen if it fails while loading.
Devices without Metal get that same explanation. Nothing in this path starts training,
COLMAP, or an upload, and `raw/` is not required.

The button is hidden unless `status` is `ready`. `splatVersion` must be a single
folder name. The Mac finalize step is what writes `ready` and the ply; this screen
does not change `meta.json`.

**Export** — *Share .zip* zips the object folder with the system zipper
(`NSFileCoordinator` `.forUploading`) and opens the share sheet → AirDrop to the Mac mini.
The same section's **上传到局域网 Mac** builds that same zip and POSTs it to a Mac you
type as `http://host:port` (no Bonjour). See [Upload a capture to the LAN](#upload-a-capture-to-the-lan).
The folder is also visible in **Files → On My iPhone → Splatty → Splatty**
(`UIFileSharingEnabled` + `LSSupportsOpeningDocumentsInPlace`), and in Finder when the
phone is connected by cable.

**Import a trained splat** — Library **+** → **导入训练结果**, or open a `.zip` from Files.
Pick the ready zip AirDropped from the Mac (`Mac/train/pack_ready_capture_zip.py`). The
app checks that the zip extracts, that after one wrapper folder `meta.json` parses with
`status` `ready` and `splatVersion` `vNNN`, and that `splat/<splatVersion>/splat.ply` is a
non-empty file. `captureMode` `cd_faces` is rejected. A Share .zip (the capture pack with
`transforms.json` and `raw/`) is not accepted on this path. The folder is written to
`Documents/Splatty/<folder>/`, where `<folder>` is `meta.folder` when that name is a single
safe path component, otherwise the zip's top-level folder name. **If that folder already
exists, import stops and asks before replacing it.** Confirming **替换** swaps in the new
folder only after the zip has been validated in a temporary directory. A failed zip does
not delete or half-write the existing one. The library then shows the name, the cover when
the zip had `cover.jpg`, status `ready`, and the splat version. Relaunch reads the same
`meta.json`. The row shows `ready` and the splat version. The existing **预览高斯点**
button opens the imported ply; this import path does not change that preview.

**Import from the LAN** — Library **+** → **从局域网导入** (also on an empty library).
On the Mac, `python3 Mac/train/serve_captures_http.py --host <lan-ip> --port 8787` prints
`listening on http://<lan-ip>:8787/captures`. Type `http://<lan-ip>:8787` into the sheet
(the server root; a trailing `/captures` is accepted and stripped). The app does not
browse Bonjour. It fetches `GET /captures`, you pick a row, and it downloads
`/captures/<name>.zip` into a temp file. That file is passed to the same
`ReadyZipImporter` as **导入训练结果**, including the same-name rule: refuse first,
replace only after you confirm **替换**. The list waits 20 seconds. The zip waits 3
minutes, because the Mac packs `splat/` before sending the first byte.

Failures stay out of the library. A timeout, a non-JSON list, an HTTP error (including
a `cd_faces` or not-ready capture), a body that is not a zip, or a zip that fails
validation shows a readable message and does not leave a half-written folder. The sheet
says the transfer is plaintext and only for a trusted LAN. The last typed address is
kept in `UserDefaults` on the phone (`splatty.lanBaseURL`).

**Upload a capture to the LAN** — object page, next to **分享 .zip**, **上传到局域网 Mac**.
The Mac must already be running `serve_captures_http.py` (see `Mac/train/README.md`).
Type the same `http://host:port` root the Mac printed (a trailing `/captures` is
accepted and stripped). The app does not browse Bonjour. It zips the current object
with the same `NSFileCoordinator` `.forUploading` call Share uses, then
`POST`s that file to `/captures` as `application/zip` with the folder name in
`Content-Disposition`. The Mac unpacks it with the `unpack_capture_zip.py` contract
(tolerance 0) into its captures parent. Success shows the capture name and the
absolute path. A timeout, a refused zip (not a zip, missing `transforms.json`,
frame mismatch, unsafe name, or `cd_faces`), or a Mac that already has that folder
shows the server's `error:` text and does not claim success. The phone does not
write another library folder. The zip in tmp is deleted after the attempt. The
upload waits up to 5 minutes. The last typed address is the same `UserDefaults`
key as import (`splatty.lanBaseURL`).

A `cd_faces` object can open the sheet, but the Mac rejects that zip: it is
`faces/` and `model.glb`, not a training capture.

iOS App Transport Security blocks cleartext `http://` to a numeric IP unless the app
allows it. `Info.plist` sets `NSAllowsArbitraryLoads` and `NSAllowsLocalNetworking`
for this typed address, and `NSLocalNetworkUsageDescription` for the local-network
prompt (download and upload). There is no TLS certificate and no account. Do not
point the phone at a server you do not trust. The transfer is plaintext and only
for a trusted LAN. Anyone who can reach the Mac's port can upload a Share zip
into that captures folder.

## On-disk format

See [`docs/architecture.md`](../../docs/architecture.md). Short version:

```text
Documents/Splatty/20261017_pikachu_k7m2qx/
  meta.json
  cover.jpg
  transforms.json        # Nerfstudio format; msplat-train <this folder>
  raw/frame_00001.jpg
  depth/frame_00001.png  depth/frame_00001_conf.png   (LiDAR only)
  arkit/points3D.ply
  splat/v001/splat.ply   # written by a Mac ready-zip import; preview reads it when status is ready
```

On the Mac mini (once unzipped): `msplat-train ~/Splatty/20261017_pikachu_k7m2qx -n 7000`
(see `Mac/train/`). Nerfstudio also reads it: `ns-train splatfacto --data <folder>`.

## Real-device test checklist

Use a matte, textured object on a textured surface, soft light. Ideally test on one LiDAR
(Pro) and one non-LiDAR iPhone.

- [ ] App installs and launches; camera permission prompt shows the bilingual text
- [ ] Create object "Test 测试" / figure → appears in library as `draft`, 0 views; folder name
      looks like `YYYYMMDD_test-ce-shi_xxxxxx` (date in local time)
- [ ] First 开始拍摄 shows the 3 tip cards; 开始拍摄/跳过 closes them; **?** reopens
- [ ] Placing: reticle + "轻点它的中心"; tap the object → AR ring of grey segments around it, one yellow
- [ ] Walk slowly as the pill says (向右/向左慢慢绕) → each new segment shoots once (tick + flash), turns
      green, and the yellow target moves on; walking back over green segments takes **no** photos
- [ ] Move fast / cover lens / step very close or far → red reason pill, no shot
- [ ] Mid ring done (22/24) → success haptic + "把手机抬高…" card with a bobbing arrow; raise the phone → card hides
- [ ] High then low ring; "这圈跳过" works; final "可以了！共 ~44 张" → 完成 (or 继续补拍)
- [ ] Bottom-right camera button still takes a manual extra shot
- [ ] LiDAR phone: library shows "N 深度"; … menu → turn off 保存 LiDAR 深度 → new shots have no depth
- [ ] Done → library shows cover, view count, status `captured`
- [ ] Files app → On My iPhone → Splatty → folder contains `raw/`, `transforms.json`,
      `meta.json`, `arkit/points3D.ply` (+ `depth/` on LiDAR)
- [ ] Same LAN: Mac `serve_captures_http.py --host <LAN-IP>`, phone **从局域网导入**, type the printed `http://host:port`, import one ready capture. A wrong address or a `cd_faces` zip shows a readable error and does not create a library folder
- [ ] Same LAN: object page **上传到局域网 Mac**, type the printed `http://host:port`, upload one Share zip. The Mac captures folder gains that capture. A bad address or a `cd_faces` object shows a readable error and does not leave a half-written capture on the Mac
- [ ] Share .zip → AirDrop to the Mac → unzip → `python3 -m json.tool transforms.json` is valid,
      image count = frame count, open `points3D.ply` in MeshLab/Blender: points sit around the object
- [ ] Mac: `msplat-train <folder> -n 2000` starts and converges to something recognisable
- [ ] Ready object whose folder contains non-empty `splat/<splatVersion>/splat.ply` → **预览高斯点** shows the splat; drag rotates, pinch zooms, 复位 / double-tap resets. No training, COLMAP, or upload starts
- [ ] Ready object with a missing, empty, or corrupt ply shows the red reason or **无法预览**, and does not crash. Draft / captured / processing objects have no preview button
- [ ] Re-shoot an object (clears old views) and delete an object (folder disappears)
- [ ] Background the app mid-capture and return → session resumes (or shows interrupted), no crash

Please note for the Mac side: the actual saved resolution, whether ARKit attaches
`sceneDepth` to hi-res frames (`depth_timestamp` ≠ `timestamp` means it didn't), and
whether msplat's result looks aligned.

## Gaussian preview limits

Numbers live in `SplatPreviewLimits.phone` (`SplattyCore`). The app reads them; it does not downsample.

| Limit | Value |
|---|---|
| Vertices | 2,000,000. A larger header is refused before the body is read. |
| File size | 256 MiB (`256 * 1024 * 1024` bytes). Same refusal. |
| Resolution | `MTKView` content scale is capped at 2. A 393×852 pt portrait view is at most about 786×1704 pixels. |
| Frame rate | Capped at 30 fps. A large ply under the cap can still fall below that when the GPU is busy. |
| Memory | The cap avoids reading the body of a huge file. Under the cap, decode still peaks at several times the file size (the PLY plus MetalSplatter's point array and GPU buffers). A low-memory iPhone can still be killed by the system; the preview cannot show an error after jetsam. Close other apps, or preview that ply on the Mac. |
| SH | `f_dc_0..2` plus either no `f_rest_*`, or all of `f_rest_0`…`f_rest_44`. A partial `f_rest_` set is refused. `red/green/blue` (float or uchar) is accepted when there is no `f_dc`. |
| Orientation | The first frame applies MetalSplatter's usual half-turn about Z so common gaussian PLYs are upright, then orbits around the ply bounds. COLMAP / msplat coordinates may still need a drag. |
| Devices | Needs Metal. `UIRequiredDeviceCapabilities` already requires arm64. MetalSplatter traps on Intel (`x86_64`); this app does not run there. |
| What you need on the phone | `meta.json` with `status=ready` and `splatVersion`, plus `splat/<splatVersion>/splat.ply`. Not the `raw/` photo set. |

Put a finished capture in place with the Files app, a cable copy of that ply (and `meta.json`), or **导入训练结果**. The preview still only opens a ply that is already on disk.

## Known limits / unverified

- Not compiled here: the app target was written on Linux without Xcode. `SplattyCore` builds
  and its 33 tests pass with Swift 6.0.3 (Linux); the ARKit/SwiftUI code was checked against
  Apple's API docs but has **not** been compiled — expect a few fix-ups on first build.
- Images are stored unrotated (landscape sensor orientation) so intrinsics and poses line up;
  viewers will show them sideways. That's intended.
- Hi-res stills: ARKit's `captureHighResolutionFrame` resolution varies by device (often 12 MP;
  48 MP not expected). One still at a time; auto mode waits for the previous save.
- Depth for hi-res stills may come from the video frame at trigger time (a few ms earlier).
- Distortion is assumed zero (`k1..p2 = 0`); ARKit images are already rectified enough for
  splatting, but COLMAP refinement on the Mac is still an option.
- ARKit poses drift a little over long captures; a re-shoot always starts a fresh ARKit
  world (no resume across sessions — poses would not share a frame).
- Exposure lock depends on the device exposing `configurableCaptureDeviceForPrimaryCamera`.
- Turntable mode is in the app (the object rotates and the phone stays still). Listing and packing a trained capture on the Mac is described in Mac/train/README.md.
- Blur check is a motion model (angular/linear speed × exposure), not an image sharpness metric.
- App icon artwork is provided in `AppIcon.appiconset` (1024×1024 universal iOS slot). How it looks on a device home screen still depends on the phone.
- Importing a Mac ready zip writes the folder and refreshes the library. It does not change the MetalSplatter preview; **预览高斯点** opens the ply after import.
- LAN import (**从局域网导入**) is plaintext HTTP with no login and no Bonjour. The Mac server defaults to `127.0.0.1` and refuses `0.0.0.0` unless `--bind-all`. The iOS UI for this path was not compiled or run on a device or simulator in the change that added it; `SplattyCore` tests cover the URL, the JSON list, the download, and the handoff to `ReadyZipImporter`.
