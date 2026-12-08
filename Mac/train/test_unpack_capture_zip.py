#!/usr/bin/env python3
"""No-GPU check for unpack_capture_zip.py.

Builds a tiny capture zip in a temp directory (2 JPEGs + transforms.json +
meta.json), plus broken zips, and checks success and failure. Does not need
msplat, COLMAP, a phone, or a GPU.

  python3 Mac/train/test_unpack_capture_zip.py
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import unpack_capture_zip as unpack

# 2x2 baseline JPEG (ends with EOI). The unpacker checks the extension and that the file exists.
TINY_JPEG = base64.b64decode(
    "/9j/4AAQSkZJRgABAgAAAQABAAD//gAQTGF2YzYwLjMxLjEwMgD/2wBDAAgUFBcUFxsbGxsbGyAeICEhISAgICAhISEkJCQqKiokJCQhISQkKCgqKi4vLisrKisvLzIyMjw8OTlGRkhWVmf/xABLAAEBAAAAAAAAAAAAAAAAAAAACAEBAAAAAAAAAAAAAAAAAAAAABABAAAAAAAAAAAAAAAAAAAAABEBAAAAAAAAAAAAAAAAAAAAAP/AABEIAAIAAgMBIgACEQADEQD/2gAMAwEAAhEDEQA/AJ/AB//Z"
)

SCRIPT = Path(__file__).with_name("unpack_capture_zip.py")


def _transforms(paths: list[str]) -> bytes:
    doc = {
        "camera_model": "OPENCV",
        "frames": [
            {
                "file_path": rel,
                "transform_matrix": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
            }
            for rel in paths
        ],
        "splatty_format": 1,
    }
    return json.dumps(doc).encode()


def _meta() -> bytes:
    return json.dumps(
        {"schemaVersion": 1, "id": "ab12cd", "folder": "20261017_demo_ab12cd", "status": "captured"}
    ).encode()


def _minimal_members(frame_paths: list[str] | None = None) -> dict[str, bytes]:
    paths = frame_paths or ["raw/frame_00001.jpg", "raw/frame_00002.jpg"]
    members = {"transforms.json": _transforms(paths), "meta.json": _meta()}
    for rel in ("raw/frame_00001.jpg", "raw/frame_00002.jpg"):
        members[rel] = TINY_JPEG
    return members


def write_zip(path: Path, members: dict[str, bytes]) -> None:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class UnpackCaptureZipTest(unittest.TestCase):
    def test_constants(self) -> None:
        self.assertEqual(unpack.DEFAULT_OUTPUT_PARENT, Path("~/Splatty/captures"))
        self.assertEqual(unpack.DEFAULT_TOLERANCE, 0)
        self.assertIn("训练环境见 Mac/train/README", unpack.TRAINING_HINT)
        self.assertTrue(TINY_JPEG.startswith(b"\xff\xd8") and TINY_JPEG.endswith(b"\xff\xd9"))

    def test_flat_zip_prints_absolute_path(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "20261017_demo_ab12cd.zip"
            write_zip(zip_path, _minimal_members())
            parent = root / "out"
            result = _run([str(zip_path), str(parent)])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stderr, "")
            printed = result.stdout.strip()
            self.assertEqual(result.stdout, printed + "\n")
            capture = Path(printed)
            self.assertTrue(capture.is_absolute())
            self.assertEqual(capture, (parent / "20261017_demo_ab12cd").resolve())
            self.assertTrue((capture / "transforms.json").is_file())
            self.assertTrue((capture / "meta.json").is_file())
            self.assertTrue((capture / "raw" / "frame_00001.jpg").is_file())
            self.assertTrue((capture / "raw" / "frame_00002.jpg").is_file())
            self.assertFalse((capture / "20261017_demo_ab12cd").exists())
            with (capture / "transforms.json").open(encoding="utf-8") as fh:
                doc = json.load(fh)
            self.assertEqual(len(doc["frames"]), 2)

    def test_one_wrapper_folder_is_peeled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "from-airdrop.zip"
            members = {f"20261017_demo_ab12cd/{name}": data for name, data in _minimal_members().items()}
            members["__MACOSX/._junk"] = b"junk"
            members["20261017_demo_ab12cd/.DS_Store"] = b"ds"
            write_zip(zip_path, members)
            parent = root / "out"
            result = _run([str(zip_path), str(parent)])
            self.assertEqual(result.returncode, 0, result.stderr)
            capture = Path(result.stdout.strip())
            self.assertEqual(capture.name, "20261017_demo_ab12cd")
            self.assertTrue((capture / "raw" / "frame_00002.jpg").is_file())
            self.assertFalse((capture / "20261017_demo_ab12cd").exists())
            self.assertFalse((capture / ".DS_Store").exists())

    def test_missing_transforms_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "no-transforms.zip"
            write_zip(zip_path, {"meta.json": _meta(), "raw/frame_00001.jpg": TINY_JPEG})
            parent = root / "out"
            result = _run([str(zip_path), str(parent)])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("transforms.json", result.stderr)
            self.assertIn("训练环境见 Mac/train/README", result.stderr)
            self.assertEqual(list(parent.iterdir()) if parent.exists() else [], [])

    def test_missing_meta_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "no-meta.zip"
            members = _minimal_members()
            del members["meta.json"]
            write_zip(zip_path, members)
            result = _run([str(zip_path), str(root / "out")])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("missing meta.json", result.stderr)

    def test_frame_count_mismatch_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "mismatch.zip"
            paths = [f"raw/frame_{i:05d}.jpg" for i in range(1, 6)]
            members = _minimal_members(paths)
            write_zip(zip_path, members)
            parent = root / "out"
            result = _run([str(zip_path), str(parent)])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("frame count 5 != raw image count 2 (tolerance 0)", result.stderr)
            self.assertFalse(any(p.name == "mismatch" for p in parent.iterdir()))

    def test_invalid_transforms_json_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "bad-json.zip"
            members = _minimal_members()
            members["transforms.json"] = b"{not json"
            write_zip(zip_path, members)
            result = _run([str(zip_path), str(root / "out")])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not valid JSON", result.stderr)

    def test_double_wrapper_is_not_peeled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "double.zip"
            members = {
                f"outer/inner/{name}": data for name, data in _minimal_members().items()
            }
            write_zip(zip_path, members)
            result = _run([str(zip_path), str(root / "out")])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("more than one folder", result.stderr)

    def test_zip_slip_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "slip.zip"
            members = _minimal_members()
            members["../escaped.txt"] = b"nope"
            write_zip(zip_path, members)
            outside = root / "escaped.txt"
            result = _run([str(zip_path), str(root / "out")])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("escapes", result.stderr)
            self.assertFalse(outside.exists())
            self.assertFalse((root.parent / "escaped.txt").exists())

    def test_missing_referenced_file_fails_when_counts_match(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "renamed.zip"
            members = _minimal_members(["raw/frame_00001.jpg", "raw/frame_00999.jpg"])
            write_zip(zip_path, members)
            result = _run([str(zip_path), str(root / "out")])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("missing files", result.stderr)
            self.assertIn("raw/frame_00999.jpg", result.stderr)

    def test_tolerance_allows_extra_raw_image(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "extra.zip"
            members = _minimal_members(["raw/frame_00001.jpg"])
            members["raw/frame_00002.jpg"] = TINY_JPEG
            write_zip(zip_path, members)
            parent = root / "out"
            strict = _run([str(zip_path), str(parent)])
            self.assertNotEqual(strict.returncode, 0)
            self.assertIn("tolerance 0", strict.stderr)
            allowed = _run([str(zip_path), str(parent), "--tolerance", "1"])
            self.assertEqual(allowed.returncode, 0, allowed.stderr)
            self.assertTrue((Path(allowed.stdout.strip()) / "raw" / "frame_00002.jpg").is_file())

    def test_refuses_to_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            zip_path = root / "20261017_demo_ab12cd.zip"
            write_zip(zip_path, _minimal_members())
            parent = root / "out"
            first = _run([str(zip_path), str(parent)])
            self.assertEqual(first.returncode, 0, first.stderr)
            marker = Path(first.stdout.strip()) / "raw" / "frame_00001.jpg"
            marker.write_bytes(b"keep-me")
            second = _run([str(zip_path), str(parent)])
            self.assertNotEqual(second.returncode, 0)
            self.assertIn("refusing to overwrite", second.stderr)
            self.assertEqual(marker.read_bytes(), b"keep-me")

    def test_cd_faces_is_rejected_and_not_written(self) -> None:
        for key in ("captureMode", "capture_mode"):
            with self.subTest(key=key):
                with tempfile.TemporaryDirectory() as tmp:
                    root = Path(tmp)
                    meta = json.loads(_meta())
                    meta[key] = "cd_faces"
                    if key != "captureMode":
                        meta.pop("captureMode", None)
                    bare = root / "faces-only.zip"
                    write_zip(
                        bare,
                        {
                            "meta.json": json.dumps(meta).encode(),
                            "faces/front.jpg": TINY_JPEG,
                        },
                    )
                    parent = root / "out"
                    result = _run([str(bare), str(parent)])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("cd_faces", result.stderr)
                    self.assertIn("docs/cd-capture.md", result.stderr)
                    self.assertEqual(list(parent.iterdir()) if parent.exists() else [], [])

                    members = _minimal_members()
                    members["meta.json"] = json.dumps(meta).encode()
                    members["faces/front.jpg"] = TINY_JPEG
                    wrapped = {
                        f"cd_album/{name}": data for name, data in members.items()
                    }
                    zip_path = root / "with-transforms.zip"
                    write_zip(zip_path, wrapped)
                    again = _run([str(zip_path), str(parent)])
                    self.assertNotEqual(again.returncode, 0)
                    self.assertIn("cd_faces", again.stderr)
                    self.assertFalse((parent / "cd_album").exists())
                    self.assertFalse(
                        any(path.name.startswith(".unpack-") for path in parent.iterdir())
                    )


if __name__ == "__main__":
    unittest.main()
