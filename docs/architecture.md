# Splatty architecture

## Data flow

1. **Capture (iPhone)** — guided orbit + elevation; lock AE/AF; store images + ARKit poses/intrinsics.
2. **Transfer** — phone → Mac: AirDrop the Share .zip, then unpack it with `Mac/train/unpack_capture_zip.py`, or, on a trusted LAN, POST that same zip to `Mac/train/serve_captures_http.py`. Mac → phone: AirDrop a zip from `Mac/train/pack_ready_capture_zip.py`, or, on a trusted LAN, the same server lists packable captures and the iPhone downloads one into the same importer (see [Transfer](#transfer)).
3. **Train (Mac mini)** — [msplat](https://github.com/rayanht/msplat) (Metal, Apple Silicon); export `.ply` / `.spz` to `splat/vNNN/splat.ply`. `Mac/train/colmap_then_msplat.py` calls `Mac/train/finalize_train_output.py`, which sets `meta.status` to `processing`, then `ready` or `failed`.
4. **Preview (iPhone)** — for a capture that is already `status=ready` and already has a non-empty `splat/<splatVersion>/splat.ply` on disk, the object page opens that file in [MetalSplatter](https://github.com/scier/MetalSplatter) (rotate / pinch-zoom). The preview does not import a zip, does not train, does not run COLMAP, does not upload, and does not change `meta.json`. Finalize on the Mac writes `ready` and `splatVersion`; the library importer is what copies a packed ready zip onto the phone. `raw/` does not need to be on the phone.

## Transfer

**Current path.** On the object page, **Share .zip** zips the asset folder with the system zipper (`NSFileCoordinator` `.forUploading`) and the share sheet AirDrops it to the Mac. `Mac/train/unpack_capture_zip.py` unpacks that zip into `~/Splatty/captures/<capture>/`: if the zip has a single wrapper folder, that folder is peeled so the capture directory itself holds `meta.json`, `transforms.json`, and `raw/`. The script checks that `transforms.json` loads and that `frames` matches the image count in `raw/` (tolerance 0), then prints the absolute path for `colmap_then_msplat.sh` / `msplat-train`. Steps are in `Mac/train/README.md`.

The same folder is already on the phone under `Documents/Splatty/...` (Files app, and Finder over a cable). Copying that directory by hand is a manual fallback; it is already unpacked, so it does not go through the zip script.

**Mac → phone.** After finalize, `meta.status` is `ready` and `splat/<splatVersion>/splat.ply` is a non-empty file. `Mac/train/list_captures.py` lists one level of capture folders under `~/Splatty/captures` (or another parent you pass). `--packable` keeps only folders whose `status` is `ready`, whose canonical ply is a non-empty file, and whose capture mode is not `cd_faces`, so a `processing`, `failed`, or `cd_faces` directory is not passed to pack by mistake. `Mac/train/pack_ready_capture_zip.py` checks that contract, rejects `captureMode` `cd_faces`, and writes `~/Splatty/exports/<capture>.zip`. Pass a `.zip` path to choose the file, or a directory (the capture's parent puts `<capture>.zip` next to the folder). The zip's top folder is the capture name and holds `meta.json`, `cover.jpg` when present, and the whole `splat/` tree. `raw/` is left out unless `--include-raw`, so the stills are not AirDropped by mistake. `depth/`, `sfm/`, masks, and `arkit/` stay on the Mac. Success prints the absolute zip path. AirDrop that zip to the phone's Files app.

**Phone import.** In the iPhone library, **+** → **导入训练结果** (or opening a `.zip` from Files) runs `ReadyZipImporter` in SplattyCore. The zip must extract. One wrapper folder is peeled when every remaining file sits under a single top directory (`__MACOSX` and dotfiles are ignored, same as the packer). `meta.json` must parse as a library asset, `status` must be `ready`, `splatVersion` must be `vNNN` (three ASCII digits, for example `v001`), and `splat/<splatVersion>/splat.ply` must be a non-empty regular file. `captureMode` or `capture_mode` `cd_faces` is rejected. This path does not treat the zip as a Share.zip capture pack: it does not look for `transforms.json` or `raw/`, and a capture pack whose status is not `ready` fails with that reason. Nothing is published into the library until those checks pass.

The on-disk folder is `Documents/Splatty/<folder>/`. `<folder>` is `meta.folder` when that value is one safe path component (not empty, not `.` / `..`, not hidden, no slash). Otherwise it is the peeled zip top-level name, and `meta.json`'s `folder` field is rewritten to match. If the names already agree, `meta.json` bytes are kept. If neither name is safe, import fails. **Same-name policy:** if that folder already exists, import refuses and does not write; the app asks, and **替换** validates the new zip in a temporary directory, then swaps it into place. A zip that fails validation does not delete or partially overwrite the existing folder. The library lists name, cover when `cover.jpg` was packed, status `ready`, and `splatVersion`, and shows the same object after relaunch because it reads that `meta.json`. A folder that is already `ready` with the canonical ply, including one just imported, uses the existing object-page preview (see [Preview](#preview-iphone)). The importer does not render the ply.

**Optional HTTP path (trusted LAN).** `Mac/train/serve_captures_http.py` is a second Mac → phone path beside AirDrop. It binds `127.0.0.1` port `8787` unless you pass `--host` with this Mac's LAN address. It does not bind `0.0.0.0` unless you pass `--bind-all`. That flag prints a warning: the server has no authentication and no TLS, so it belongs on a trusted LAN only. `GET /captures` returns the same JSON objects as `list_captures.py --packable --json`, plus `download` set to `/captures/<name>.zip` (the folder name is percent-encoded). `GET /captures/<name>.zip` builds the ready zip with the `pack_ready_capture_zip.py` contract: `meta.json`, `cover.jpg` when that file is present, and `splat/`. `raw/` is not packed. A folder that is not packable, including `captureMode` `cd_faces`, is left off the list; requesting its zip returns 4xx and a short text reason. Each request logs one short line. File bytes are not logged. There is no Bonjour advertisement.

On the iPhone, Library **+** → **从局域网导入** (or the same button on an empty library). The user types the `http://host:port` the Mac printed. The app fetches the list, downloads the capture you pick, and passes that file to `ReadyZipImporter`. The same-name policy is unchanged: an existing folder is refused, and **替换** swaps it in only after the new zip has been validated. A timeout, a non-JSON list, a non-zip body, or a zip that fails validation does not write a library folder. This download does not accept a Share .zip; that upload is the next paragraph.

**Optional phone → Mac HTTP upload (trusted LAN).** The same `serve_captures_http.py` process accepts `POST /captures`. The body is a Share .zip: raw bytes (`Content-Type: application/zip`, `application/octet-stream`, or `application/x-zip-compressed`) or one `multipart/form-data` file part. `Content-Length` is required unless the body is `Transfer-Encoding: chunked`. A `Content-Disposition` filename, when it is one safe capture name, is what a flat zip (no wrapper folder) is published as. One wrapper folder is still peeled, and that folder's name wins. The bytes are unpacked with the `unpack_capture_zip.py` contract into the captures parent: `transforms.json` and `meta.json` must parse, `raw/` image count must match `frames` (tolerance 0), paths must stay inside the capture, and `captureMode` or `capture_mode` `cd_faces` is refused when `meta.json` at the zip root or in that single wrapper says so. Success is `201` JSON with `name` and the absolute `path`. Failure is 4xx, a short `error:` body, and no capture directory is left behind (the upload temp file and the unpack temp directory are removed). The body must be at most 8 GiB. Each request logs one short line. Zip bytes and image files are not logged.

On the iPhone object page, next to **Share .zip**, **上传到局域网 Mac** asks for the same `http://host:port` (no Bonjour) and uploads the zip Share would have built. A readable alert shows the capture name and path, or the failure. The phone does not write a second library folder for this upload.

**Still later.** Bonjour or mDNS discovery, and any sync that leaves a trusted LAN.

## Asset folder layout

On the iPhone: `Documents/Splatty/<YYYYMMDD>_<slug>_<shortid>/` (date in the phone's local
time zone; slug is ASCII, Chinese names are transliterated, e.g. 皮卡丘 → `pi-ka-qiu`;
shortid is 6 chars from `23456789abcdefghjkmnpqrstuvwxyz`).

```text
YYYYMMDD_<slug>_<shortid>/
  meta.json                  name, category, status, device, counts, capture settings
  cover.jpg                  ~480 px portrait thumbnail
  transforms.json            Nerfstudio-format poses + intrinsics (msplat / ns-train read this)
  raw/frame_00001.jpg        RGB stills (or .heic), sensor-native landscape orientation
  depth/frame_00001.png      LiDAR only: 16-bit PNG, millimetres (0 = invalid), ~256×192
  depth/frame_00001_conf.png LiDAR only: 8-bit PNG, ARConfidenceLevel 0/1/2 (raw values)
  arkit/points3D.ply         seed points: ARKit feature points + LiDAR samples (binary PLY)
  splat/v001/splat.ply       canonical gaussian. Phone import writes this file; preview reads it when status is ready
  splat/v001/                also splat.splat, splat_raw.ply, model.ckpt, report.json, sparse/0
                             next train adds v002, v003, … (vNNN increments; not a fixed v001)
```

> Changed from the first draft (`sfm/` + `arkit/frames.json`): msplat's Nerfstudio loader only
> looks for `<dataset>/transforms.json`, resolves paths relative to that folder (and treats
> paths starting with `.` as CWD-relative), and needs a seed PLY. So `transforms.json` sits at
> the asset root with root-relative paths, and `ply_file_path` points at `arkit/points3D.ply`.
> `sfm/` stays reserved for a Mac-side COLMAP refinement.

### `transforms.json`

Standard Nerfstudio keys plus `splatty_*` extras (ignored by trainers):

```json
{
  "camera_model": "OPENCV",
  "fl_x": 1597.2, "fl_y": 1597.2, "cx": 1001.6, "cy": 754.3, "w": 2016, "h": 1512,
  "k1": 0, "k2": 0, "p1": 0, "p2": 0,
  "ply_file_path": "arkit/points3D.ply",
  "depth_unit_scale_factor": 0.001,
  "frames": [
    {
      "file_path": "raw/frame_00001.jpg",
      "depth_file_path": "depth/frame_00001.png",
      "confidence_file_path": "depth/frame_00001_conf.png",
      "transform_matrix": [[r00, r01, r02, tx], [r10, r11, r12, ty], [r20, r21, r22, tz], [0, 0, 0, 1]],
      "fl_x": 1597.2, "fl_y": 1597.2, "cx": 1001.6, "cy": 754.3, "w": 2016, "h": 1512,
      "timestamp": 51234.567, "captured_at": "2026-10-17T16:00:00+08:00",
      "exposure_duration": 0.0083, "exposure_offset": 0, "ambient_intensity": 980,
      "ambient_color_temperature": 5200, "tracking": "normal", "high_resolution": true,
      "depth_timestamp": 51234.551, "ring": 1, "azimuth_bin": 7, "splatty_index": 1
    }
  ],
  "splatty_format": 1,
  "splatty_pose_source": "arkit",
  "splatty_object_anchor": [0.01, -0.12, -0.31]
}
```

(numbers are illustrative.) Per-frame `fl_x … h` override the top-level ones (hi-res stills
and fallback video frames can differ in size).

**Camera convention.** `transform_matrix` is camera-to-world, row-major, in the
OpenGL/Nerfstudio convention (+X right, +Y up, camera looks down −Z). That is exactly
ARKit's `ARCamera.transform` *for the sensor-native landscape-right orientation*, and the
app saves `capturedImage` in that orientation without rotating it, so the matrix is written
as-is (column-major simd → row-major JSON). For OpenCV/COLMAP (+Y down, +Z forward)
right-multiply by `diag(1, −1, −1, 1)` (`CameraConvention.arkitToOpenCV`). World frame is
ARKit's: metres, +Y up (gravity), origin where the session started. Intrinsics come from
`ARCamera.intrinsics` rescaled to the saved image size.

### `meta.json`

```json
{
  "schemaVersion": 1,
  "id": "k7m2qx",
  "folder": "20261017_pikachu_k7m2qx",
  "name": "Pikachu",
  "category": "figure",
  "createdAt": "2026-10-17T16:00:00+08:00",
  "capturedAt": "2026-10-17T16:12:40+08:00",
  "timeZone": "Asia/Shanghai",
  "status": "captured",
  "device": { "model": "iPhone", "identifier": "iPhone18,1", "systemVersion": "26.0", "hasLiDAR": true },
  "counts": { "images": 124, "depth": 124 },
  "capture": { "targetShots": 120, "imageFormat": "jpeg", "highResolutionFrames": true,
               "depthEnabled": true, "videoFormat": "1920×1440@30 + hi-res stills", "exposureLocked": true },
  "splatVersion": null,
  "notes": "",
  "appVersion": "0.1.0 (1)"
}
```

`category`: `figure | badge | brick | toy | cd | other`.
`status`: `draft` (created, no shots) → `captured` → `processing` → `ready | failed`.

The iPhone app writes `draft` and `captured`. Mac training writes the rest. `colmap_then_msplat.py` sets `processing` when a train starts. On success, `finalize_train_output.py` requires a non-empty `splat/vNNN/splat.ply` (copied there if the ply was written somewhere else), sets `status` to `ready`, and sets `splatVersion` to that folder name (`"v001"`, `"v002"`, …). `v001` is the first train; the next name is one past the highest `splat/vNNN` file or directory, through `v999`. A non-zero train exit, or a missing or empty ply, sets `status` to `failed` and does not claim `ready`. A failed retrain leaves older version folders in place and does not change `splatVersion` to a folder that has no ply. `captureMode` `cd_faces` is rejected and its `meta.json` is not modified. The iPhone preview reads that ready ply; it does not set `status`. The collection viewer shelf lists any capture that contains `splat/vNNN/splat.ply`.

## Preview (iPhone)

The object page shows **预览高斯点** only when `status` is `ready`, `splatVersion` is one path component (for example `v001`), and `splat/<splatVersion>/splat.ply` passes `SplatPreviewGate` in `SplattyCore`. The gate reads the file size and the PLY header, not the body, and not `raw/`.

It refuses, with a message and without a blank success view:

- not `ready`, missing `splatVersion`, or a `splatVersion` that contains a slash
- missing, empty, truncated, or non-gaussian ply (the ARKit seed cloud `arkit/points3D.ply` is not a gaussian)
- partial spherical harmonics (`f_rest_0` without `f_rest_0`…`f_rest_44`)
- more than 2,000,000 vertices or a file larger than 256 MiB

MetalSplatter 1.0.1 then loads an accepted ply. Drag orbits, pinch zooms, and a half-turn about Z matches MetalSplatter's usual upright correction for gaussian PLYs. The drawable's content scale is capped at 2 (a 393×852 pt portrait view is at most about 786×1704 pixels) and the frame rate is capped at 30 fps. A ply under the size cap is not downsampled; decoding can use several times the file size, and a low-memory device can still be jetsam-killed. Limits are the `SplatPreviewLimits.phone` values. The same file is what the collection viewer shelf lists; the browser viewer is separate (`viewer/README.md`).

The app links MetalSplatter (MIT) and does not vendor it. See `LICENSES/README.md`. Zip import is `ReadyZipImporter` in the library; this preview only opens a ply that is already on disk.

### CD face captures

`captureMode` `cd_faces` (schema 3) does not use this training path. The same folder name holds `faces/front.jpg`, `faces/back.jpg`, `faces/spine.jpg`, optional `faces/disc.jpg`, and `model.glb`. `cd.canExport` is true once the three case faces exist; the disc is optional. No `transforms.json`, no COLMAP, no splat. See `docs/cd-capture.md`. Turntable and orbit captures stay on schema 2.

## Capture notes (iPhone)

- Main camera; prefer stills or slow video → frames
- Soft light; textured (not blank) background
- ~36–72 views around; add 1–2 tilt rings
- Glossy/transparent pieces: expect harder quality; soft-matte subjects first
