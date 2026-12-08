#!/usr/bin/env python3
"""Pack a finalized Splatty capture into a zip for AirDrop back to the phone.

Usage:
  pack_ready_capture_zip.py <capture_dir> [output.zip|output_dir] [--include-raw]

output defaults to ~/Splatty/exports/<capture-folder>.zip. A path that ends in
.zip is the zip file. Any other path is a directory that will contain
<capture-folder>.zip (pass the capture's parent to put the zip next to it).

The capture must already be finalized: meta.json parses, status is ready,
splatVersion is vNNN, and splat/<splatVersion>/splat.ply is a non-empty file.
captureMode cd_faces is rejected and meta.json is not modified.

The zip has one top folder (the capture directory name) and contains:
  meta.json
  cover.jpg, when that file is present
  splat/ in full (every regular file under it)

raw/ is omitted unless --include-raw. depth/, sfm/, masks/, masks_rembg/,
arkit/, transforms.json, and faces/ are not packed. Dotfiles and __MACOSX are
skipped. Symlinks are not followed and are not stored (training may leave
train_images links that point at sfm/); the canonical splat.ply must be a real
file. An existing zip is left untouched.

Success prints the absolute zip path and nothing else. Failure exits non-zero
and prints error: plus the reason on stderr. MetalSplatter preview and in-app
import of this zip are a later issue.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
import zipfile
from pathlib import Path

from finalize_train_output import FinalizeError, is_cd_faces, parse_version

DEFAULT_EXPORT_DIR = Path("~/Splatty/exports")
CD_FACES_MESSAGE = (
    "captureMode cd_faces is a jewel-case photo set (faces/*.jpg + model.glb). "
    "Packing a ready zip is not run for CDs. See docs/cd-capture.md."
)


class PackError(Exception):
    """The capture was not packed. The capture directory is left unchanged."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("capture", type=Path, help="finalized capture directory (status ready)")
    parser.add_argument(
        "output",
        nargs="?",
        type=Path,
        default=None,
        help=(
            "zip file (name ends with .zip) or a directory that will contain "
            "<capture>.zip (default: ~/Splatty/exports/<capture>.zip)"
        ),
    )
    parser.add_argument(
        "--include-raw",
        action="store_true",
        help="also pack raw/ (omitted by default; stills can be multiple GB)",
    )
    return parser.parse_args(argv)


def pack(capture: Path, output: Path | None = None, *, include_raw: bool = False) -> Path:
    """Validate a ready capture and write the zip. Return its absolute path."""
    capture = _resolve_capture(capture)
    meta_path = capture / "meta.json"
    meta = _load_meta(capture)
    if is_cd_faces(meta):
        raise PackError(CD_FACES_MESSAGE)
    _require_ready(meta)
    version = _require_version(meta)
    ply = _require_ply(capture, version)
    cover = _optional_cover(capture)
    splat_files = _collect_files(capture, capture / "splat")
    if not any(path.resolve() == ply.resolve() for path in splat_files):
        raise PackError(f"missing ply: {ply}")
    raw_files = _require_raw_files(capture) if include_raw else []

    members = [(meta_path, _arc(capture, meta_path))]
    if cover is not None:
        members.append((cover, _arc(capture, cover)))
    for path in splat_files + raw_files:
        members.append((path, _arc(capture, path)))
    members.sort(key=lambda item: item[1])
    arcs = [arc for _, arc in members]
    if len(arcs) != len(set(arcs)):
        raise PackError("zip entries are not unique")

    dest = _output_zip_path(_capture_zip_name(capture), output)
    if _inside_capture(capture, dest):
        raise PackError(f"refusing to write the zip inside the capture directory: {dest}")
    _write_zip(dest, members)
    return dest.resolve()


def _resolve_capture(capture: Path) -> Path:
    path = Path(capture).expanduser()
    if not path.exists():
        raise PackError(f"capture directory not found: {path}")
    if not path.is_dir():
        raise PackError(f"capture path is not a directory: {path}")
    return path.resolve()


def _capture_zip_name(capture: Path) -> str:
    name = capture.name
    if name in ("", ".", "..") or name.startswith(".") or "/" in name or "\\" in name:
        raise PackError(f"refusing capture directory name {name!r}")
    return name


def _load_meta(capture: Path) -> dict:
    path = capture / "meta.json"
    if path.is_symlink():
        raise PackError(f"refusing to follow symlink: {path}")
    if not path.exists():
        raise PackError(f"missing meta.json in {capture}")
    if not path.is_file():
        raise PackError(f"meta.json is not a file: {path}")
    try:
        with path.open(encoding="utf-8") as handle:
            meta = json.load(handle)
    except OSError as exc:
        raise PackError(f"cannot read meta.json: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise PackError(f"meta.json is not valid JSON: {exc}") from exc
    if not isinstance(meta, dict):
        raise PackError("meta.json must be a JSON object")
    return meta


def _require_ready(meta: dict) -> None:
    if "status" not in meta:
        raise PackError("meta.json status is missing, expected 'ready'")
    if meta["status"] != "ready":
        raise PackError(f"meta.json status is {meta['status']!r}, expected 'ready'")


def _require_version(meta: dict) -> str:
    version = meta.get("splatVersion")
    if not isinstance(version, str):
        raise PackError(
            "meta.json splatVersion must be vNNN with 3 digits (for example v001) "
            f"when status is ready, got {version!r}"
        )
    try:
        parse_version(version)
    except FinalizeError as exc:
        raise PackError(str(exc)) from exc
    return version


def _reject_symlink(path: Path) -> None:
    if path.is_symlink():
        raise PackError(f"refusing to follow symlink: {path}")


def _require_ply(capture: Path, version: str) -> Path:
    splat_root = capture / "splat"
    version_dir = splat_root / version
    ply = version_dir / "splat.ply"
    _reject_symlink(splat_root)
    _reject_symlink(version_dir)
    _reject_symlink(ply)
    if not ply.is_file():
        raise PackError(f"missing ply: {ply}")
    try:
        size = ply.stat().st_size
    except OSError as exc:
        raise PackError(f"cannot read ply: {ply} ({exc})") from exc
    if size <= 0:
        raise PackError(f"empty ply: {ply}")
    _ensure_inside(capture, ply)
    return ply


def _optional_cover(capture: Path) -> Path | None:
    cover = capture / "cover.jpg"
    if cover.is_symlink():
        raise PackError(f"refusing to follow symlink: {cover}")
    if not cover.exists():
        return None
    if not cover.is_file():
        raise PackError(f"cover.jpg is not a file: {cover}")
    try:
        size = cover.stat().st_size
    except OSError as exc:
        raise PackError(f"cannot read cover.jpg: {exc}") from exc
    if size <= 0:
        raise PackError(f"cover.jpg is empty: {cover}")
    _ensure_inside(capture, cover)
    return cover


def _require_raw_files(capture: Path) -> list[Path]:
    raw = capture / "raw"
    _reject_symlink(raw)
    if not raw.is_dir():
        raise PackError(f"missing raw/ directory: {raw}")
    files = _collect_files(capture, raw)
    if not files:
        raise PackError(f"raw/ contains no files to pack: {raw}")
    return files


def _ignored_name(name: str) -> bool:
    return name == "__MACOSX" or name.startswith(".")


def _collect_files(capture: Path, root: Path) -> list[Path]:
    """Regular files under root.

    Dotfiles and __MACOSX are skipped. Symlinks are skipped and not followed,
    so a train_images link into sfm/ is not packed and cannot escape the capture.
    """
    _reject_symlink(root)
    if not root.is_dir():
        raise PackError(f"missing directory: {root}")
    files: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        current = Path(dirpath)
        kept: list[str] = []
        for dirname in dirnames:
            if _ignored_name(dirname) or (current / dirname).is_symlink():
                continue
            kept.append(dirname)
        dirnames[:] = kept
        for filename in filenames:
            if _ignored_name(filename):
                continue
            path = current / filename
            if path.is_symlink():
                continue
            if not path.is_file():
                raise PackError(f"refusing to pack special file: {path}")
            _ensure_inside(capture, path)
            files.append(path)
    return files


def _ensure_inside(capture: Path, path: Path) -> None:
    root = capture.resolve()
    try:
        resolved = path.resolve()
    except OSError as exc:
        raise PackError(f"cannot read {path}: {exc}") from exc
    if resolved != root and root not in resolved.parents:
        raise PackError(f"path escapes the capture directory: {path}")


def _arc(capture: Path, path: Path) -> str:
    rel = path.relative_to(capture)
    if not rel.parts or any(part in ("", ".", "..") for part in rel.parts):
        raise PackError(f"path escapes the capture directory: {path}")
    return f"{capture.name}/{rel.as_posix()}"


def _inside_capture(capture: Path, path: Path) -> bool:
    root = capture.resolve()
    resolved = path.resolve()
    return resolved == root or root in resolved.parents


def _output_zip_path(capture_name: str, output: Path | None) -> Path:
    filename = f"{capture_name}.zip"
    if output is None:
        return DEFAULT_EXPORT_DIR.expanduser() / filename
    output = Path(output).expanduser()
    as_dir = (output.exists() and output.is_dir()) or (
        not output.exists() and not output.is_symlink() and output.suffix.lower() != ".zip"
    )
    if as_dir:
        return output / filename
    return output


def _write_zip(dest: Path, members: list[tuple[Path, str]]) -> None:
    if dest.is_symlink() or dest.exists():
        raise PackError(f"refusing to overwrite: {dest}")
    try:
        dest.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise PackError(f"cannot create {dest.parent}: {exc}") from exc
    if not dest.parent.is_dir():
        raise PackError(f"output parent is not a directory: {dest.parent}")
    fd, tmp_name = tempfile.mkstemp(prefix=".pack-", suffix=".zip.tmp", dir=dest.parent)
    os.close(fd)
    tmp = Path(tmp_name)
    try:
        try:
            with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED, allowZip64=True) as zf:
                for path, arc in members:
                    zf.write(path, arcname=arc)
            if dest.is_symlink() or dest.exists():
                raise PackError(f"refusing to overwrite: {dest}")
            os.replace(tmp, dest)
        except PackError:
            raise
        except OSError as exc:
            raise PackError(f"cannot write zip: {exc}") from exc
    finally:
        if tmp.exists():
            tmp.unlink()


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        dest = pack(args.capture, args.output, include_raw=args.include_raw)
    except PackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
    print(str(dest))


if __name__ == "__main__":
    main()
