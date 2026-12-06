# CD capture（光盘封面）

Collection（收集） adds a second kind of keepstake next to the turntable 3DGS flow: a jewel case photographed as flat faces. The phone does **not** run COLMAP and does **not** train a Gaussian splat for these. Slim cases and paper sleeves use the same box in v1.

## What the user does

On the object screen, 拍摄方式 → **光盘封面**. Category **CD 光盘** selects this mode for a new object.

1. **正面** — case front inside the rectangle. Spine on the left of the frame.
2. **背面** — flip the case around the vertical axis. The spine ends up on the right of the frame.
3. **书脊** — stand the case up and fit the spine to the thin guide. The front cover is on the right of the frame. Move closer so the thin edge can focus.
4. **碟面（可选）** — take the disc out and fit the label to the circle. Skipping this is a finished capture.

A line stays on screen: 避开塑料反光。拍书脊时靠近一点，让细边对上焦。

After front, back, and spine, a soft banner says **可以导出了**. The disc never blocks that banner or the share sheet. 导出 writes the folder and opens the zip share. 跳过碟面 does the same once the three faces exist.

Each saved photo is straightened on device when a rectangle of about the right aspect is found (`CIDetector` + `CIPerspectiveCorrection`). If the plastic edge is not found — common for the thin spine — the guide rectangle is resampled instead. The capture log records which path was used (`rectangle` or `guide`).

## On disk

Same folder name as everything else: `Documents/Splatty/YYYYMMDD_<slug>_<shortid>/`.

```text
20261201_ok-computer_cd4k2m/
  meta.json                 schemaVersion 3, captureMode "cd_faces", category "cd"
  cover.jpg                 front face, about 480 px wide
  capture_log.json
  faces/front.jpg           142×125 mm at 8 px/mm → 1136×1000
  faces/back.jpg
  faces/spine.jpg           10×125 mm → 80×1000
  faces/disc.jpg            optional, 120 mm circle → 960×960
  model.glb                 jewel-case mesh, JPEG textures embedded
```

There is no `raw/`, no `transforms.json`, and no `splat/`. `Mac/train/colmap_then_msplat.py` exits if `captureMode` is `cd_faces`.

`meta.json` keeps the existing camelCase keys. The mode value is `cd_faces`:

```json
{
  "schemaVersion": 3,
  "captureMode": "cd_faces",
  "category": "cd",
  "counts": { "images": 3, "depth": 0 },
  "posesValid": false,
  "cd": {
    "template": "jewel_case",
    "widthMM": 142,
    "heightMM": 125,
    "depthMM": 10,
    "present": { "front": true, "back": true, "spine": true, "disc": false },
    "files": {
      "front": "faces/front.jpg",
      "back": "faces/back.jpg",
      "spine": "faces/spine.jpg"
    },
    "canExport": true
  }
}
```

`canExport` is true when front, back, and spine exist. `disc: false` does not change it.

## model.glb

glTF 2.0 binary, metres, Y-up. The box is 0.142 × 0.125 × 0.010, centred on the origin.

| Face | Direction | Texture |
|---|---|---|
| Front | +Z | `faces/front.jpg` |
| Back | −Z | `faces/back.jpg`, spine on the right of that photo |
| Spine | −X | `faces/spine.jpg`, front cover on the right of that photo |
| Other edges | | plain plastic |
| Disc | node `disc`, only if `faces/disc.jpg` exists | inside the case |

The interactive open/close animation is the web viewer's job. The glTF is the portable mesh.

## Viewer

`viewer/` is a static page plus a stdlib Python server. It indexes a capture root:

- `captureMode: cd_faces` → rack, spines facing out. Click pulls the case out, click again opens front / back / optional disc, 放回架子 puts it back.
- `splat/v*/splat.ply` → glass shelf. Click opens a gaussian-splats-3d inspect view (MIT, loaded from a CDN with three.js; the rack itself does not need the network).

```bash
python3 viewer/serve.py
# http://127.0.0.1:8765  — fixture rack and shelf
python3 viewer/serve.py --root ~/SplattyCaptures
python3 viewer/smoke.py
```

Fixtures live in `viewer/fixtures/captures/` (two jewel cases, one without a disc, plus a figure and a brick splat). `viewer/make_fixtures.py` rebuilds them and needs Pillow.

## Out of scope

Booklets, obi strips, multi-disc boxes, and audio ripping. One mesh for standard, slim, and paper-sleeve cases.

## Tests

`CDCaptureTests` in SplattyCore covers the template size, the export rule (disc never required), `meta.json`, guide aspect, homography, outward-facing box normals, and the glTF container.

```bash
cd Apps/Splatty/SplattyCore && swift test
```
