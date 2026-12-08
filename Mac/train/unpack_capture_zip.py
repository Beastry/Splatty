#!/usr/bin/env python3
"""Unpack an AirDrop / downloaded Splatty capture zip and check it.

Usage:
  unpack_capture_zip.py <capture.zip> [output_parent]

output_parent defaults to ~/Splatty/captures. The zip root must be a capture
directory (meta.json, transforms.json, raw/) or that directory inside exactly
one wrapper folder — the wrapper is peeled. On success the absolute capture
path is printed to stdout and nothing else, so training scripts can capture it.

Checks (failure → non-zero exit, reason on stderr):
  - transforms.json and meta.json parse with json.load
  - raw/ contains at least one image directly inside it
  - abs(len(frames) - raw image count) <= tolerance (default 0, exact)
  - every frames[].file_path exists inside the capture directory
  - captureMode or capture_mode cd_faces in meta.json at the zip root, or in
    the single wrapper folder, is refused (jewel-case photos are not trained)

Images counted in raw/: .jpg .jpeg .png .heic .heif (case-insensitive).
Names starting with "." (including .DS_Store and AppleDouble ._* ) and
__MACOSX entries are ignored. This script does not install msplat or COLMAP.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import stat
import sys
import tempfile
import zipfile
from pathlib import Path

DEFAULT_OUTPUT_PARENT = Path("~/Splatty/captures")
DEFAULT_TOLERANCE = 0
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".heic", ".heif"}
# A real capture is tens or hundreds of megabytes. Cap zip-bombs well above that.
MAX_UNCOMPRESSED_BYTES = 64 * 1024**3
MAX_MEMBERS = 100_000
TRAINING_HINT = (
    "训练环境见 Mac/train/README.md。本脚本只解压并校验 zip，不会下载或安装 msplat/COLMAP。"
)
CD_FACES_MESSAGE = (
    "captureMode cd_faces is a jewel-case photo set (faces/*.jpg + model.glb). "
    "COLMAP and 3DGS training are not run for CDs. See docs/cd-capture.md."
)


class UnpackError(Exception):
    """The zip could not be unpacked into a valid capture directory."""


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("zip", type=Path, help="AirDrop or downloaded capture .zip")
    p.add_argument(
        "output_parent",
        nargs="?",
        type=Path,
        default=DEFAULT_OUTPUT_PARENT,
        help="directory that will contain the capture folder (default: ~/Splatty/captures)",
    )
    p.add_argument(
        "--tolerance",
        type=int,
        default=DEFAULT_TOLERANCE,
        help="allowed |frame count - raw image count| (default: 0, exact match)",
    )
    return p.parse_args(argv)


def _ignored_part(part: str) -> bool:
    return part == "__MACOSX" or part.startswith(".")


def _safe_parts(filename: str) -> list[str]:
    name = filename.replace("\\", "/")
    if name.startswith("/") or (len(name) >= 2 and name[1] == ":"):
        raise UnpackError(f"zip entry has an absolute path: {filename}")
    parts = [p for p in name.split("/") if p not in ("", ".")]
    if any(p == ".." for p in parts):
        raise UnpackError(f"zip entry escapes the output directory: {filename}")
    return parts


def extract_zip(zip_path: Path, dest: Path) -> None:
    try:
        zf = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile as exc:
        raise UnpackError(f"not a zip file: {zip_path} ({exc})") from exc
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            raise UnpackError(f"zip has too many entries ({len(infos)} > {MAX_MEMBERS})")
        total = 0
        for info in infos:
            parts = _safe_parts(info.filename)
            if not parts or any(_ignored_part(p) for p in parts):
                continue
            mode = (info.external_attr >> 16) & 0xFFFF
            if stat.S_ISLNK(mode):
                raise UnpackError(f"zip entry is a symlink: {info.filename}")
            total += max(info.file_size, 0)
            if total > MAX_UNCOMPRESSED_BYTES:
                raise UnpackError(
                    f"zip uncompressed size exceeds {MAX_UNCOMPRESSED_BYTES} bytes"
                )
            target = dest.joinpath(*parts)
            if info.is_dir() or info.filename.replace("\\", "/").endswith("/"):
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(info, "r") as src, open(target, "wb") as out:
                shutil.copyfileobj(src, out)


def _meaningful(path: Path) -> list[Path]:
    kids = [
        p
        for p in path.iterdir()
        if p.name != "__MACOSX" and not p.name.startswith(".")
    ]
    return sorted(kids, key=lambda p: p.name)


def _sanitize_capture_name(name: str) -> str:
    if name in ("", ".", "..") or "/" in name or "\\" in name or name.startswith("."):
        raise UnpackError(f"refusing capture directory name {name!r}")
    return name


def locate_capture(extracted: Path, zip_path: Path) -> tuple[Path, str]:
    """Return (capture root inside extracted, directory name to publish)."""
    if (extracted / "transforms.json").is_file():
        return extracted, _sanitize_capture_name(zip_path.stem)

    kids = _meaningful(extracted)
    dirs = [p for p in kids if p.is_dir()]
    files = [p for p in kids if not p.is_dir()]
    if len(dirs) == 1 and not files:
        inner = dirs[0]
        if (inner / "transforms.json").is_file():
            return inner, _sanitize_capture_name(inner.name)
        nested = [p for p in _meaningful(inner) if p.is_dir()]
        if nested:
            raise UnpackError(
                f"zip wraps the capture in more than one folder ({inner.name}/…); "
                "only a single wrapper folder is peeled"
            )
        raise UnpackError(
            f"missing transforms.json after peeling wrapper folder {inner.name!r}"
        )
    if len(dirs) == 1 and files:
        raise UnpackError(
            "missing transforms.json at the zip root "
            f"(found folder {dirs[0].name!r} next to other files; "
            "a wrapper folder is peeled only when it is the only entry)"
        )
    raise UnpackError(
        "missing transforms.json at the zip root "
        "(expected transforms.json, meta.json, and raw/, or one wrapper folder that contains them)"
    )


def _load_json(path: Path) -> object:
    try:
        with path.open(encoding="utf-8") as fh:
            return json.load(fh)
    except OSError as exc:
        raise UnpackError(f"cannot read {path.name}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise UnpackError(f"{path.name} is not valid JSON: {exc}") from exc


def _raw_images(raw: Path) -> list[Path]:
    images = []
    for path in raw.iterdir():
        if not path.is_file() or path.name.startswith("."):
            continue
        if path.suffix.lower() in IMAGE_SUFFIXES:
            images.append(path)
    return images


def _frame_file(capture: Path, rel: str) -> Path:
    if rel.startswith("/") or (len(rel) >= 2 and rel[1] == ":"):
        raise UnpackError(f"frame file_path must be relative: {rel}")
    normalized = rel.replace("\\", "/")
    parts = [p for p in normalized.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise UnpackError(f"frame file_path escapes the capture directory: {rel}")
    candidate = capture.joinpath(*parts).resolve()
    root = capture.resolve()
    if candidate != root and root not in candidate.parents:
        raise UnpackError(f"frame file_path escapes the capture directory: {rel}")
    return candidate


def _is_cd_faces(meta: object) -> bool:
    if not isinstance(meta, dict):
        return False
    mode = meta.get("captureMode") or meta.get("capture_mode")
    return mode == "cd_faces"


def _reject_recognizable_cd_faces(extracted: Path) -> None:
    """Refuse a jewel-case zip before it is published.

    meta.json is read at the zip root, or inside the single wrapper folder
    unpack would peel. A deeper path is not treated as recognizable; the
    normal missing-transforms check reports that layout.
    """
    candidates = [extracted / "meta.json"]
    kids = _meaningful(extracted)
    dirs = [path for path in kids if path.is_dir()]
    files = [path for path in kids if not path.is_dir()]
    if len(dirs) == 1 and not files:
        candidates.append(dirs[0] / "meta.json")
    for path in candidates:
        if not path.is_file():
            continue
        try:
            doc = _load_json(path)
        except UnpackError:
            # Invalid JSON is reported by validate_capture when this file is
            # the capture's meta.json. It is not a recognizable cd_faces zip.
            continue
        if _is_cd_faces(doc):
            raise UnpackError(CD_FACES_MESSAGE)


def validate_capture(capture: Path, tolerance: int) -> None:
    if tolerance < 0:
        raise UnpackError("tolerance must be >= 0")
    transforms_path = capture / "transforms.json"
    meta_path = capture / "meta.json"
    raw = capture / "raw"
    if not transforms_path.is_file():
        raise UnpackError("missing transforms.json")
    if not meta_path.is_file():
        raise UnpackError("missing meta.json")
    if not raw.is_dir():
        raise UnpackError("missing raw/ directory")

    doc = _load_json(transforms_path)
    meta = _load_json(meta_path)
    if _is_cd_faces(meta):
        raise UnpackError(CD_FACES_MESSAGE)
    if not isinstance(doc, dict):
        raise UnpackError("transforms.json must be a JSON object")
    frames = doc.get("frames")
    if not isinstance(frames, list):
        raise UnpackError("transforms.json has no frames array")

    images = _raw_images(raw)
    if len(images) == 0:
        raise UnpackError(
            "raw/ contains no images (.jpg, .jpeg, .png, .heic, .heif); "
            "dotfiles are ignored"
        )
    delta = abs(len(frames) - len(images))
    if delta > tolerance:
        raise UnpackError(
            f"frame count {len(frames)} != raw image count {len(images)} "
            f"(tolerance {tolerance})"
        )

    missing: list[str] = []
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict):
            raise UnpackError(f"frames[{index}] is not a JSON object")
        rel = frame.get("file_path")
        if not isinstance(rel, str) or not rel.strip():
            raise UnpackError(f"frames[{index}] missing file_path")
        if not _frame_file(capture, rel).is_file():
            missing.append(rel)
    if missing:
        preview = ", ".join(missing[:5])
        extra = f" (+{len(missing) - 5} more)" if len(missing) > 5 else ""
        raise UnpackError(f"frames reference missing files: {preview}{extra}")


def _path_exists(path: Path) -> bool:
    try:
        path.lstat()
    except FileNotFoundError:
        return False
    return True


def unpack(zip_path: Path, output_parent: Path, tolerance: int = DEFAULT_TOLERANCE) -> Path:
    """Unpack and validate. Return the absolute capture directory. Raise UnpackError."""
    zip_path = Path(zip_path).expanduser()
    if not zip_path.is_file():
        raise UnpackError(f"zip not found: {zip_path}")
    zip_path = zip_path.resolve()
    parent = Path(output_parent).expanduser().resolve()
    parent.mkdir(parents=True, exist_ok=True)

    tmp = Path(tempfile.mkdtemp(prefix=".unpack-", dir=parent))
    published: Path | None = None
    try:
        extract_zip(zip_path, tmp)
        _reject_recognizable_cd_faces(tmp)
        root, name = locate_capture(tmp, zip_path)
        validate_capture(root, tolerance)
        dest = parent / name
        if _path_exists(dest):
            raise UnpackError(f"capture already exists: {dest} (refusing to overwrite)")
        os.rename(root, dest)
        published = dest.resolve()
        return published
    finally:
        if tmp.exists() and (published is None or tmp.resolve() != published):
            shutil.rmtree(tmp, ignore_errors=True)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        dest = unpack(args.zip, args.output_parent, tolerance=args.tolerance)
    except UnpackError as exc:
        print(f"error: {exc}", file=sys.stderr)
        print(TRAINING_HINT, file=sys.stderr)
        raise SystemExit(1)
    print(str(dest))


if __name__ == "__main__":
    main()
