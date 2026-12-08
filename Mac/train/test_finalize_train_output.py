#!/usr/bin/env python3
"""No-GPU checks for finalize_train_output.py and the train-script status hook.

Builds a fake capture directory (meta.json + fake splat.ply bytes). Does not
import msplat, COLMAP, Pillow, or numpy, and does not train.

  python3 Mac/train/test_finalize_train_output.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import finalize_train_output as fin

FAKE_PLY = (
    b"ply\nformat ascii 1.0\ncomment splatty-fixture\n"
    b"element vertex 0\nproperty float x\nend_header\n"
)
OTHER_PLY = b"ply\nformat ascii 1.0\ncomment other\nelement vertex 1\nproperty float x\nend_header\n0\n"

SCRIPT = Path(__file__).with_name("finalize_train_output.py")
TRAIN = Path(__file__).with_name("colmap_then_msplat.py")


def write_meta(capture: Path, **overrides: object) -> dict:
    meta: dict = {
        "schemaVersion": 2,
        "id": "k7m2qx",
        "folder": capture.name,
        "name": "皮卡丘",
        "category": "figure",
        "status": "captured",
        "splatVersion": None,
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


def read_meta(capture: Path) -> dict:
    with (capture / "meta.json").open(encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise AssertionError("meta.json is not an object")
    return data


def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        capture_output=True,
        text=True,
        check=False,
    )


def _run_train(args: list[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TRAIN), *args],
        capture_output=True,
        text=True,
        check=False,
    )


class FinalizeTrainOutputTest(unittest.TestCase):
    def test_copy_external_ply_publishes_v001_and_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "20261017_pikachu_k7m2qx"
            write_meta(capture)
            source = root / "elsewhere.ply"
            source.write_bytes(FAKE_PLY)
            dest = fin.finalize_success(capture, ply=source)
            self.assertEqual(dest, (capture / "splat" / "v001" / "splat.ply").resolve())
            self.assertEqual(dest.read_bytes(), FAKE_PLY)
            self.assertEqual(source.read_bytes(), FAKE_PLY)
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "ready")
            self.assertEqual(meta["splatVersion"], "v001")
            self.assertEqual(meta["name"], "皮卡丘")
            self.assertEqual(meta["notes"], "keep me")
            self.assertEqual(meta["schemaVersion"], 2)
            self.assertEqual(meta["captureMode"], "orbit")
            text = (capture / "meta.json").read_text(encoding="utf-8")
            self.assertIn('"name": "皮卡丘"', text)
            self.assertLess(text.index('"status"'), text.index('"notes"'))
            self.assertNotIn("\\u", text)

    def test_inplace_canonical_ply_does_not_bump_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture, status="processing")
            ply = capture / "splat" / "v001" / "splat.ply"
            ply.parent.mkdir(parents=True)
            ply.write_bytes(FAKE_PLY)
            sibling = ply.parent / "sparse" / "0" / "cameras.bin"
            sibling.parent.mkdir(parents=True)
            sibling.write_bytes(b"cameras")
            dest = fin.finalize_success(capture, ply=ply, version="v001", move=True)
            self.assertEqual(dest, ply.resolve())
            self.assertEqual(dest.read_bytes(), FAKE_PLY)
            self.assertTrue(dest.is_file())
            self.assertEqual(sibling.read_bytes(), b"cameras")
            self.assertFalse((capture / "splat" / "v002").exists())
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "ready")
            self.assertEqual(meta["splatVersion"], "v001")

    def test_next_version_keeps_older_ply(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, splatVersion="v001", status="ready")
            old = capture / "splat" / "v001" / "splat.ply"
            old.parent.mkdir(parents=True)
            old.write_bytes(FAKE_PLY)
            source = root / "new.ply"
            source.write_bytes(OTHER_PLY)
            dest = fin.finalize_success(capture, ply=source)
            self.assertEqual(dest.name, "splat.ply")
            self.assertEqual(dest.parent.name, "v002")
            self.assertEqual(dest.read_bytes(), OTHER_PLY)
            self.assertEqual(old.read_bytes(), FAKE_PLY)
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "ready")
            self.assertEqual(meta["splatVersion"], "v002")

    def test_latest_version_is_numeric_and_skips_empty(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture)
            low = capture / "splat" / "v009" / "splat.ply"
            low.parent.mkdir(parents=True)
            low.write_bytes(FAKE_PLY)
            high = capture / "splat" / "v010" / "splat.ply"
            high.parent.mkdir(parents=True)
            high.write_bytes(b"")
            result = fin.finish_after_train(capture, 0)
            self.assertEqual(result.status, "ready")
            self.assertEqual(result.splat_version, "v009")
            self.assertEqual(result.ply, low.resolve())
            self.assertEqual(read_meta(capture)["splatVersion"], "v009")

    def test_move_removes_source(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            source = root / "move-me.ply"
            source.write_bytes(FAKE_PLY)
            dest = fin.finalize_success(capture, ply=source, move=True)
            self.assertEqual(dest.read_bytes(), FAKE_PLY)
            self.assertFalse(source.exists())

    def test_nonzero_exit_sets_failed_and_keeps_splat_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture, status="processing", splatVersion="v001")
            ply = capture / "splat" / "v001" / "splat.ply"
            ply.parent.mkdir(parents=True)
            ply.write_bytes(FAKE_PLY)
            result = fin.finish_after_train(capture, 3, reason="colmap exploded")
            self.assertEqual(result.status, "failed")
            self.assertNotEqual(result.status, "ready")
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "failed")
            self.assertEqual(meta["splatVersion"], "v001")
            self.assertEqual(ply.read_bytes(), FAKE_PLY)
            self.assertNotIn("colmap exploded", (capture / "meta.json").read_text(encoding="utf-8"))
            self.assertFalse((capture / "splat" / "v002").exists())

    def test_missing_ply_on_success_sets_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture, status="processing")
            result = fin.finish_after_train(capture, 0)
            self.assertEqual(result.status, "failed")
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "failed")
            self.assertIsNone(meta["splatVersion"])
            self.assertFalse((capture / "splat").exists())

    def test_empty_ply_is_not_ready(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture, status="processing")
            ply = capture / "splat" / "v001" / "splat.ply"
            ply.parent.mkdir(parents=True)
            ply.write_bytes(b"")
            with self.assertRaises(fin.MissingPlyError):
                fin.finalize_success(capture, ply=ply)
            self.assertEqual(read_meta(capture)["status"], "processing")
            result = fin.finish_after_train(capture, 0, ply=ply, version="v001")
            self.assertEqual(result.status, "failed")
            self.assertEqual(read_meta(capture)["status"], "failed")

    def test_begin_sets_processing_without_touching_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture, splatVersion="v001")
            fin.begin_training(capture)
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "processing")
            self.assertEqual(meta["splatVersion"], "v001")
            self.assertEqual(meta["notes"], "keep me")

    def test_failure_from_captured_and_processing(self) -> None:
        for start in ("captured", "processing", "ready"):
            with self.subTest(start=start):
                with tempfile.TemporaryDirectory() as tmp:
                    capture = Path(tmp) / "cap"
                    write_meta(capture, status=start)
                    fin.finalize_failure(capture, reason="nope")
                    meta = read_meta(capture)
                    self.assertEqual(meta["status"], "failed")
                    self.assertNotEqual(meta["status"], "ready")

    def test_cd_faces_is_rejected_and_not_rewritten(self) -> None:
        for key in ("captureMode", "capture_mode"):
            with self.subTest(key=key):
                with tempfile.TemporaryDirectory() as tmp:
                    capture = Path(tmp) / "cd"
                    original = write_meta(capture, **{key: "cd_faces", "status": "captured"})
                    if key == "capture_mode":
                        del original["captureMode"]
                        (capture / "meta.json").write_text(
                            json.dumps(original, indent=2, ensure_ascii=False) + "\n",
                            encoding="utf-8",
                        )
                    before = (capture / "meta.json").read_bytes()
                    for call in (
                        lambda: fin.begin_training(capture),
                        lambda: fin.finalize_success(capture, ply=capture / "missing.ply"),
                        lambda: fin.finalize_failure(capture),
                        lambda: fin.finish_after_train(capture, 1),
                        lambda: fin.finish_after_train(capture, 0),
                    ):
                        with self.assertRaises(fin.FinalizeError) as caught:
                            call()
                        self.assertIn("cd_faces", str(caught.exception))
                        self.assertEqual((capture / "meta.json").read_bytes(), before)
                        self.assertFalse((capture / "splat").exists())

    def test_bad_version_does_not_change_status(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, status="captured")
            source = root / "x.ply"
            source.write_bytes(FAKE_PLY)
            before = (capture / "meta.json").read_bytes()
            outside = root / "escaped.ply"
            for version in ("v1", "v0001", "../v001", "v001/../../etc", "splat"):
                with self.subTest(version=version):
                    with self.assertRaises(fin.FinalizeError):
                        fin.finalize_success(capture, ply=source, version=version)
                    with self.assertRaises(fin.FinalizeError):
                        fin.finish_after_train(capture, 0, ply=source, version=version)
                    self.assertEqual((capture / "meta.json").read_bytes(), before)
                    self.assertFalse(outside.exists())
                    self.assertFalse((root / "v001").exists())

    def test_next_version_counts_a_vnnn_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            (capture / "splat").mkdir()
            (capture / "splat" / "v001").write_bytes(b"not-a-directory")
            source = root / "x.ply"
            source.write_bytes(FAKE_PLY)
            dest = fin.finalize_success(capture, ply=source)
            self.assertEqual(dest.parent.name, "v002")
            self.assertEqual(dest.read_bytes(), FAKE_PLY)
            self.assertEqual((capture / "splat" / "v001").read_bytes(), b"not-a-directory")

    def test_versions_stop_at_v999(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture)
            (capture / "splat" / "v999").mkdir(parents=True)
            with self.assertRaises(fin.FinalizeError) as caught:
                fin.next_version_name(capture / "splat")
            self.assertIn("v999", str(caught.exception))

    def test_invalid_meta_is_not_rewritten(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            capture.mkdir()
            path = capture / "meta.json"
            path.write_text("{not json\n", encoding="utf-8")
            before = path.read_bytes()
            with self.assertRaises(fin.FinalizeError) as caught:
                fin.begin_training(capture)
            self.assertIn("not valid JSON", str(caught.exception))
            self.assertEqual(path.read_bytes(), before)

    def test_meta_symlink_is_replaced_without_writing_the_target(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            outside = root / "outside.json"
            outside.write_text(
                json.dumps(
                    {"status": "captured", "captureMode": "orbit", "notes": "keep me", "name": "皮卡丘"}
                )
                + "\n",
                encoding="utf-8",
            )
            meta_path = capture / "meta.json"
            meta_path.unlink()
            meta_path.symlink_to(outside)
            # open() follows the symlink, so the linked JSON is what gets updated.
            # os.replace swaps the capture's directory entry and must not write the target.
            fin.begin_training(capture)
            self.assertFalse(meta_path.is_symlink())
            self.assertEqual(read_meta(capture)["status"], "processing")
            self.assertEqual(read_meta(capture)["notes"], "keep me")
            linked = json.loads(outside.read_text(encoding="utf-8"))
            self.assertEqual(linked["status"], "captured")
            self.assertEqual(linked["name"], "皮卡丘")

    def test_splat_symlink_is_refused(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, status="processing")
            outside = root / "outside"
            outside.mkdir()
            (capture / "splat").symlink_to(outside, target_is_directory=True)
            source = root / "x.ply"
            source.write_bytes(FAKE_PLY)
            before = (capture / "meta.json").read_bytes()
            result = fin.finish_after_train(capture, 0, ply=source)
            self.assertEqual(result.status, "failed")
            self.assertEqual(read_meta(capture)["status"], "failed")
            self.assertNotEqual(read_meta(capture)["status"], "ready")
            self.assertEqual(list(outside.iterdir()), [])
            self.assertNotEqual((capture / "meta.json").read_bytes(), before)

    def test_cli_success_fail_and_begin(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            source = root / "x.ply"
            source.write_bytes(FAKE_PLY)

            began = _run(["begin", str(capture)])
            self.assertEqual(began.returncode, 0, began.stderr)
            self.assertEqual(began.stdout, "processing\n")
            self.assertEqual(read_meta(capture)["status"], "processing")

            published = _run(["success", str(capture), "--ply", str(source)])
            self.assertEqual(published.returncode, 0, published.stderr)
            printed = Path(published.stdout.strip())
            self.assertEqual(published.stdout, str(printed) + "\n")
            self.assertEqual(printed, (capture / "splat" / "v001" / "splat.ply").resolve())
            self.assertEqual(printed.read_bytes(), FAKE_PLY)
            self.assertEqual(read_meta(capture)["status"], "ready")
            self.assertEqual(read_meta(capture)["splatVersion"], "v001")

            failed = _run(["fail", str(capture), "--reason", "disk full"])
            self.assertEqual(failed.returncode, 0, failed.stderr)
            self.assertEqual(failed.stdout, "failed\n")
            self.assertIn("disk full", failed.stderr)
            self.assertEqual(read_meta(capture)["status"], "failed")
            self.assertEqual(read_meta(capture)["splatVersion"], "v001")

    def test_cli_success_missing_ply_sets_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture, status="processing")
            result = _run(["success", str(capture)])
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(result.stdout, "")
            self.assertIn("missing ply", result.stderr)
            self.assertEqual(read_meta(capture)["status"], "failed")

    def test_cli_cd_faces_and_bad_version(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cd"
            write_meta(capture, captureMode="cd_faces", status="captured")
            before = (capture / "meta.json").read_bytes()
            for args in (
                ["begin", str(capture)],
                ["success", str(capture)],
                ["fail", str(capture)],
                ["finish", str(capture), "--exit-code", "0"],
            ):
                result = _run(args)
                self.assertNotEqual(result.returncode, 0, args)
                self.assertEqual(result.stdout, "")
                self.assertIn("cd_faces", result.stderr)
                self.assertEqual((capture / "meta.json").read_bytes(), before)

            orbit = root / "orbit"
            write_meta(orbit)
            source = root / "x.ply"
            source.write_bytes(FAKE_PLY)
            bad = _run(["success", str(orbit), "--ply", str(source), "--version", "nope"])
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("vNNN", bad.stderr)
            self.assertEqual(read_meta(orbit)["status"], "captured")
            self.assertFalse((orbit / "splat").exists())

    def test_cli_finish_exit_code(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture, status="processing", splatVersion="v001")
            ply = capture / "splat" / "v001" / "splat.ply"
            ply.parent.mkdir(parents=True)
            ply.write_bytes(FAKE_PLY)
            failed = _run(["finish", str(capture), "--exit-code", "7", "--ply", str(ply)])
            self.assertEqual(failed.returncode, 7)
            self.assertEqual(failed.stdout, "failed\n")
            self.assertIn("train exit 7", failed.stderr)
            self.assertEqual(read_meta(capture)["status"], "failed")
            self.assertEqual(read_meta(capture)["splatVersion"], "v001")

            write_meta(capture, status="processing")
            ply.write_bytes(FAKE_PLY)
            ok = _run(["finish", str(capture), "--exit-code", "0", "--ply", str(ply), "--version", "v001"])
            self.assertEqual(ok.returncode, 0, ok.stderr)
            self.assertTrue(ok.stdout.startswith("ready "))
            self.assertEqual(read_meta(capture)["status"], "ready")
            self.assertEqual(read_meta(capture)["splatVersion"], "v001")


class TrainScriptHookTest(unittest.TestCase):
    def test_cd_faces_exits_before_status_write(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cd"
            write_meta(capture, captureMode="cd_faces")
            before = (capture / "meta.json").read_bytes()
            result = _run_train([str(capture)])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("cd_faces", result.stderr)
            self.assertNotIn("ready", read_meta(capture)["status"])
            self.assertEqual(read_meta(capture)["status"], "captured")
            self.assertEqual((capture / "meta.json").read_bytes(), before)
            self.assertFalse((capture / "splat").exists())

    def test_missing_images_sets_failed(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture, captureMode="turntable")
            result = _run_train([str(capture), "--version", "v002"])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("no images", result.stderr)
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "failed")
            self.assertNotEqual(meta["status"], "ready")
            self.assertEqual(meta["name"], "皮卡丘")
            self.assertIsNone(meta["splatVersion"])
            self.assertFalse((capture / "splat" / "v002" / "splat.ply").exists())

    def test_bad_version_does_not_start(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture)
            before = (capture / "meta.json").read_bytes()
            result = _run_train([str(capture), "--version", "custom"])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("vNNN", result.stderr)
            self.assertEqual((capture / "meta.json").read_bytes(), before)

    def test_invalid_meta_does_not_train(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            capture.mkdir()
            (capture / "meta.json").write_text("{", encoding="utf-8")
            before = (capture / "meta.json").read_bytes()
            result = _run_train([str(capture)])
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("not valid JSON", result.stderr)
            self.assertEqual((capture / "meta.json").read_bytes(), before)

    def test_entrypoint_publishes_the_ply_main_recorded(self) -> None:
        import colmap_then_msplat as train

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            capture = root / "cap"
            write_meta(capture)
            pinned = capture / "splat" / "v001" / "splat.ply"
            newer = capture / "splat" / "v002" / "splat.ply"
            newer.parent.mkdir(parents=True)
            newer.write_bytes(OTHER_PLY)

            def fake_main() -> None:
                pinned.parent.mkdir(parents=True, exist_ok=True)
                pinned.write_bytes(FAKE_PLY)
                train.TRAIN_PLY = pinned

            original = train.main
            argv = sys.argv
            train.main = fake_main
            try:
                sys.argv = [str(TRAIN), str(capture), "--version", "v001"]
                train._entrypoint()
            finally:
                train.main = original
                sys.argv = argv
                train.TRAIN_PLY = None
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "ready")
            self.assertEqual(meta["splatVersion"], "v001")
            self.assertEqual(pinned.read_bytes(), FAKE_PLY)
            self.assertEqual(newer.read_bytes(), OTHER_PLY)

    def test_entrypoint_nonzero_does_not_mark_ready(self) -> None:
        import colmap_then_msplat as train

        with tempfile.TemporaryDirectory() as tmp:
            capture = Path(tmp) / "cap"
            write_meta(capture)
            ply = capture / "splat" / "v001" / "splat.ply"
            ply.parent.mkdir(parents=True)
            ply.write_bytes(FAKE_PLY)

            def fake_main() -> None:
                train.TRAIN_PLY = ply
                sys.exit("stopped before export")

            original = train.main
            argv = sys.argv
            train.main = fake_main
            try:
                sys.argv = [str(TRAIN), str(capture)]
                with self.assertRaises(SystemExit) as caught:
                    train._entrypoint()
            finally:
                train.main = original
                sys.argv = argv
                train.TRAIN_PLY = None
            self.assertIn("stopped before export", str(caught.exception))
            meta = read_meta(capture)
            self.assertEqual(meta["status"], "failed")
            self.assertNotEqual(meta["status"], "ready")
            self.assertIsNone(meta["splatVersion"])
            self.assertEqual(ply.read_bytes(), FAKE_PLY)


if __name__ == "__main__":
    unittest.main()
