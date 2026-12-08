#!/usr/bin/env python3
"""Rebuild viewer/fixtures/captures. Needs Pillow. Outputs are committed."""

from __future__ import annotations

import json
import math
import random
import struct
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "fixtures" / "captures"
FONT = "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc"
LATIN = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
SH_C0 = 0.28209479177387814


def font(size: int, latin: bool = False) -> ImageFont.FreeTypeFont:
    path = LATIN if latin else FONT
    return ImageFont.truetype(path, size)


def cover_from(image: Image.Image) -> Image.Image:
    scale = 480 / image.width
    return image.resize((480, max(1, int(image.height * scale))), Image.Resampling.LANCZOS)


def front_image(title: str, subtitle: str, rgb) -> Image.Image:
    image = Image.new("RGB", (710, 625), rgb)
    draw = ImageDraw.Draw(image)
    draw.rectangle((28, 28, 682, 597), outline=(255, 255, 255), width=6)
    draw.text((56, 180), title, fill=(255, 248, 236), font=font(72, latin=True))
    draw.text((56, 280), subtitle, fill=(255, 236, 210), font=font(36))
    draw.text((56, 520), "Collection", fill=(255, 255, 255), font=font(28, latin=True))
    return image


def back_image(title: str, lines: list[str], rgb) -> Image.Image:
    image = Image.new("RGB", (710, 625), tuple(max(0, c - 30) for c in rgb))
    draw = ImageDraw.Draw(image)
    draw.text((48, 48), title, fill=(255, 248, 236), font=font(48, latin=True))
    y = 150
    for line in lines:
        draw.text((48, y), line, fill=(240, 230, 214), font=font(32))
        y += 52
    return image


def spine_image(title: str, rgb) -> Image.Image:
    wide = Image.new("RGB", (1000, 80), rgb)
    draw = ImageDraw.Draw(wide)
    face = font(40, latin=True)
    box = draw.textbbox((0, 0), title, font=face)
    tw, th = box[2] - box[0], box[3] - box[1]
    draw.text(((1000 - tw) / 2, (80 - th) / 2 - box[1]), title, fill=(255, 248, 236), font=face)
    turned = wide.rotate(90, expand=True)
    return turned.resize((50, 625), Image.Resampling.LANCZOS)


def disc_image(title: str, rgb) -> Image.Image:
    image = Image.new("RGB", (480, 480), (12, 12, 12))
    draw = ImageDraw.Draw(image)
    draw.ellipse((20, 20, 460, 460), fill=rgb)
    draw.ellipse((70, 70, 410, 410), fill=tuple(min(255, c + 40) for c in rgb))
    draw.ellipse((210, 210, 270, 270), fill=(12, 12, 12))
    draw.text((150, 150), title, fill=(255, 248, 236), font=font(28, latin=True))
    return image


def save_jpeg(image: Image.Image, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path, "JPEG", quality=86)


def meta_cd(folder: str, name: str, created: str, faces: list[str]) -> dict:
    present = {face: face in faces for face in ("front", "back", "spine", "disc")}
    files = {face: f"faces/{face}.jpg" for face in faces}
    return {
        "appVersion": "0.1.0 (1)",
        "captureMode": "cd_faces",
        "capturedAt": created,
        "category": "cd",
        "cd": {
            "canExport": present["front"] and present["back"] and present["spine"],
            "depthMM": 10,
            "files": files,
            "heightMM": 125,
            "present": present,
            "template": "jewel_case",
            "widthMM": 142,
        },
        "counts": {"depth": 0, "images": len(faces)},
        "createdAt": created,
        "folder": folder,
        "id": folder.rsplit("_", 1)[-1],
        "name": name,
        "notes": "fixture",
        "posesValid": False,
        "schemaVersion": 3,
        "status": "captured",
        "timeZone": "Asia/Shanghai",
    }


def meta_splat(folder: str, name: str, category: str, created: str) -> dict:
    return {
        "appVersion": "0.1.0 (1)",
        "captureMode": "turntable",
        "capturedAt": created,
        "category": category,
        "counts": {"depth": 0, "images": 18},
        "createdAt": created,
        "folder": folder,
        "id": folder.rsplit("_", 1)[-1],
        "name": name,
        "notes": "fixture splat",
        "posesValid": False,
        "schemaVersion": 2,
        "splatVersion": "v001",
        "status": "ready",
        "timeZone": "Asia/Shanghai",
    }


def write_json(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def cross(a, b):
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def norm(v):
    length = math.sqrt(sum(c * c for c in v)) or 1
    return tuple(c / length for c in v)


def sub(a, b):
    return tuple(a[i] - b[i] for i in range(3))


def add(a, b):
    return tuple(a[i] + b[i] for i in range(3))


def scale(v, s):
    return tuple(c * s for c in v)


def quad(center, normal, half_right, half_up):
    n = norm(normal)
    up_hint = (0, 1, 0) if abs(n[0] * 0 + n[1] * 1 + n[2] * 0) <= 0.9 else (0, 0, -1)
    up = norm(sub(up_hint, scale(n, up_hint[0] * n[0] + up_hint[1] * n[1] + up_hint[2] * n[2])))
    right = norm(cross(up, n))
    r = scale(right, half_right)
    u = scale(up, half_up)
    corners = [sub(sub(center, r), u), sub(add(center, r), u), add(add(center, r), u), add(sub(center, r), u)]
    uvs = [(0, 1), (1, 1), (1, 0), (0, 0)]
    positions, normals, uv = [], [], []
    for corner, tex in zip(corners, uvs):
        positions.extend(corner)
        normals.extend(n)
        uv.extend(tex)
    return positions, normals, uv, [0, 1, 2, 0, 2, 3]


def write_glb(path: Path, jpegs: dict[str, bytes]) -> None:
    hw, hh, hd = 0.071, 0.0625, 0.005
    faces = [
        ("front", (0, 0, hd), (0, 0, 1), hw, hh),
        ("back", (0, 0, -hd), (0, 0, -1), hw, hh),
        ("spine", (-hw, 0, 0), (-1, 0, 0), hd, hh),
        ("edge", (hw, 0, 0), (1, 0, 0), hd, hh),
        ("top", (0, hh, 0), (0, 1, 0), hw, hd),
        ("bottom", (0, -hh, 0), (0, -1, 0), hw, hd),
    ]
    blob = bytearray()
    views = []

    def align():
        while len(blob) % 4:
            blob.append(0)

    def push(data: bytes, target: int | None) -> int:
        align()
        offset = len(blob)
        blob.extend(data)
        view = {"buffer": 0, "byteOffset": offset, "byteLength": len(data)}
        if target is not None:
            view["target"] = target
        views.append(view)
        return len(views) - 1

    accessors = []
    materials = [{
        "name": "plastic",
        "pbrMetallicRoughness": {
            "baseColorFactor": [0.78, 0.8, 0.82, 1],
            "metallicFactor": 0.06,
            "roughnessFactor": 0.38,
        },
    }]
    textures, images = [], []
    material_of = {}
    for name, data in jpegs.items():
        view = push(data, None)
        images.append({"bufferView": view, "mimeType": "image/jpeg", "name": name})
        textures.append({"sampler": 0, "source": len(images) - 1})
        materials.append({
            "name": name,
            "pbrMetallicRoughness": {
                "baseColorTexture": {"index": len(textures) - 1},
                "metallicFactor": 0.04,
                "roughnessFactor": 0.42,
            },
        })
        material_of[name] = len(materials) - 1

    primitives = []
    for name, center, normal, hr, hu in faces:
        positions, normals, uvs, indices = quad(center, normal, hr, hu)
        pos_view = push(struct.pack("<" + "f" * len(positions), *positions), 34962)
        nrm_view = push(struct.pack("<" + "f" * len(normals), *normals), 34962)
        uv_view = push(struct.pack("<" + "f" * len(uvs), *uvs), 34962)
        idx_view = push(struct.pack("<" + "H" * len(indices), *indices), 34963)
        xs, ys, zs = positions[0::3], positions[1::3], positions[2::3]
        base = len(accessors)
        accessors.extend([
            {"bufferView": pos_view, "byteOffset": 0, "componentType": 5126, "count": 4, "type": "VEC3",
             "min": [min(xs), min(ys), min(zs)], "max": [max(xs), max(ys), max(zs)]},
            {"bufferView": nrm_view, "byteOffset": 0, "componentType": 5126, "count": 4, "type": "VEC3"},
            {"bufferView": uv_view, "byteOffset": 0, "componentType": 5126, "count": 4, "type": "VEC2"},
            {"bufferView": idx_view, "byteOffset": 0, "componentType": 5123, "count": 6, "type": "SCALAR"},
        ])
        primitives.append({
            "attributes": {"POSITION": base, "NORMAL": base + 1, "TEXCOORD_0": base + 2},
            "indices": base + 3,
            "material": material_of.get(name, 0),
        })
    align()
    gltf = {
        "asset": {"version": "2.0", "generator": "Splatty fixture jewel case"},
        "scene": 0,
        "scenes": [{"nodes": [0]}],
        "nodes": [{"name": "jewel_case", "mesh": 0, "extras": {"template": "jewel_case", "widthMM": 142, "heightMM": 125, "depthMM": 10}}],
        "meshes": [{"name": "jewel_case", "primitives": primitives}],
        "materials": materials,
        "textures": textures,
        "images": images,
        "samplers": [{"magFilter": 9729, "minFilter": 9729, "wrapS": 33071, "wrapT": 33071}],
        "accessors": accessors,
        "bufferViews": views,
        "buffers": [{"byteLength": len(blob)}],
    }
    js = json.dumps(gltf, separators=(",", ":")).encode("utf-8")
    js += b" " * ((4 - len(js) % 4) % 4)
    chunk = blob + bytes((4 - len(blob) % 4) % 4)
    total = 12 + 8 + len(js) + 8 + len(chunk)
    data = b"glTF" + struct.pack("<II", 2, total) + struct.pack("<I", len(js)) + b"JSON" + js
    data += struct.pack("<I", len(chunk)) + b"BIN\0" + chunk
    path.write_bytes(data)


def f_dc(rgb):
    return tuple((channel - 0.5) / SH_C0 for channel in rgb)


def write_ply(path: Path, points: list[tuple]) -> None:
    header = "\n".join([
        "ply",
        "format binary_little_endian 1.0",
        f"element vertex {len(points)}",
        "property float x",
        "property float y",
        "property float z",
        "property float f_dc_0",
        "property float f_dc_1",
        "property float f_dc_2",
        "property float opacity",
        "property float scale_0",
        "property float scale_1",
        "property float scale_2",
        "property float rot_0",
        "property float rot_1",
        "property float rot_2",
        "property float rot_3",
        "end_header",
        "",
    ]).encode("ascii")
    body = bytearray()
    for point in points:
        body.extend(struct.pack("<14f", *point))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + body)


def cloud(rng: random.Random, center, radii, color, count, opacity=0.9, scale_m=0.012):
    dc = f_dc(color)
    logit = math.log(opacity / (1 - opacity))
    log_s = math.log(scale_m)
    points = []
    for _ in range(count):
        # Uniform in a ball, then stretched.
        while True:
            sample = tuple(rng.uniform(-1, 1) for _ in range(3))
            if sum(c * c for c in sample) <= 1:
                break
        xyz = tuple(center[i] + sample[i] * radii[i] for i in range(3))
        points.append((*xyz, *dc, logit, log_s, log_s, log_s, 1, 0, 0, 0))
    return points


def figure_points() -> list[tuple]:
    rng = random.Random(7)
    points = []
    points += cloud(rng, (0, 0.02, 0), (0.07, 0.09, 0.05), (0.98, 0.82, 0.15), 280)
    points += cloud(rng, (-0.045, 0.13, 0.01), (0.018, 0.045, 0.012), (0.15, 0.12, 0.08), 40, scale_m=0.008)
    points += cloud(rng, (0.045, 0.13, 0.01), (0.018, 0.045, 0.012), (0.15, 0.12, 0.08), 40, scale_m=0.008)
    points += cloud(rng, (-0.04, 0.03, 0.045), (0.016, 0.012, 0.008), (0.85, 0.15, 0.12), 30, scale_m=0.007)
    points += cloud(rng, (0.04, 0.03, 0.045), (0.016, 0.012, 0.008), (0.85, 0.15, 0.12), 30, scale_m=0.007)
    return points


def brick_points() -> list[tuple]:
    rng = random.Random(11)
    bricks = [
        ((0, 0, 0), (0.09, 0.018, 0.045), (0.8, 0.12, 0.1)),
        ((0, 0.04, 0), (0.07, 0.018, 0.035), (0.15, 0.35, 0.75)),
        ((0, 0.08, 0), (0.045, 0.018, 0.028), (0.95, 0.78, 0.15)),
        ((0.03, 0.12, 0), (0.02, 0.02, 0.02), (0.2, 0.65, 0.3)),
    ]
    points = []
    for center, radii, color in bricks:
        points += cloud(rng, center, radii, color, 80, scale_m=0.01)
    return points


def write_cd(folder: str, name: str, created: str, rgb, subtitle: str, tracks: list[str], with_disc: bool) -> None:
    dest = OUT / folder
    front = front_image(name.upper(), subtitle, rgb)
    back = back_image(name.upper(), tracks, rgb)
    spine = spine_image(name.upper(), rgb)
    faces = {"front": front, "back": back, "spine": spine}
    if with_disc:
        faces["disc"] = disc_image(name.upper(), rgb)
    for face, image in faces.items():
        save_jpeg(image, dest / "faces" / f"{face}.jpg")
    save_jpeg(cover_from(front), dest / "cover.jpg")
    write_json(dest / "meta.json", meta_cd(folder, name, created, list(faces)))
    write_glb(dest / "model.glb", {face: (dest / "faces" / f"{face}.jpg").read_bytes() for face in ("front", "back", "spine")})


def main() -> None:
    write_cd(
        "20261201_ok-computer_cd4k2m",
        "OK Computer",
        "2026-12-01T20:00:00+08:00",
        (22, 58, 110),
        "标准宝石盒 · 有碟面",
        ["1  Airbag", "2  Paranoid Android", "3  Subterranean"],
        True,
    )
    write_cd(
        "20261201_kid-a_ps7k2a",
        "Kid A",
        "2026-12-01T20:30:00+08:00",
        (140, 48, 42),
        "纸套也用同一套盒子 · 无碟面",
        ["1  Everything In Its Right Place", "2  Kid A", "3  The National Anthem"],
        False,
    )
    for folder, name, category, created, points, rgb in (
        ("20261102_pikachu_p1kach", "皮卡丘", "figure", "2026-11-02T15:00:00+08:00", figure_points(), (244, 196, 48)),
        ("20261120_lego-bike_lg0b1k", "乐高自行车", "brick", "2026-11-20T11:00:00+08:00", brick_points(), (192, 48, 40)),
    ):
        dest = OUT / folder
        cover = Image.new("RGB", (480, 480), rgb)
        draw = ImageDraw.Draw(cover)
        draw.text((36, 200), name, fill=(255, 255, 255), font=font(54))
        save_jpeg(cover, dest / "cover.jpg")
        write_json(dest / "meta.json", meta_splat(folder, name, category, created))
        write_ply(dest / "splat" / "v001" / "splat.ply", points)
    print(f"fixtures in {OUT}")


if __name__ == "__main__":
    main()
