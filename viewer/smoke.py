#!/usr/bin/env python3
"""Start the viewer on the fixture captures and check the rack and shelf are served."""

from __future__ import annotations

import json
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


PORT = free_port()
BASE = f"http://127.0.0.1:{PORT}"


def get(path: str) -> bytes:
    with urllib.request.urlopen(BASE + path, timeout=3) as response:
        if response.status != 200:
            raise SystemExit(f"{path} status {response.status}")
        return response.read()


def main() -> None:
    proc = subprocess.Popen(
        [sys.executable, str(ROOT / "serve.py"), "--port", str(PORT), "--root", str(ROOT / "fixtures" / "captures")],
        cwd=ROOT,
    )
    try:
        last_error = "server did not start"
        for _ in range(50):
            try:
                get("/")
                last_error = ""
                break
            except (urllib.error.URLError, ConnectionError, TimeoutError) as error:
                last_error = str(error)
                time.sleep(0.1)
        if last_error:
            raise SystemExit(last_error)

        html = get("/").decode("utf-8")
        for marker in ("Collection（收集）", "唱片架", "展示柜"):
            if marker not in html:
                raise SystemExit(f"homepage missing {marker}")

        library = json.loads(get("/api/library").decode("utf-8"))
        items = library["items"]
        cds = [item for item in items if item["kind"] == "cd"]
        splats = [item for item in items if item["kind"] == "splat"]
        if len(cds) < 2 or len(splats) < 1:
            raise SystemExit(f"expected rack + shelf fixtures, got {len(cds)} cds and {len(splats)} splats")
        if not any(item["faces"].get("disc") for item in cds):
            raise SystemExit("no fixture CD has a disc photo")
        if not any(not item["faces"].get("disc") for item in cds):
            raise SystemExit("no fixture CD omits the optional disc")
        for item in cds:
            if not item.get("canExport"):
                raise SystemExit(f"{item['folder']} should export without requiring a disc")
            for face in ("front", "back", "spine"):
                blob = get(item["faces"][face])
                if blob[:2] != b"\xff\xd8":
                    raise SystemExit(f"{item['folder']} {face} is not a jpeg")
            if get(item["model"])[:4] != b"glTF":
                raise SystemExit(f"{item['folder']} model.glb is not glTF")
        for item in splats:
            if not get(item["splat"]).startswith(b"ply"):
                raise SystemExit(f"{item['folder']} splat is not ply")

        style = get("/style.css").decode("utf-8")
        script = get("/app.js").decode("utf-8")
        if "放回架子" not in script or "#rack" not in style:
            raise SystemExit("viewer assets missing rack interaction")
        print(f"viewer smoke ok: {len(cds)} cds on the rack, {len(splats)} splats on the shelf")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


if __name__ == "__main__":
    main()
