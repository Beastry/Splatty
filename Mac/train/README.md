# Mac mini training

Target: home Mac mini (Apple Silicon). Poses come from COLMAP (via `pycolmap`),
training from [msplat](https://github.com/rayanht/msplat) (Apache-2.0).
ARKit poses are not used, so the same pipeline works for orbit captures and for
turntable captures (object rotates, phone still), where ARKit world poses are wrong.

## From an iPhone Share .zip

1. On the iPhone object page, tap **Share .zip** (system share sheet).
2. AirDrop the `.zip` to this Mac.
3. Unpack and check it (no msplat, no GPU):

   ```bash
   python3 Mac/train/unpack_capture_zip.py ~/Downloads/20261017_pikachu_k7m2qx.zip
   ```

   The capture is written under `~/Splatty/captures/` unless you pass another parent
   directory. One wrapper folder inside the zip is peeled, so the result is a single
   capture directory. Success prints that directory's absolute path. The script exits
   non-zero if `transforms.json` is missing or is not JSON, or if `frames` does not
   match the images sitting directly in `raw/` (`.jpg` / `.jpeg` / `.png` / `.heic` /
   `.heif`). Tolerance is **0** (exact). Dotfiles and `__MACOSX` are ignored.
4. Train with the printed path (setup below, once):

   ```bash
   Mac/train/colmap_then_msplat.sh /absolute/path/printed/above --remask --drop-inconsistent --eval
   ```

   `msplat-train <that-path> -n 7000` reads the same folder.

Check only, without a phone, GPU, or the training env (unpack: 2 tiny JPEGs plus failure cases; finalize: a fake `splat.ply` and `meta.json`):

```bash
python3 Mac/train/test_unpack_capture_zip.py
python3 Mac/train/test_finalize_train_output.py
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

iPhone MetalSplatter / RealityKit preview is a later issue. The collection viewer shelf
already lists a capture that contains `splat/vNNN/splat.ply` (`viewer/README.md`).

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
