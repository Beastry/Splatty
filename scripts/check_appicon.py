#!/usr/bin/env python3
"""Asset integrity check for the iOS AppIcon set.

Every image slot in Contents.json must name a file in the same directory.
That file must exist, be a PNG, be non-empty, and match the slot's pixel size.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ICONSET = ROOT / "Apps/Splatty/Splatty/Assets.xcassets/AppIcon.appiconset"
CONTENTS = ICONSET / "Contents.json"
PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def slot_label(index: int, slot: dict) -> str:
    parts = [f"slot {index}"]
    if slot.get("platform"):
        parts.append(str(slot["platform"]))
    if slot.get("idiom"):
        parts.append(str(slot["idiom"]))
    if slot.get("size"):
        parts.append(str(slot["size"]))
    if slot.get("scale"):
        parts.append(str(slot["scale"]))
    return " ".join(parts)


def main() -> int:
    if not CONTENTS.is_file():
        print(f"missing {CONTENTS}", file=sys.stderr)
        return 1

    contents = json.loads(CONTENTS.read_text())
    images = contents.get("images")
    if not isinstance(images, list) or not images:
        print("AppIcon Contents.json has no image slots", file=sys.stderr)
        return 1

    errors: list[str] = []
    for index, slot in enumerate(images):
        if not isinstance(slot, dict):
            errors.append(f"slot {index} is not an object")
            continue
        label = slot_label(index, slot)
        filename = slot.get("filename")
        if not isinstance(filename, str) or not filename.strip():
            errors.append(f"{label} has no filename")
            continue
        if Path(filename).name != filename:
            errors.append(f"{label} filename must stay inside the appiconset: {filename!r}")
            continue

        path = ICONSET / filename
        if not path.is_file():
            errors.append(f"{label} missing file {filename}")
            continue
        size_bytes = path.stat().st_size
        if size_bytes <= 0:
            errors.append(f"{label} {filename} is empty")
            continue

        header = path.read_bytes()[:24]
        if not header.startswith(PNG_MAGIC) or len(header) < 24:
            errors.append(f"{label} {filename} is not a PNG")
            continue
        width = int.from_bytes(header[16:20], "big")
        height = int.from_bytes(header[20:24], "big")
        declared = slot.get("size")
        if isinstance(declared, str) and "x" in declared:
            expected_w, expected_h = declared.lower().split("x", 1)
            if width != int(expected_w) or height != int(expected_h):
                errors.append(
                    f"{label} {filename} is {width}x{height}, Contents.json says {declared}"
                )
                continue
        elif width <= 0 or height <= 0:
            errors.append(f"{label} {filename} has a non-positive size {width}x{height}")
            continue

        print(f"ok  {filename}  {width}x{height}  {size_bytes} bytes  ({label})")

    if errors:
        print("AppIcon integrity check failed:", file=sys.stderr)
        for error in errors:
            print(f"  - {error}", file=sys.stderr)
        return 1

    print(f"AppIcon OK: {len(images)} slot(s) in {ICONSET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
