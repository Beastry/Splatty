# Collection viewer（收集）

Local rack for CD face captures and a shelf for Gaussian splats. Python standard library only. The page is static; `serve.py` indexes a capture root and serves it.

```bash
python3 viewer/serve.py
# http://127.0.0.1:8765
python3 viewer/serve.py --root ~/SplattyCaptures --port 8765
python3 viewer/smoke.py
```

With no `--root`, the server uses `viewer/fixtures/captures/`:

| Folder | What you should see |
|---|---|
| `20261201_ok-computer_cd4k2m` | Spine on the rack. Click to pull out, click again to open front, back, and the disc. |
| `20261201_kid-a_ps7k2a` | Same box, no disc photo. Opening it says the disc was optional. |
| `20261102_pikachu_p1kach` | Figure on the shelf. Click to inspect the `.ply`. |
| `20261120_lego-bike_lg0b1k` | Brick on the shelf. |

CD folders are `captureMode: cd_faces` (`faces/*.jpg`, `model.glb`). Shelf folders contain `splat/v*/splat.ply`. See `docs/cd-capture.md`.

The iPhone app previews that same `splat/<splatVersion>/splat.ply` with MetalSplatter when `meta.json` says `ready`. This page still loads gaussian-splats-3d in the browser. The two viewers do not share code, and the phone preview does not train or upload.

The rack is HTML. Inspect loads [three.js](https://github.com/mrdoob/three.js) (MIT) and [@mkkellogg/gaussian-splats-3d](https://github.com/mkkellogg/GaussianSplats3D) (MIT) from a CDN, so that view needs a network. Both licenses are compatible with GPL-3.0-only; they are not vendored.

`make_fixtures.py` rebuilds the sample images, glTF, and splats. It needs Pillow. The generated files are already in the repo, so running the viewer does not.
