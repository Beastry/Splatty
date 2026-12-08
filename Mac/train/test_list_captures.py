#!/usr/bin/env python3
"""No-GPU checks for list_captures.py.

Builds a temp captures parent with one ready folder, one failed folder, one
bad meta.json, and one cd_faces folder. Checks the inventory and the
--packable filter. Does not need msplat, COLMAP, a phone, or a GPU.

  python3 Mac/train/test_list_captures.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import list_captures as listing
import pack_ready_capture_zip as pack
import unpack_capture_zip as unpack

FAKE_PLY = (
    b"ply\nformat ascii 1.0\ncomment splatty-fixture\n"
    b"element vertex 0\nproperty float x\nend_header\n"
)
SCRIPT = Path(__file__).with_name("list_captures.py")


def write_meta(capture: Path, **overrides: object) -> dict:
    meta: dict = {
        "schemaVersion": 2,
        "id": "k7m2qx",
        "folder": capture.name,
        "name": "皮卡丘",
        "category": "figure",
        "status": "ready",
        "splatVersion": "v001",
        "captureMode": "turntable",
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


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def build_fixture(root: Path) -> dict[str, Path]:
    """Four required captures, plus a ready cd_faces trap and a processing folder.

    The trap has status ready and a ply, which is still not packable.
    """
    ready = root / "ready_figure"
    write_meta(ready, status="ready", splatVersion="v001", captureMode="turntable")
    write_ply(ready)

    failed = root / "failed_figure"
    write_meta(
        failed,
        status="failed",
        splatVersion=None,
        captureMode="orbit",
    )
    # JSON null is not a version string. Drop the key so the row stays empty.
    failed_meta = json.loads((failed / "meta.json").read_text(encoding="utf-8"))
    failed_meta.pop("splatVersion", None)
    (failed / "meta.json").write_text(
        json.dumps(failed_meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    bad = root / "bad_meta"
    bad.mkdir()
    (bad / "meta.json").write_text("{not json\n", encoding="utf-8")

    cd = root / "cd_album"
    write_meta(
        cd,
        status="captured",
        captureMode="cd_faces",
        category="cd",
        schemaVersion=3,
        splatVersion=None,
    )
    cd_meta = json.loads((cd / "meta.json").read_text(encoding="utf-8"))
    cd_meta.pop("splatVersion", None)
    (cd / "meta.json").write_text(
        json.dumps(cd_meta, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    trap = root / "cd_marked_ready"
    write_meta(trap, status="ready", splatVersion="v001", captureMode="cd_faces", category="cd")
    write_ply(trap)

    processing = root / "processing_figure"
    write_meta(processing, status="processing", splatVersion="v001", captureMode="orbit")
    write_ply(processing)

    (root / "not-a-capture.zip").write_bytes(b"PK")
    hidden = root / ".hidden_capture"
    write_meta(hidden, status="ready")
    write_ply(hidden)

    nested = root / "holder" / "inner_ready"
    write_meta(nested, status="ready", splatVersion="v001")
    write_ply(nested)

    return {
        "ready": ready,
        "failed": failed,
        "bad": bad,
        "cd": cd,
        "trap": trap,
        "processing": processing,
    }


class ListCapturesTest(unittest.TestCase):
    def test_default_parent_matches_unpack(self) -> None:
        self.assertEqual(listing.DEFAULT_CAPTURES_PARENT, Path("~/Splatty/captures"))
        self.assertEqual(listing.DEFAULT_CAPTURES_PARENT, unpack.DEFAULT_OUTPUT_PARENT)

    def test_lists_ready_failed_bad_meta_and_cd_faces(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            paths = build_fixture(root)
            before = {name: (path / "meta.json").read_bytes() for name, path in paths.items()}

            rows = listing.list_captures(root)
            by_name = {row.name: row for row in rows}

            self.assertEqual(
                [row.name for row in rows],
                [
                    "bad_meta",
                    "cd_album",
                    "cd_marked_ready",
                    "failed_figure",
                    "holder",
                    "processing_figure",
                    "ready_figure",
                ],
            )
            self.assertNotIn(".hidden_capture", by_name)
            self.assertNotIn("inner_ready", by_name)
            self.assertNotIn("not-a-capture.zip", by_name)

            ready = by_name["ready_figure"]
            self.assertEqual(ready.status, "ready")
            self.assertEqual(ready.splat_version, "v001")
            self.assertEqual(ready.capture_mode, "turntable")
            self.assertTrue(ready.has_canonical_ply)
            self.assertTrue(ready.packable)
            self.assertIsNone(ready.error)
            self.assertEqual(ready.path, str(paths["ready"].resolve()))
            self.assertTrue(Path(ready.path).is_absolute())

            failed = by_name["failed_figure"]
            self.assertEqual(failed.status, "failed")
            self.assertIsNone(failed.splat_version)
            self.assertEqual(failed.capture_mode, "orbit")
            self.assertFalse(failed.has_canonical_ply)
            self.assertFalse(failed.packable)
            self.assertIsNone(failed.error)

            bad = by_name["bad_meta"]
            self.assertIsNone(bad.status)
            self.assertIsNone(bad.splat_version)
            self.assertIsNone(bad.capture_mode)
            self.assertFalse(bad.has_canonical_ply)
            self.assertFalse(bad.packable)
            self.assertIsNotNone(bad.error)
            self.assertIn("not valid JSON", bad.error or "")
            self.assertTrue(Path(bad.path).is_absolute())

            cd = by_name["cd_album"]
            self.assertEqual(cd.status, "captured")
            self.assertEqual(cd.capture_mode, "cd_faces")
            self.assertIsNone(cd.splat_version)
            self.assertFalse(cd.packable)

            trap = by_name["cd_marked_ready"]
            self.assertEqual(trap.status, "ready")
            self.assertEqual(trap.capture_mode, "cd_faces")
            self.assertTrue(trap.has_canonical_ply)
            self.assertFalse(trap.packable)

            processing = by_name["processing_figure"]
            self.assertEqual(processing.status, "processing")
            self.assertTrue(processing.has_canonical_ply)
            self.assertFalse(processing.packable)

            holder = by_name["holder"]
            self.assertIsNone(holder.status)
            self.assertIn("missing meta.json", holder.error or "")
            self.assertFalse(holder.packable)

            for name, path in paths.items():
                self.assertEqual((path / "meta.json").read_bytes(), before[name])

            packable = listing.filter_rows(rows, packable=True)
            self.assertEqual([row.name for row in packable], ["ready_figure"])

    def test_packable_flag_matches_pack_for_each_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_fixture(root)
            rows = listing.list_captures(root)
            self.assertTrue(any(row.packable for row in rows))
            for row in rows:
                dest = root / f"{row.name}-out.zip"
                if row.packable:
                    packed = pack.pack(Path(row.path), dest)
                    self.assertTrue(packed.is_file(), row.name)
                else:
                    with self.assertRaises(pack.PackError, msg=row.name):
                        pack.pack(Path(row.path), dest)
                    self.assertFalse(dest.exists(), row.name)

    def test_cli_packable_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_fixture(root)

            listed = _run([str(root)])
            self.assertEqual(listed.returncode, 0, listed.stderr)
            self.assertEqual(listed.stderr, "")
            lines = listed.stdout.splitlines()
            self.assertEqual(lines[0].split("\t"), list(listing.TSV_COLUMNS))
            body = [line.split("\t") for line in lines[1:]]
            self.assertEqual(len(body), 7)
            ready_line = next(line for line in body if line[0] == "ready_figure")
            self.assertEqual(
                ready_line,
                [
                    "ready_figure",
                    "ready",
                    "v001",
                    "turntable",
                    "yes",
                    "yes",
                    str((root / "ready_figure").resolve()),
                    "",
                ],
            )
            bad_line = next(line for line in body if line[0] == "bad_meta")
            self.assertEqual(bad_line[1], "")
            self.assertEqual(bad_line[4], "no")
            self.assertEqual(bad_line[5], "no")
            self.assertIn("not valid JSON", bad_line[7])

            packed = _run([str(root), "--packable"])
            self.assertEqual(packed.returncode, 0, packed.stderr)
            packed_rows = [line.split("\t") for line in packed.stdout.splitlines()[1:]]
            self.assertEqual([line[0] for line in packed_rows], ["ready_figure"])

            as_json = _run([str(root), "--packable", "--json"])
            self.assertEqual(as_json.returncode, 0, as_json.stderr)
            payload = json.loads(as_json.stdout)
            self.assertEqual(len(payload), 1)
            self.assertEqual(payload[0]["name"], "ready_figure")
            self.assertEqual(payload[0]["status"], "ready")
            self.assertEqual(payload[0]["splatVersion"], "v001")
            self.assertEqual(payload[0]["captureMode"], "turntable")
            self.assertIs(payload[0]["hasCanonicalPly"], True)
            self.assertIs(payload[0]["packable"], True)
            self.assertEqual(payload[0]["path"], str((root / "ready_figure").resolve()))
            self.assertIsNone(payload[0]["error"])

            ready_only = _run([str(root), "--status", "ready", "--json"])
            self.assertEqual(ready_only.returncode, 0, ready_only.stderr)
            ready_names = [row["name"] for row in json.loads(ready_only.stdout)]
            self.assertEqual(ready_names, ["cd_marked_ready", "ready_figure"])

            both = _run([str(root), "--status", "ready", "--packable", "--json"])
            self.assertEqual(both.returncode, 0, both.stderr)
            self.assertEqual([row["name"] for row in json.loads(both.stdout)], ["ready_figure"])

    def test_zero_rows_exit_zero_unless_require_any(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            build_fixture(root)
            empty = _run([str(root), "--status", "not-a-status", "--json"])
            self.assertEqual(empty.returncode, 0, empty.stderr)
            self.assertEqual(empty.stderr, "")
            self.assertEqual(json.loads(empty.stdout), [])

            required = _run([str(root), "--status", "not-a-status", "--json", "--require-any"])
            self.assertNotEqual(required.returncode, 0)
            self.assertEqual(json.loads(required.stdout), [])
            self.assertIn("no captures matched", required.stderr)

            vacant = _run([str(root / "does-not-exist-yet")])
            self.assertNotEqual(vacant.returncode, 0)
            self.assertEqual(vacant.stdout, "")
            self.assertIn("captures directory not found", vacant.stderr)

    def test_missing_parent_and_file_parent(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "nope"
            result = _run([str(missing)])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertTrue(result.stderr.startswith("error:"), result.stderr)
            self.assertIn("captures directory not found", result.stderr)
            self.assertIn(str(missing), result.stderr)

            parent_file = root / "file"
            parent_file.write_text("nope", encoding="utf-8")
            as_file = _run([str(parent_file)])
            self.assertNotEqual(as_file.returncode, 0)
            self.assertEqual(as_file.stdout, "")
            self.assertIn("not a directory", as_file.stderr)

            with self.assertRaises(listing.ListError):
                listing.list_captures(missing)

    def test_empty_directory_is_success(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            result = _run([tmp, "--json"])
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(json.loads(result.stdout), [])
            required = _run([tmp, "--require-any"])
            self.assertNotEqual(required.returncode, 0)
            self.assertIn("no captures matched", required.stderr)

    def test_missing_meta_empty_ply_and_symlink_ply_are_not_packable(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            missing = root / "no_meta"
            missing.mkdir()
            empty = root / "empty_ply"
            write_meta(empty, status="ready", splatVersion="v001")
            write_ply(empty, data=b"")
            linked = root / "link_ply"
            write_meta(linked, status="ready", splatVersion="v001")
            ply = write_ply(linked)
            outside = root / "outside.ply"
            outside.write_bytes(FAKE_PLY)
            ply.unlink()
            ply.symlink_to(outside)
            bad_version = root / "bad_version"
            write_meta(bad_version, status="ready", splatVersion="v1")
            write_ply(bad_version, version="v001")
            snake = root / "snake_cd"
            write_meta(snake, status="ready", splatVersion="v001", captureMode="orbit")
            meta = json.loads((snake / "meta.json").read_text(encoding="utf-8"))
            del meta["captureMode"]
            meta["capture_mode"] = "cd_faces"
            (snake / "meta.json").write_text(
                json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8",
            )
            write_ply(snake)

            rows = {row.name: row for row in listing.list_captures(root)}
            self.assertIn("missing meta.json", rows["no_meta"].error or "")
            self.assertFalse(rows["no_meta"].packable)
            self.assertFalse(rows["empty_ply"].has_canonical_ply)
            self.assertFalse(rows["empty_ply"].packable)
            self.assertFalse(rows["link_ply"].has_canonical_ply)
            self.assertFalse(rows["link_ply"].packable)
            self.assertEqual(rows["bad_version"].splat_version, "v1")
            self.assertFalse(rows["bad_version"].has_canonical_ply)
            self.assertFalse(rows["bad_version"].packable)
            self.assertEqual(rows["snake_cd"].capture_mode, "cd_faces")
            self.assertTrue(rows["snake_cd"].has_canonical_ply)
            self.assertFalse(rows["snake_cd"].packable)

            meta_link = root / "meta_link"
            meta_link.mkdir()
            (meta_link / "meta.json").symlink_to(outside)
            linked_meta = {row.name: row for row in listing.list_captures(root)}["meta_link"]
            self.assertIn("symlink", linked_meta.error or "")
            self.assertFalse(linked_meta.packable)

    def test_bad_json_does_not_abort_the_scan(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "broken").mkdir()
            (root / "broken" / "meta.json").write_text("[]", encoding="utf-8")
            (root / "also").mkdir()
            (root / "also" / "meta.json").write_bytes(b"\xff")
            rows = listing.list_captures(root)
            self.assertEqual([row.name for row in rows], ["also", "broken"])
            self.assertTrue(all(row.error for row in rows))
            self.assertIn("JSON object", rows[1].error or "")


if __name__ == "__main__":
    unittest.main()
