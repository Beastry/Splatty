#!/usr/bin/env python3
"""No-GPU checks for pack_ready_capture_zip.py.

Builds a fake ready capture (meta.json + a few ply bytes, optional cover and
raw/) and checks success and failure. Does not need msplat, COLMAP, a phone,
or a GPU.

  python3 Mac/train/test_pack_ready_capture_zip.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import pack_ready_capture_zip as pack

FAKE_PLY = (
    b"ply\nformat ascii 1.0\ncomment splatty-fixture\n"
    b"element vertex 0\nproperty float x\nend_header\n"
)
OTHER_PLY = b"ply\nformat ascii 1.0\ncomment other\nelement vertex 1\nproperty float x\nend_header\n0\n"

SCRIPT = Path(__file__).with_name("pack_ready_capture_zip.py")


def write_meta(capture: Path, **overrides: object) -> dict:
    meta: dict = {
        "schemaVersion": 2,
        "id": "k7m2qx",
        "folder": capture.name,
        "name": "皮卡丘",
        "category": "figure",
        "status": "ready",
        "splatVersion": "v001",
        "notes": "keep me",
        "captureMode": "orbit",
    }
    meta.update(overrides)
    capture.mkdir(parents=True, exist_ok=True)
    (capture / "meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return meta


def write_ply(capture: Path, version: str = "v001", data: bytes = FAKE_PLY) -> Path:
    ply = capture / "splat" / version / "splat.ply"
    ply.parent.mkdir(parents=True, exist_ok=True)
    ply.write_bytes(data)
    return ply


def _run(
    args: list[str],
    *,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
        env=env,
    )


def _names(zip_path: Path) -> list[str]:
    with zipfile.ZipFile(zip_path) as zf:
        return sorted(zf.namelist())


def _read(zip_path: Path, name: str) -> bytes:
    with zipfile.ZipFile(zip_path) as zf:
        return zf.read(name)


class PackReadyCaptureZipTest(unittest.TestCase):
    def test_constants(self) -> None:
        self.assertEqual(pack.DEFAULT_EXPORT_DIR, Path("~/Splatty/exports"))
        self.assertIn("cd_faces", pack.CD_FACES_MESSAGE)
        self.assertIn("docs/cd-capture.md", pack.CD_FACES_MESSAGE)
        self.assertFalse(pack.CD_FACES_MESSAGE.startswith("error:"))

    def test_ready_dir_packs_meta_cover_and_splat_without_raw(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "20261017_pikachu_k7m2qx"
            write_meta(capture)
            write_ply(capture, "v001", FAKE_PLY)
            write_ply(capture, "v002", OTHER_PLY)
            (capture / "cover.jpg").write_bytes(b"cover-bytes")
            (capture / "transforms.json").write_bytes(b"{}")
            (capture / "raw").mkdir()
            (capture / "raw" / "frame_00001.jpg").write_bytes(b"RAW-STILLS")
            (capture / "depth").mkdir()
            (capture / "depth" / "frame_00001.png").write_bytes(b"DEPTH")
            (capture / "sfm" / "sparse").mkdir(parents=True)
            (capture / "sfm" / "database.db").write_bytes(b"SFM-DB")
            (capture / "masks").mkdir()
            (capture / "masks" / "frame.png").write_bytes(b"MASK")
            (capture / "arkit").mkdir()
            (capture / "arkit" / "points3D.ply").write_bytes(b"ARKIT")
            (capture / "splat" / "v001" / "report.json").write_bytes(b"{}")
            cameras = capture / "splat" / "v001" / "sparse" / "0" / "cameras.bin"
            cameras.parent.mkdir(parents=True)
            cameras.write_bytes(b"cameras")
            (capture / "splat" / "v001" / ".DS_Store").write_bytes(b"ds")
            macos = capture / "splat" / "__MACOSX"
            macos.mkdir()
            (macos / "._splat.ply").write_bytes(b"appledouble")
            outside = root / "outside.jpg"
            outside.write_bytes(b"not-in-zip")
            link_dir = capture / "splat" / "v001" / "train_images"
            link_dir.mkdir()
            (link_dir / "frame.jpg").symlink_to(outside)
            before = (capture / "meta.json").read_bytes()

            result = _run([capture.name, "ready.zip"], cwd=root)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            printed = result.stdout.strip()
            self.assertEqual(result.stdout, printed + "\n")
            zip_path = Path(printed)
            self.assertTrue(zip_path.is_absolute())
            self.assertEqual(zip_path, (root / "ready.zip").resolve())
            self.assertEqual((capture / "meta.json").read_bytes(), before)
            self.assertTrue((link_dir / "frame.jpg").is_symlink())
            self.assertEqual(outside.read_bytes(), b"not-in-zip")

            prefix = "20261017_pikachu_k7m2qx"
            self.assertEqual(
                _names(zip_path),
                [
                    f"{prefix}/cover.jpg",
                    f"{prefix}/meta.json",
                    f"{prefix}/splat/v001/report.json",
                    f"{prefix}/splat/v001/sparse/0/cameras.bin",
                    f"{prefix}/splat/v001/splat.ply",
                    f"{prefix}/splat/v002/splat.ply",
                ],
            )
            self.assertEqual(_read(zip_path, f"{prefix}/meta.json"), before)
            self.assertEqual(_read(zip_path, f"{prefix}/cover.jpg"), b"cover-bytes")
            self.assertEqual(_read(zip_path, f"{prefix}/splat/v001/splat.ply"), FAKE_PLY)
            self.assertEqual(_read(zip_path, f"{prefix}/splat/v002/splat.ply"), OTHER_PLY)
            self.assertEqual(_read(zip_path, f"{prefix}/splat/v001/sparse/0/cameras.bin"), b"cameras")
            blob = b"".join(_read(zip_path, name) for name in _names(zip_path))
            for banned in (b"RAW-STILLS", b"DEPTH", b"SFM-DB", b"MASK", b"ARKIT", b"not-in-zip", b"ds"):
                self.assertNotIn(banned, blob)

    def test_ready_without_cover_still_packs(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            write_ply(capture)
            dest = root / "out.zip"
            result = _run([str(capture), str(dest)])
            self.assertEqual(result.returncode, 0, result.stderr)
            names = _names(dest)
            self.assertEqual(names, ["cap/meta.json", "cap/splat/v001/splat.ply"])
            self.assertNotIn("cap/cover.jpg", names)

    def test_include_raw_packs_raw_and_still_skips_other_trees(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            write_ply(capture)
            (capture / "cover.jpg").write_bytes(b"cover")
            (capture / "raw" / "nested").mkdir(parents=True)
            (capture / "raw" / "frame_00001.jpg").write_bytes(b"RAW-STILLS")
            (capture / "raw" / "nested" / "extra.jpg").write_bytes(b"RAW-NESTED")
            (capture / "raw" / ".DS_Store").write_bytes(b"ds")
            (capture / "sfm").mkdir()
            (capture / "sfm" / "database.db").write_bytes(b"SFM-DB")
            (capture / "depth").mkdir()
            (capture / "depth" / "frame.png").write_bytes(b"DEPTH")
            (capture / "transforms.json").write_bytes(b"{}")
            dest = root / "with-raw.zip"
            skipped = _run([str(capture), str(dest)])
            self.assertEqual(skipped.returncode, 0, skipped.stderr)
            self.assertFalse(any("/raw/" in name for name in _names(dest)))

            dest.unlink()
            included = _run([str(capture), str(dest), "--include-raw"])
            self.assertEqual(included.returncode, 0, included.stderr)
            names = _names(dest)
            self.assertIn("cap/raw/frame_00001.jpg", names)
            self.assertIn("cap/raw/nested/extra.jpg", names)
            self.assertNotIn("cap/raw/.DS_Store", names)
            self.assertFalse(any(name.startswith("cap/sfm/") or "/depth/" in name for name in names))
            self.assertNotIn("cap/transforms.json", names)
            self.assertEqual(_read(dest, "cap/raw/frame_00001.jpg"), b"RAW-STILLS")
            self.assertEqual(_read(dest, "cap/splat/v001/splat.ply"), FAKE_PLY)

    def test_default_output_is_splatty_exports(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "20261017_pikachu_k7m2qx"
            write_meta(capture)
            write_ply(capture)
            home = root / "home"
            env = os.environ.copy()
            env["HOME"] = str(home)
            result = _run([str(capture)], env=env)
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = (home / "Splatty" / "exports" / "20261017_pikachu_k7m2qx.zip").resolve()
            self.assertEqual(result.stdout, str(expected) + "\n")
            self.assertTrue(expected.is_file())
            self.assertIn("20261017_pikachu_k7m2qx/splat/v001/splat.ply", _names(expected))

    def test_directory_output_writes_sibling_zip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parent = root / "captures"
            capture = parent / "20261017_pikachu_k7m2qx"
            write_meta(capture)
            write_ply(capture)
            result = _run([str(capture), str(parent)])
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = (parent / "20261017_pikachu_k7m2qx.zip").resolve()
            self.assertEqual(Path(result.stdout.strip()), expected)
            self.assertTrue(expected.is_file())
            self.assertFalse((capture / "20261017_pikachu_k7m2qx.zip").exists())

    def test_status_not_ready_fails(self) -> None:
        cases: list[tuple[str, dict[str, object]]] = [
            ("captured", {"status": "captured"}),
            ("processing", {"status": "processing"}),
            ("failed", {"status": "failed"}),
            ("missing", {}),
        ]
        for label, overrides in cases:
            with self.subTest(status=label):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    capture = root / "cap"
                    meta = write_meta(capture, **overrides)
                    if label == "missing":
                        del meta["status"]
                        (capture / "meta.json").write_text(
                            json.dumps(meta, indent=2) + "\n", encoding="utf-8"
                        )
                    write_ply(capture)
                    before = (capture / "meta.json").read_bytes()
                    dest = root / "out.zip"
                    result = _run([str(capture), str(dest)])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("error:", result.stderr)
                    self.assertIn("ready", result.stderr)
                    if label == "missing":
                        self.assertIn("missing", result.stderr)
                    else:
                        self.assertIn(label, result.stderr)
                    self.assertFalse(dest.exists())
                    self.assertEqual((capture / "meta.json").read_bytes(), before)
                    self.assertEqual((capture / "splat" / "v001" / "splat.ply").read_bytes(), FAKE_PLY)

    def test_missing_and_empty_ply_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, splatVersion="v002")
            write_ply(capture, "v001", FAKE_PLY)
            dest = root / "out.zip"
            missing = _run([str(capture), str(dest)])
            self.assertNotEqual(missing.returncode, 0)
            self.assertEqual(missing.stdout, "")
            self.assertIn("missing ply", missing.stderr)
            self.assertIn("splat/v002/splat.ply", missing.stderr)
            self.assertFalse(dest.exists())
            self.assertEqual((capture / "splat" / "v001" / "splat.ply").read_bytes(), FAKE_PLY)

            write_meta(capture, splatVersion="v001")
            empty = capture / "splat" / "v001" / "splat.ply"
            empty.write_bytes(b"")
            emptied = _run([str(capture), str(dest)])
            self.assertNotEqual(emptied.returncode, 0)
            self.assertEqual(emptied.stdout, "")
            self.assertIn("empty ply", emptied.stderr)
            self.assertFalse(dest.exists())

            empty.unlink()
            gone = _run([str(capture), str(dest)])
            self.assertNotEqual(gone.returncode, 0)
            self.assertIn("missing ply", gone.stderr)
            self.assertFalse(dest.exists())

    def test_cd_faces_fails_and_does_not_write(self) -> None:
        for key in ("captureMode", "capture_mode"):
            with self.subTest(key=key):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    capture = root / "cd"
                    meta = write_meta(capture, status="ready", **{key: "cd_faces"})
                    if key == "capture_mode":
                        del meta["captureMode"]
                        (capture / "meta.json").write_text(
                            json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8",
                        )
                    write_ply(capture)
                    (capture / "cover.jpg").write_bytes(b"cover")
                    before = (capture / "meta.json").read_bytes()
                    dest = root / "out.zip"
                    result = _run([str(capture), str(dest)])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("cd_faces", result.stderr)
                    self.assertIn("docs/cd-capture.md", result.stderr)
                    self.assertFalse(dest.exists())
                    self.assertEqual((capture / "meta.json").read_bytes(), before)
                    self.assertEqual((capture / "splat" / "v001" / "splat.ply").read_bytes(), FAKE_PLY)

    def test_bad_version_and_invalid_meta_fail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, splatVersion="v1")
            write_ply(capture)
            before = (capture / "meta.json").read_bytes()
            dest = root / "out.zip"
            bad = _run([str(capture), str(dest)])
            self.assertNotEqual(bad.returncode, 0)
            self.assertEqual(bad.stdout, "")
            self.assertIn("vNNN", bad.stderr)
            self.assertFalse(dest.exists())
            self.assertEqual((capture / "meta.json").read_bytes(), before)

            (capture / "meta.json").write_text("{not json\n", encoding="utf-8")
            invalid = _run([str(capture), str(dest)])
            self.assertNotEqual(invalid.returncode, 0)
            self.assertIn("not valid JSON", invalid.stderr)
            self.assertEqual((capture / "meta.json").read_text(encoding="utf-8"), "{not json\n")
            self.assertFalse(dest.exists())

            (capture / "meta.json").write_text("[]\n", encoding="utf-8")
            array = _run([str(capture), str(dest)])
            self.assertNotEqual(array.returncode, 0)
            self.assertIn("JSON object", array.stderr)
            self.assertFalse(dest.exists())

    def test_null_splat_version_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, splatVersion=None)
            write_ply(capture)
            result = _run([str(capture), str(root / "out.zip")])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("splatVersion", result.stderr)
            self.assertFalse((root / "out.zip").exists())

    def test_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            write_ply(capture)
            dest = root / "out.zip"
            first = _run([str(capture), str(dest)])
            self.assertEqual(first.returncode, 0, first.stderr)
            stamped = dest.read_bytes()
            second = _run([str(capture), str(dest)])
            self.assertNotEqual(second.returncode, 0)
            self.assertEqual(second.stdout, "")
            self.assertIn("refusing to overwrite", second.stderr)
            self.assertEqual(dest.read_bytes(), stamped)

    def test_symlink_ply_and_splat_root_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            outside = root / "outside"
            outside.mkdir()
            (outside / "splat.ply").write_bytes(FAKE_PLY)
            ply = capture / "splat" / "v001" / "splat.ply"
            ply.parent.mkdir(parents=True)
            ply.symlink_to(outside / "splat.ply")
            dest = root / "out.zip"
            linked = _run([str(capture), str(dest)])
            self.assertNotEqual(linked.returncode, 0)
            self.assertEqual(linked.stdout, "")
            self.assertIn("symlink", linked.stderr)
            self.assertFalse(dest.exists())
            self.assertEqual((outside / "splat.ply").read_bytes(), FAKE_PLY)

            ply.unlink()
            (capture / "splat" / "v001").rmdir()
            (capture / "splat").rmdir()
            (capture / "splat").symlink_to(outside, target_is_directory=True)
            rooted = _run([str(capture), str(dest)])
            self.assertNotEqual(rooted.returncode, 0)
            self.assertIn("symlink", rooted.stderr)
            self.assertFalse(dest.exists())
            self.assertEqual(list(outside.iterdir()), [outside / "splat.ply"])

    def test_refuses_zip_inside_capture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            write_ply(capture)
            dest = capture / "ready.zip"
            result = _run([str(capture), str(dest)])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("inside the capture directory", result.stderr)
            self.assertFalse(dest.exists())
            self.assertFalse(any(path.suffix == ".zip" for path in capture.rglob("*")))

    def test_v010_ply_is_the_one_that_must_exist(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, splatVersion="v010")
            write_ply(capture, "v010", OTHER_PLY)
            (capture / "splat" / "v001").mkdir(parents=True)
            dest = root / "out.zip"
            result = _run([str(capture), str(dest)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(_read(dest, "cap/splat/v010/splat.ply"), OTHER_PLY)
            self.assertNotIn("cap/splat/v001/splat.ply", _names(dest))

    def test_include_raw_missing_directory_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            write_ply(capture)
            dest = root / "out.zip"
            result = _run([str(capture), str(dest), "--include-raw"])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("raw/", result.stderr)
            self.assertFalse(dest.exists())

    def test_new_directory_output_without_zip_suffix(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            write_ply(capture)
            folder = root / "fresh-exports"
            result = _run([str(capture), str(folder)])
            self.assertEqual(result.returncode, 0, result.stderr)
            expected = (folder / "cap.zip").resolve()
            self.assertEqual(Path(result.stdout.strip()), expected)
            self.assertTrue(expected.is_file())


if __name__ == "__main__":
    unittest.main()
