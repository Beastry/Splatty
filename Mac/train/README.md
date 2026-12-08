# Mac mini training

Target: home Mac mini (Apple Silicon). Poses come from COLMAP (via `pycolmap`),
training from [msplat](https://github.com/rayanht/msplat) (Apache-2.0).
ARKit poses are not used, so the same pipeline works for orbit captures and for
turntable captures (object rotates, phone still), where ARKit world poses are wrong.

## From an iPhone Share .zip

1. On the iPhone object page, tap **Share .zip** (system share sheet).
2. AirDrop the `.zip` to this Mac. On a trusted LAN you can skip AirDrop: **上传到局域网 Mac**, type the URL printed by `serve_captures_http.py`, and the phone POSTs that same zip. Details are under [Serve captures on the LAN](#serve-captures-on-the-lan).
3. Unpack and check it (no msplat, no GPU). Skip this step when the phone uploaded over HTTP; the server already unpacked the zip and printed the capture path in its JSON response:

   ```bash
   python3 Mac/train/unpack_capture_zip.py ~/Downloads/20261017_pikachu_k7m2qx.zip
   ```

   The capture is written under `~/Splatty/captures/` unless you pass another parent
   directory. One wrapper folder inside the zip is peeled, so the result is a single
   capture directory. Success prints that directory's absolute path. The script exits
   non-zero if `transforms.json` is missing or is not JSON, or if `frames` does not
   match the images sitting directly in `raw/` (`.jpg` / `.jpeg` / `.png` / `.heic` /
   `.heif`). Tolerance is **0** (exact). Dotfiles and `__MACOSX` are ignored.
   `captureMode` or `capture_mode` `cd_faces` is refused when `meta.json` at the
   zip root, or in the single wrapper folder, says so.
4. Train with the printed path (setup below, once):

   ```bash
   Mac/train/colmap_then_msplat.sh /absolute/path/printed/above --remask --drop-inconsistent --eval
   ```

   `msplat-train <that-path> -n 7000` reads the same folder.

5. List the captures before packing (no GPU). The parent defaults to `~/Splatty/captures`, the same directory unpack uses:

   ```bash
   python3 Mac/train/list_captures.py --packable
   ```

   Each row includes the absolute path. Pass a packable path to the next step. A missing parent exits non-zero. Zero rows after the filter still exits 0 unless you pass `--require-any`. Details are under [List captures](#list-captures).

6. Pack the ready capture and AirDrop the zip back to the phone (no GPU). On the iPhone, Library **+** → **导入训练结果** (see `Apps/Splatty/README.md`). A folder already on the phone with `status=ready` and the canonical ply can be previewed in the app:

   ```bash
   python3 Mac/train/pack_ready_capture_zip.py /absolute/path/from/list_captures
   ```

   The default zip is `~/Splatty/exports/<capture>.zip`. Details are under [Pack a ready capture](#pack-a-ready-capture).

7. Or, on a trusted LAN, serve the packable captures and import one on the phone (no Bonjour, no GPU). The default listen address is loopback. Pass this Mac's LAN address so the phone can connect:

   ```bash
   python3 Mac/train/serve_captures_http.py --host 192.168.1.10 --port 8787
   ```

   The process prints `listening on http://192.168.1.10:8787/captures`. On the iPhone, Library **+** → **从局域网导入**, and type `http://192.168.1.10:8787` (the root, not `/captures`). Details and the `--bind-all` warning are under [Serve captures on the LAN](#serve-captures-on-the-lan).

Check only, without a phone, GPU, or the training env (unpack: 2 tiny JPEGs plus failure cases; finalize: a fake `splat.ply` and `meta.json`; pack: a fake ready directory; list: ready, failed, bad meta, and cd_faces folders; HTTP: a temp captures directory, urllib, and curl, including a Share zip upload):

```bash
python3 Mac/train/test_unpack_capture_zip.py
python3 Mac/train/test_finalize_train_output.py
python3 Mac/train/test_pack_ready_capture_zip.py
python3 Mac/train/test_list_captures.py
python3 Mac/train/test_serve_captures_http.py
python3 Mac/train/test_upload_capture_http.py
```

## Setup (once, no sudo)

```bash
uv venv -p 3.12 ~/Developer/splat-env/.venv
uv pip install -p ~/Developer/splat-env/.venv "msplat[cli]" pycolmap numpy pillow scipy
# optional, for --remask (BiRefNet, ~1 GB model download on first use):
uv pip install -p ~/Developer/splat-env/.venv "rembg[cpu]"
```

`SPLATTY_PY` overrides the interpreter path.

## Run

```bash
# <capture> is the absolute path printed by unpack_capture_zip.py.
# Use masks/ from a turntable build, or generate them:
Mac/train/colmap_then_msplat.sh <capture> --remask --drop-inconsistent --eval
```

Defaults: SIFT at 4096 px, 1/2-res training, 15k iterations, black background when masked.

A `captureMode` of `cd_faces` is refused. Those folders are jewel-case photos
(`faces/*.jpg` + `model.glb`) and are not trained. See `docs/cd-capture.md`.

Stages:

1. Masks: `masks/` from the app, `--mask DIR`, or `--remask` (rembg BiRefNet, 1/2-res input).
2. COLMAP on object pixels only (`ImageReader.mask_path`), one shared OPENCV camera,
   exhaustive matching (< 200 images), incremental mapping, largest model -> `sfm/sparse/0`.
   Warns if < 80 % register (`物体纹理太少，建议改用绕拍`).
3. Undistort images to PINHOLE (`sfm/undist`) and warp masks the same way
   (msplat reads OPENCV params but ignores distortion).
4. Composite onto black with the tight mask (no dilation: a margin leaves a light halo).
5. msplat training (`keep_crs`).
6. Per-view fit check: views that fit > 6 dB worse than the median are reported as
   `inconsistent_views` (object moved / parts moved between shots); `--drop-inconsistent`
   retrains without them, `--exclude 16-25,41-47` drops frames by number.
7. Cleanup (masked): mask visual-hull carving (70 % of views, generous dilation),
   opacity < 0.05, splats larger than 8 % of the object. Writes `splat.ply`,
   `splat_raw.ply`, `splat.splat`, pruned `model.ckpt`.
8. Cameras are copied to `splat/vNNN/sparse/0` so viewers frame the splat in its own coordinates.
9. Finalize (`finalize_train_output.py`): when `splat/vNNN/splat.ply` is a non-empty file,
   `meta.json` `status` becomes `ready` and `splatVersion` becomes that `vNNN`.
   The script sets `status` to `processing` before these stages. A non-zero exit, or a
   missing or empty ply, sets `status` to `failed` and does not claim `ready`.

## Finalize

`vNNN` increments. The first train is `v001`. The next is `v002`, then `v003`, and so on:
one past the highest `splat/vNNN` name already in `splat/` (file or directory), through
`v999`. This is the same rule `colmap_then_msplat.py` uses. It is not a fixed overwrite of
`v001`. `--version v003` pins that folder. The name must be `v` plus three digits.

The train script already writes the canonical `splat/vNNN/splat.ply`. Finalize leaves that
file in place. If the only ply is somewhere else, copy it in (or move it):

```bash
python3 Mac/train/finalize_train_output.py begin <capture>
python3 Mac/train/finalize_train_output.py success <capture> [--ply PATH] [--version v001] [--move]
python3 Mac/train/finalize_train_output.py fail <capture> [--reason TEXT]
```

`begin` prints `processing`. `success` prints the absolute `splat.ply` path. `fail` prints
`failed`. `success` with no ply file sets `status` to `failed` and exits non-zero. Bytes are
copied as-is; they are not parsed as a Gaussian splat. A failure reason is printed, not stored,
so `notes` is left alone.

`splatVersion` is the folder name (`"v001"`), the same field as `docs/architecture.md` and the
viewer fixtures. A failed retrain does not delete older `splat/vNNN/` folders and does not
point `splatVersion` at a folder that has no ply.

`captureMode` `cd_faces` is rejected and its `meta.json` is not modified.

The iPhone object page previews `splat/<splatVersion>/splat.ply` when that folder is already on the phone and `status` is `ready` (`docs/architecture.md`). The library imports a packed ready zip (Library **+** → **导入训练结果**). The collection viewer shelf
already lists a capture that contains `splat/vNNN/splat.ply` (`viewer/README.md`).
Pack that folder for AirDrop with `pack_ready_capture_zip.py` (after [List captures](#list-captures)).

## List captures

`list_captures.py` is the inventory in front of pack. It scans one level of child
directories under the captures parent. The default parent is `~/Splatty/captures`,
the same path `unpack_capture_zip.py` writes. Pass another directory to scan that
instead. Zip files under `~/Splatty/exports/` are not listed.

```bash
python3 Mac/train/list_captures.py [parent] [--status ready] [--packable] [--json] [--require-any]
```

Default output is a TSV table with this header:

`name`, `status`, `splatVersion`, `captureMode`, `hasCanonicalPly`, `packable`, `path`, `error`

`splatVersion` and `captureMode` are empty when `meta.json` does not have them.
`hasCanonicalPly` is `yes` when `splat/<splatVersion>/splat.ply` is a non-empty
regular file: the same path `finalize_train_output.py` writes and
`pack_ready_capture_zip.py` requires. `path` is absolute. `--json` prints a JSON
array of objects with those fields (`hasCanonicalPly` and `packable` are booleans;
missing values are `null`).

A folder whose `meta.json` is missing or is not JSON becomes an error row (`error`
set, `status` empty). The scan continues. Names starting with `.` are skipped.
Symlinks are not followed. Files sitting in the parent, including a zip, are not
rows. A capture nested inside another folder is not listed on its own.

`--status ready` keeps rows whose `status` is `ready`. `--packable` keeps rows that
meet the pack preconditions: `meta.json` is a JSON object, `status` is `ready`,
`splatVersion` is `vNNN`, the canonical `splat.ply` is a non-empty file, and
`captureMode` is not `cd_faces`. The two flags combine. `--packable` does not write
a zip.

Success exits 0, including when the filter leaves zero rows. `--require-any` exits
non-zero in that case. If the parent directory does not exist, the command exits
non-zero and prints `error:` plus the reason on stderr.

```bash
python3 Mac/train/test_list_captures.py
```

## Pack a ready capture

Run `list_captures.py --packable` first, then pack one of those paths.
`pack_ready_capture_zip.py` is the Mac → phone side of Transfer. It checks a
finalized capture and zips the preview files so you can AirDrop them to the phone.
The iPhone app imports that zip into the library. A capture folder already on the phone, with `status=ready` and the canonical ply, can be previewed in the app.

```bash
python3 Mac/train/pack_ready_capture_zip.py <capture> [output.zip | output_dir] [--include-raw]
```

`<capture>` is the directory finalize marked ready: `meta.json` parses, `status`
is `ready`, `splatVersion` is `vNNN`, and `splat/<splatVersion>/splat.ply` is a
non-empty file. `captureMode` `cd_faces` is rejected, same as training
(`docs/cd-capture.md`). The script does not modify `meta.json`.

Default output is `~/Splatty/exports/<capture-folder>.zip`. Pass a path ending in
`.zip` to choose the file. Pass any other path, including the capture's parent,
and the script writes `<capture-folder>.zip` in that directory. The parent
directory puts the zip next to the capture folder. An existing zip is left
untouched (`refusing to overwrite`). Success prints the absolute zip path and
nothing else. Failure exits non-zero and prints `error:` plus the reason on stderr.

The zip has one top folder, the capture directory's name:

- `meta.json`
- `cover.jpg`, when that file is present
- `splat/` in full: every regular file under it (`splat.ply`, `splat_raw.ply`,
  `splat.splat`, `model.ckpt`, `report.json`, `sparse/`, older `vNNN` folders, …)

Left out, so a multi-GB capture is not AirDropped by mistake:

- `raw/` (the stills), unless you pass `--include-raw`
- `depth/`, `sfm/`, `masks/`, `masks_rembg/`, `arkit/`, `transforms.json`, `faces/`

Dotfiles and `__MACOSX` are skipped. Symlinks are left out and are not followed.
Unmasked training can leave `splat/vNNN/train_images` links that point at `sfm/`;
those images stay on the Mac. The canonical `splat.ply` must be a real non-empty file.

`unpack_capture_zip.py` still expects `transforms.json` and `raw/` from a phone
Share .zip. Feed it that zip, not this ready zip.

```bash
python3 Mac/train/test_pack_ready_capture_zip.py
```

## Serve captures on the LAN

`serve_captures_http.py` is the optional LAN path in both directions when both machines are on a trusted network. It does not train and it does not advertise itself with Bonjour. AirDrop still works when you are not on that network. The phone can download a ready zip, and it can POST a Share zip that this process unpacks into the captures parent.

```bash
python3 Mac/train/serve_captures_http.py [parent] [--host ADDRESS] [--port PORT] [--bind-all]
```

`parent` defaults to `~/Splatty/captures`, the same directory `list_captures.py` reads. The default bind is **`127.0.0.1:8787`**, which only this Mac can open (the collection viewer already uses port 8765). Pass `--host` with this Mac's LAN address, for example `192.168.1.10`, and tell the phone that exact URL. `--port 0` asks the OS for a free port; the printed line is the URL to type.

`0.0.0.0` and `::` are refused. `--bind-all` is the explicit switch that listens on every IPv4 interface. It prints a warning on stderr: this server has **no authentication and no TLS**. Anyone who can reach the port can list and download ready captures, and can upload a Share zip into the captures folder. Use it only on a trusted LAN. The phone must use the Mac's LAN IP, not `0.0.0.0`. Do not forward the port to the public internet.

On success the process prints one stdout line, `listening on http://<host>:<port>/captures`, and serves until Ctrl-C (SIGINT) or SIGTERM, then exits 0. A missing parent, a refused wildcard bind, or a port that cannot be bound exits 1 and prints `error:` plus the reason on stderr. A bad flag (for example `--port no`) exits 2.

Endpoints:

- `GET /captures` — JSON array of the same objects as `list_captures.py --packable --json`, plus `download`. `download` is `/captures/<name>.zip` with the folder name percent-encoded. `processing`, `failed`, `cd_faces`, hidden directories, and symlinks are not in the list.
- `GET /captures/<name>.zip` — a ready zip from `pack_ready_capture_zip.pack` with `include_raw` left false. The zip holds `meta.json`, `cover.jpg` when present, and `splat/`. `raw/` is not included, and a query string cannot turn it on. A missing name is 404. A directory that fails the pack contract, including `cd_faces`, is 422 with a short `error:` text body. The capture directory is not modified.
- `POST /captures` — a Share .zip, unpacked with `unpack_capture_zip.unpack` at tolerance 0 into this captures parent. The body is raw (`Content-Type: application/zip`, `application/octet-stream`, or `application/x-zip-compressed`) or `multipart/form-data` with one file part named `file`, `zip`, `capture`, or `share` (or the first part that has a filename). Send `Content-Length`, or `Transfer-Encoding: chunked` and no `Content-Length`. Optional `Content-Disposition: attachment; filename="<capture>.zip"` names a flat zip (no wrapper folder). A name with `/`, `\`, `..`, or a leading dot is 400 and nothing is written. One wrapper folder is peeled and its name wins, same as the unpack script. Success is **201** `application/json`: `{"name":"<capture>","path":"/absolute/capture"}`. A non-zip, missing `transforms.json`, a frame-count mismatch, a path that escapes the capture, or an existing folder is **400** with `error:` text. `captureMode` or `capture_mode` `cd_faces`, when `meta.json` at the zip root or in that single wrapper says so, is **422**. The received file and the unpack temp directory are removed on failure, and an existing capture is not overwritten. The body must be at most 8 GiB (413, and a too-large `Content-Length` is not read). A query string cannot change the tolerance.

Stderr gets one short line per request (time, request line, status). Response bodies, zip bytes, and image files are not logged.

On the iPhone, Library **+** → **从局域网导入**, type `http://<lan-address>:<port>`, pick a row, and the app hands the zip to the same importer as **导入训练结果**. The list waits up to 20 seconds. A zip waits up to 3 minutes, because the Mac packs `splat/` before the first byte. To send a capture the other way, open the object page and tap **上传到局域网 Mac**, type the same root URL, and the app POSTs the Share zip. The upload waits up to 5 minutes. See `Apps/Splatty/README.md`.

```bash
python3 Mac/train/test_serve_captures_http.py
python3 Mac/train/test_upload_capture_http.py
```

## First pilot (2026-10-17, M4 Pro, 47 × 4032×3024, orbit, no masks)

| stage | time |
| --- | --- |
| features | 12.5 s |
| exhaustive matching | 27.2 s |
| mapping | 12.2 s |
| msplat 7000 it @ 1/4 res | 36.4 s |
| total | ~89 s |

47/47 registered, 6.7k points, reprojection 1.08 px. Held-out PSNR 16.1
(cluttered background, ~200° azimuth coverage); training views ~22–24 dB.

## Improvement round on pilot 1 (masked PSNR = held-out views, inside object mask, vs original photo)

| step | held-out masked PSNR (frames 1 / 9) | note |
| --- | --- | --- |
| v001 settings (full frame, 47 views, 1/4 res, 7k) | 21.96 / 19.56 | ghosted truck |
| + undistortion | 22.5 / 19.6 | small |
| + black-bg masks, all 47 views | 20.2 / 16.7 | worse: views disagree |
| rigid segment only (24 views, object-only SfM), masked | 23.5 / 24.5 | the big win |
| + 1/2 res, 15k | 23.8 / 25.0 | +0.4 dB, 228 s |
| + densify 1e-4 | 23.8 / 25.0 | 2.5x splats, no gain |
| cleanup (hull + opacity + huge) | ±0.0 | −2.2k splats; SOR/cluster filters cost 4–10 dB, not used |

Root cause: during capture the truck was turned by hand and its ladder moved
(frames 16–25 and 41–47), so no single rigid model fits all photos. Keep the object
still and unchanged relative to its texture, or use the turntable flow with masks.

End-to-end check of this script on pilot 1 (`--drop-inconsistent --eval`, masks supplied):
42/47 registered on object pixels, 13 views auto-flagged (7, 16, 18–24, 36, 42–44) and dropped,
29 training views, held-out full-frame PSNR 20.4 -> 29.5 dB after the drop; total 349 s
(COLMAP 81 s, two 15k trainings ~170 s each).
