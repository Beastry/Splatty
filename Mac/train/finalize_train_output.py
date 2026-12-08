#!/usr/bin/env python3
"""Point a capture at splat/vNNN/splat.ply and rewrite meta.json status.

The train script already writes the preview ply in that folder. This module is
the status contract around that file: processing at start, ready when the ply
is in place, failed when training exits non-zero or the ply is missing.
cd_faces captures are rejected and their meta.json is not modified.

Version folders are v001, v002, … v999. The next folder is one higher than the
highest existing splat/vNNN directory (v001 when none exist). meta.splatVersion
is that folder name. A failed retrain does not delete older folders and does
not change splatVersion.

  finalize_train_output.py begin <capture>
  finalize_train_output.py success <capture> [--ply PATH] [--version vNNN] [--move]
  finalize_train_output.py fail <capture> [--reason TEXT]
  finalize_train_output.py finish <capture> --exit-code N [--ply PATH] [--version vNNN] [--move]

No msplat, COLMAP, or GPU. Reasons are printed by the caller; they are not
stored in meta.json.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

CD_FACES_MESSAGE = (
    "captureMode cd_faces is a jewel-case photo set (faces/*.jpg + model.glb). "
    "COLMAP and 3DGS training are not run for CDs. See docs/cd-capture.md."
)
_VERSION_RE = re.compile(r"v(\d{3})\Z")
STATUS_PROCESSING = "processing"
STATUS_READY = "ready"
STATUS_FAILED = "failed"


class FinalizeError(Exception):
    """The capture was not updated, unless finish_after_train caught a missing ply."""


class MissingPlyError(FinalizeError):
    """A ready result needs a non-empty splat/vNNN/splat.ply."""


@dataclass(frozen=True)
class FinishResult:
    status: str
    ply: Path | None = None
    splat_version: str | None = None
    reason: str | None = None


def parse_version(name: str) -> int:
    """Return the integer in a vNNN folder name (v001 → 1)."""
    match = _VERSION_RE.fullmatch(name)
    if match is None:
        raise FinalizeError(
            f"splat version must be vNNN with 3 digits (for example v001), got {name!r}"
        )
    return int(match.group(1))


def is_cd_faces(meta: dict) -> bool:
    mode = meta.get("captureMode") or meta.get("capture_mode")
    return mode == "cd_faces"


def require_trainable(capture: Path) -> dict:
    """Load meta.json and reject cd_faces. Do not write."""
    capture = _resolve_capture(capture)
    meta = _load_meta(capture)
    _reject_cd_faces(meta)
    return meta


def begin_training(capture: Path) -> dict:
    """Set status to processing. Reject cd_faces without writing."""
    capture = _resolve_capture(capture)
    meta = _load_meta(capture)
    _reject_cd_faces(meta)
    meta["status"] = STATUS_PROCESSING
    _write_meta(capture, meta)
    return meta


def finalize_success(
    capture: Path,
    *,
    ply: Path | None = None,
    version: str | None = None,
    move: bool = False,
) -> Path:
    """Ensure splat/<version>/splat.ply and set status=ready plus splatVersion.

    A ply already at that canonical path is kept. Any other ply is copied
    (or moved) into the next vNNN folder, or into --version when that is set.
    Raises MissingPlyError when the ply is missing or empty, before status
    becomes ready. Other FinalizeError cases also leave status unchanged.
    """
    capture = _resolve_capture(capture)
    meta = _load_meta(capture)
    _reject_cd_faces(meta)
    if version is not None:
        parse_version(version)

    if ply is None:
        if version is not None:
            dest = _version_ply(capture, version)
            if not _nonempty_file(dest):
                raise MissingPlyError(f"missing ply: {dest}")
        else:
            dest = latest_canonical_ply(capture)
            if dest is None:
                raise MissingPlyError(
                    f"missing ply under {capture / 'splat'}/vNNN/splat.ply"
                )
        written = dest
    else:
        src = Path(ply).expanduser()
        if not _nonempty_file(src):
            raise MissingPlyError(f"missing ply: {src}")
        canonical = _canonical_version(capture, src)
        if version is None:
            version = canonical if canonical is not None else next_version_name(capture / "splat")
        written = _version_ply(capture, version)
        _place_ply(capture, src.resolve(), written, move=move)

    version = written.parent.name
    parse_version(version)
    meta["status"] = STATUS_READY
    meta["splatVersion"] = version
    _write_meta(capture, meta)
    return written.resolve()


def finalize_failure(capture: Path, *, reason: str | None = None) -> dict:
    """Set status to failed. Do not change splatVersion or pretend the asset is ready.

    `reason` is not written into meta.json (callers print it). cd_faces raises
    and is not modified.
    """
    if reason is not None and not isinstance(reason, str):
        raise FinalizeError("failure reason must be a string")
    capture = _resolve_capture(capture)
    meta = _load_meta(capture)
    _reject_cd_faces(meta)
    meta["status"] = STATUS_FAILED
    _write_meta(capture, meta)
    return meta


def finish_after_train(
    capture: Path,
    exit_code: int,
    *,
    ply: Path | None = None,
    version: str | None = None,
    move: bool = False,
    reason: str | None = None,
) -> FinishResult:
    """Apply the train-exit contract.

    Non-zero exit, or a zero exit whose ply is missing or empty → status failed.
    Zero exit with a non-empty ply → status ready and splatVersion vNNN.
    cd_faces and unreadable meta.json raise FinalizeError and are not rewritten.
    A bad version name raises FinalizeError and does not set ready or failed.
    A ply that cannot be published (symlink, path escape) sets status failed.
    """
    capture = _resolve_capture(capture)
    meta = _load_meta(capture)
    _reject_cd_faces(meta)
    if exit_code != 0:
        why = reason or f"train exit {exit_code}"
        return _mark_failed(capture, meta, why)
    if version is not None:
        parse_version(version)
    try:
        dest = finalize_success(capture, ply=ply, version=version, move=move)
    except FinalizeError as exc:
        return _mark_failed(capture, meta, str(exc))
    return FinishResult(status=STATUS_READY, ply=dest, splat_version=dest.parent.name)


def _mark_failed(capture: Path, meta: dict, why: str) -> FinishResult:
    finalize_failure(capture, reason=why)
    kept = meta.get("splatVersion")
    return FinishResult(
        status=STATUS_FAILED,
        splat_version=kept if isinstance(kept, str) else None,
        reason=why,
    )


def latest_canonical_ply(capture: Path) -> Path | None:
    """Highest splat/vNNN/splat.ply that exists and is non-empty, or None."""
    root = _resolve_capture(capture) / "splat"
    best: tuple[int, Path] | None = None
    if not root.is_dir():
        return None
    for child in root.iterdir():
        if not child.is_dir() or child.is_symlink():
            continue
        try:
            number = parse_version(child.name)
        except FinalizeError:
            continue
        ply = child / "splat.ply"
        if ply.is_symlink() or not _nonempty_file(ply):
            continue
        if best is None or number > best[0]:
            best = (number, ply)
    return None if best is None else best[1]


def next_version_name(splat_root: Path) -> str:
    """v001 when nothing is named vNNN, otherwise one past the highest, through v999.

    A file or directory counts, matching colmap_then_msplat.py's ``vNNN`` glob.
    """
    highest = 0
    if splat_root.is_dir():
        for child in splat_root.iterdir():
            try:
                number = parse_version(child.name)
            except FinalizeError:
                continue
            if number > highest:
                highest = number
    if highest >= 999:
        raise FinalizeError("splat versions stop at v999")
    return f"v{highest + 1:03d}"


def _resolve_capture(capture: Path) -> Path:
    path = Path(capture).expanduser()
    if not path.exists():
        raise FinalizeError(f"capture directory not found: {path}")
    if not path.is_dir():
        raise FinalizeError(f"capture path is not a directory: {path}")
    return path.resolve()


def _load_meta(capture: Path) -> dict:
    path = capture / "meta.json"
    if not path.is_file():
        raise FinalizeError(f"missing meta.json in {capture}")
    try:
        with path.open(encoding="utf-8") as handle:
            meta = json.load(handle)
    except OSError as exc:
        raise FinalizeError(f"cannot read meta.json: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise FinalizeError(f"meta.json is not valid JSON: {exc}") from exc
    if not isinstance(meta, dict):
        raise FinalizeError("meta.json must be a JSON object")
    return meta


def _reject_cd_faces(meta: dict) -> None:
    if is_cd_faces(meta):
        raise FinalizeError(CD_FACES_MESSAGE)


def _write_meta(capture: Path, meta: dict) -> None:
    path = capture / "meta.json"
    tmp = capture / ".meta.json.tmp"
    if tmp.is_symlink() or tmp.exists():
        tmp.unlink()
    try:
        tmp.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.is_symlink() or tmp.exists():
            tmp.unlink()


def _nonempty_file(path: Path) -> bool:
    try:
        return path.is_file() and not path.is_symlink() and path.stat().st_size > 0
    except OSError:
        return False


def _canonical_version(capture: Path, ply: Path) -> str | None:
    """If ply is capture/splat/vNNN/splat.ply, return that vNNN name."""
    try:
        relative = ply.resolve().relative_to(capture.resolve())
    except (OSError, ValueError):
        return None
    parts = relative.parts
    if len(parts) != 3 or parts[0] != "splat" or parts[2] != "splat.ply":
        return None
    try:
        parse_version(parts[1])
    except FinalizeError:
        return None
    return parts[1]


def _version_ply(capture: Path, version: str) -> Path:
    parse_version(version)
    splat_root = capture / "splat"
    version_dir = splat_root / version
    dest = version_dir / "splat.ply"
    for path in (splat_root, version_dir, dest):
        if path.is_symlink():
            raise FinalizeError(f"refusing to follow symlink: {path}")
    return dest


def _inside(capture: Path, path: Path) -> bool:
    root = capture.resolve()
    try:
        resolved = path.resolve()
    except OSError:
        return False
    return resolved == root or root in resolved.parents


def _place_ply(capture: Path, src: Path, dest: Path, *, move: bool) -> None:
    if not _nonempty_file(src):
        raise MissingPlyError(f"missing ply: {src}")
    # Reject splat/ or vNNN symlinks before mkdir can follow them.
    _version_ply(capture, dest.parent.name)
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise FinalizeError(f"cannot create {dest.parent}: {exc}") from exc
    if not _inside(capture, dest):
        raise FinalizeError(f"path escapes the capture directory: {dest}")
    if dest.exists() and not dest.is_file():
        raise FinalizeError(f"splat.ply path is not a file: {dest}")
    if src.resolve() == dest.resolve():
        return
    if move:
        shutil.move(src, dest)
    else:
        tmp = dest.parent / ".splat.ply.tmp"
        if tmp.is_symlink() or tmp.exists():
            tmp.unlink()
        try:
            shutil.copyfile(src, tmp)
            os.replace(tmp, dest)
        finally:
            if tmp.is_symlink() or tmp.exists():
                tmp.unlink()
    if not _nonempty_file(dest):
        raise MissingPlyError(f"missing ply: {dest}")


def _die(exc: FinalizeError) -> "None":
    text = str(exc)
    if text == CD_FACES_MESSAGE:
        sys.exit(text)
    sys.exit(f"error: {text}")


def _cmd_begin(args: argparse.Namespace) -> None:
    try:
        begin_training(args.capture)
    except FinalizeError as exc:
        _die(exc)
    print(STATUS_PROCESSING)


def _cmd_success(args: argparse.Namespace) -> None:
    try:
        result = finish_after_train(
            args.capture,
            0,
            ply=args.ply,
            version=args.version,
            move=args.move,
        )
    except FinalizeError as exc:
        _die(exc)
    if result.status != STATUS_READY or result.ply is None:
        print(f"error: {result.reason or 'missing ply'}", file=sys.stderr)
        raise SystemExit(1)
    print(result.ply)


def _cmd_fail(args: argparse.Namespace) -> None:
    try:
        finalize_failure(args.capture, reason=args.reason)
    except FinalizeError as exc:
        _die(exc)
    if args.reason:
        print(f"train failed: {args.reason}", file=sys.stderr)
    print(STATUS_FAILED)


def _cmd_finish(args: argparse.Namespace) -> None:
    try:
        result = finish_after_train(
            args.capture,
            args.exit_code,
            ply=args.ply,
            version=args.version,
            move=args.move,
            reason=args.reason,
        )
    except FinalizeError as exc:
        _die(exc)
    if result.status == STATUS_READY and result.ply is not None:
        print(f"{STATUS_READY} {result.ply}")
        return
    if result.reason:
        print(f"error: {result.reason}", file=sys.stderr)
    print(STATUS_FAILED)
    raise SystemExit(args.exit_code or 1)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)

    begin = sub.add_parser("begin", help="set meta.status to processing")
    begin.add_argument("capture", type=Path)
    begin.set_defaults(func=_cmd_begin)

    success = sub.add_parser("success", help="publish splat/vNNN/splat.ply and set status ready")
    success.add_argument("capture", type=Path)
    success.add_argument("--ply", type=Path, help="ply to publish; default: latest splat/vNNN/splat.ply")
    success.add_argument("--version", help="vNNN folder (default: the ply's folder, or the next vNNN)")
    success.add_argument("--move", action="store_true", help="move --ply instead of copying it")
    success.set_defaults(func=_cmd_success)

    fail = sub.add_parser("fail", help="set meta.status to failed")
    fail.add_argument("capture", type=Path)
    fail.add_argument("--reason", help="printed to stderr; not stored in meta.json")
    fail.set_defaults(func=_cmd_fail)

    finish = sub.add_parser("finish", help="ready on exit 0 with a ply, otherwise failed")
    finish.add_argument("capture", type=Path)
    finish.add_argument("--exit-code", type=int, required=True)
    finish.add_argument("--ply", type=Path)
    finish.add_argument("--version")
    finish.add_argument("--move", action="store_true")
    finish.add_argument("--reason")
    finish.set_defaults(func=_cmd_finish)
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
