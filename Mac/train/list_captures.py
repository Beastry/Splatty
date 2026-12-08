#!/usr/bin/env python3
"""List capture folders and which of them pack_ready_capture_zip.py can pack.

Usage:
  list_captures.py [parent] [--status ready] [--packable] [--json] [--require-any]

parent defaults to ~/Splatty/captures, the same directory unpack_capture_zip.py
writes. One level of child directories is scanned. Files in the parent
(including zip files under ~/Splatty/exports, which this command does not
read), names starting with ".", and symlinks are skipped.

Each row is the folder name, meta status, splatVersion (empty when absent),
captureMode when present, whether splat/<splatVersion>/splat.ply is a
non-empty regular file (the path finalize writes and pack requires), whether
the folder meets the pack preconditions, and the absolute path. A missing or
unreadable meta.json is an error row. The scan does not stop.

Pack preconditions, matching pack_ready_capture_zip.py: meta.json is a JSON
object, status is ready, splatVersion is vNNN, the canonical splat.ply is a
non-empty file, and captureMode is not cd_faces.

The default output is a TSV table. --json prints a JSON array. Success exits
0, including when a filter leaves zero rows. --require-any exits non-zero in
that case. A missing parent exits non-zero and prints error: plus the reason
on stderr. This command does not train and does not write a zip.
"""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import dataclass
from pathlib import Path

from finalize_train_output import FinalizeError, is_cd_faces, parse_version

DEFAULT_CAPTURES_PARENT = Path("~/Splatty/captures")
TSV_COLUMNS = (
    "name",
    "status",
    "splatVersion",
    "captureMode",
    "hasCanonicalPly",
    "packable",
    "path",
    "error",
)


class ListError(Exception):
    """The parent directory could not be listed."""


class _MetaError(Exception):
    """This capture's meta.json could not be read. The scan continues."""


@dataclass(frozen=True)
class CaptureRow:
    name: str
    status: str | None
    splat_version: str | None
    capture_mode: str | None
    has_canonical_ply: bool
    packable: bool
    path: str
    error: str | None

    def as_dict(self) -> dict:
        return {
            "name": self.name,
            "status": self.status,
            "splatVersion": self.splat_version,
            "captureMode": self.capture_mode,
            "hasCanonicalPly": self.has_canonical_ply,
            "packable": self.packable,
            "path": self.path,
            "error": self.error,
        }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "parent",
        nargs="?",
        type=Path,
        default=DEFAULT_CAPTURES_PARENT,
        help="captures parent directory (default: ~/Splatty/captures, same as unpack)",
    )
    parser.add_argument(
        "--status",
        help="keep rows whose meta status equals this value (for example: ready)",
    )
    parser.add_argument(
        "--packable",
        action="store_true",
        help="keep rows that meet pack_ready_capture_zip.py preconditions",
    )
    parser.add_argument("--json", action="store_true", help="print a JSON array")
    parser.add_argument(
        "--require-any",
        action="store_true",
        help="exit non-zero when no rows remain after filters",
    )
    return parser.parse_args(argv)


def list_captures(parent: Path) -> list[CaptureRow]:
    """Return one row per real child directory, sorted by folder name.

    Raises ListError when parent is missing or not a directory. A bad child
    becomes an error row and does not raise.
    """
    root = _resolve_parent(parent)
    try:
        children = list(root.iterdir())
    except OSError as exc:
        raise ListError(f"cannot list {root}: {exc}") from exc
    rows: list[CaptureRow] = []
    for child in children:
        try:
            if _skipped_child(child):
                continue
            rows.append(_inspect(child))
        except OSError as exc:
            rows.append(_error_row(child.name, str(child), f"cannot read capture directory: {exc}"))
    rows.sort(key=lambda row: row.name)
    return rows


def filter_rows(
    rows: list[CaptureRow],
    *,
    status: str | None = None,
    packable: bool = False,
) -> list[CaptureRow]:
    """Apply --status and --packable. Both set means both must match."""
    selected: list[CaptureRow] = []
    for row in rows:
        if status is not None and row.status != status:
            continue
        if packable and not row.packable:
            continue
        selected.append(row)
    return selected


def format_tsv(rows: list[CaptureRow]) -> str:
    lines = ["\t".join(TSV_COLUMNS)]
    for row in rows:
        record = row.as_dict()
        lines.append("\t".join(_cell(record[column]) for column in TSV_COLUMNS))
    return "\n".join(lines) + "\n"


def format_json(rows: list[CaptureRow]) -> str:
    payload = [row.as_dict() for row in rows]
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _resolve_parent(parent: Path) -> Path:
    path = Path(parent).expanduser()
    if not path.exists():
        raise ListError(f"captures directory not found: {path}")
    if not path.is_dir():
        raise ListError(f"captures path is not a directory: {path}")
    try:
        return path.resolve()
    except OSError as exc:
        raise ListError(f"cannot read captures directory: {path} ({exc})") from exc


def _skipped_child(child: Path) -> bool:
    name = child.name
    if name.startswith(".") or name == "__MACOSX":
        return True
    try:
        if child.is_symlink() or not child.is_dir():
            return True
    except OSError:
        return False
    return False


def _inspect(capture: Path) -> CaptureRow:
    path = str(capture)
    try:
        meta = _load_meta(capture)
    except _MetaError as exc:
        return _error_row(capture.name, path, str(exc))
    version = meta.get("splatVersion")
    version_text = version if isinstance(version, str) else None
    status = meta.get("status")
    status_text = status if isinstance(status, str) else None
    has_ply = _has_canonical_ply(capture, version_text)
    return CaptureRow(
        name=capture.name,
        status=status_text,
        splat_version=version_text,
        capture_mode=_capture_mode(meta),
        has_canonical_ply=has_ply,
        packable=_is_packable(meta, has_ply),
        path=path,
        error=None,
    )


def _error_row(name: str, path: str, error: str) -> CaptureRow:
    return CaptureRow(
        name=name,
        status=None,
        splat_version=None,
        capture_mode=None,
        has_canonical_ply=False,
        packable=False,
        path=path,
        error=error,
    )


def _load_meta(capture: Path) -> dict:
    path = capture / "meta.json"
    if path.is_symlink():
        raise _MetaError(f"refusing to follow symlink: {path.name}")
    if not path.exists():
        raise _MetaError("missing meta.json")
    if not path.is_file():
        raise _MetaError("meta.json is not a file")
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise _MetaError(f"cannot read meta.json: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise _MetaError(f"meta.json is not valid JSON: {exc}") from exc
    try:
        meta = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _MetaError(f"meta.json is not valid JSON: {exc}") from exc
    if not isinstance(meta, dict):
        raise _MetaError("meta.json must be a JSON object")
    return meta


def _capture_mode(meta: dict) -> str | None:
    mode = meta.get("captureMode")
    if isinstance(mode, str) and mode:
        return mode
    fallback = meta.get("capture_mode")
    if isinstance(fallback, str) and fallback:
        return fallback
    return None


def _has_canonical_ply(capture: Path, version: str | None) -> bool:
    """True when splat/<splatVersion>/splat.ply is a non-empty regular file.

    splatVersion must be vNNN. Symlinks are not treated as the canonical ply.
    The file must stay inside the capture directory.
    """
    if not isinstance(version, str):
        return False
    try:
        parse_version(version)
    except FinalizeError:
        return False
    splat_root = capture / "splat"
    version_dir = splat_root / version
    ply = version_dir / "splat.ply"
    try:
        if splat_root.is_symlink() or version_dir.is_symlink() or ply.is_symlink():
            return False
        if not ply.is_file() or ply.stat().st_size <= 0:
            return False
        resolved = ply.resolve()
        root = capture.resolve()
    except OSError:
        return False
    return resolved == root or root in resolved.parents


def _is_packable(meta: dict, has_ply: bool) -> bool:
    if is_cd_faces(meta):
        return False
    if meta.get("status") != "ready":
        return False
    version = meta.get("splatVersion")
    if not isinstance(version, str):
        return False
    try:
        parse_version(version)
    except FinalizeError:
        return False
    return has_ply


def _cell(value: object) -> str:
    if value is None:
        text = ""
    elif isinstance(value, bool):
        text = "yes" if value else "no"
    else:
        text = str(value)
    return text.replace("\t", " ").replace("\r", " ").replace("\n", " ")


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    try:
        rows = list_captures(args.parent)
    except ListError as exc:
        print(f"error: {exc}", file=sys.stderr)
        raise SystemExit(1)
    rows = filter_rows(rows, status=args.status, packable=args.packable)
    text = format_json(rows) if args.json else format_tsv(rows)
    sys.stdout.write(text)
    if args.require_any and not rows:
        print("error: no captures matched", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
