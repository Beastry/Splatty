#!/usr/bin/env python3
"""Draw Splatty's original iOS app icon.

A featureless display figure stands on a capture turntable, ringed by
gaussian splat dots. Shapes are geometric only: no characters, costumes,
logos, or third-party marks.

Pillow is needed only to regenerate the PNG. The app build and the asset
check do not import it.

    python3 scripts/generate_appicon.py
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

SIZE = 1024
OUT = (
    Path(__file__).resolve().parents[1]
    / "Apps/Splatty/Splatty/Assets.xcassets/AppIcon.appiconset/AppIcon.png"
)

# AccentColor.colorset is sRGB (0.30, 0.78, 0.40).
ACCENT = (77, 199, 102)
NAVY_TOP = (20, 46, 70)
NAVY_BOT = (9, 16, 30)
FIGURE = (246, 241, 232)
FIGURE_SHADE = (206, 196, 178)
DISC_TOP = (42, 74, 98)
DISC_SIDE = (22, 40, 58)
DISC_RIM = (138, 186, 166)


def lerp(a: int, b: int, t: float) -> int:
    return int(round(a + (b - a) * t))


def background() -> Image.Image:
    img = Image.new("RGB", (SIZE, SIZE))
    px = img.load()
    assert px is not None
    cx, cy = SIZE / 2, SIZE * 0.46
    for y in range(SIZE):
        vt = y / (SIZE - 1)
        base = (
            lerp(NAVY_TOP[0], NAVY_BOT[0], vt),
            lerp(NAVY_TOP[1], NAVY_BOT[1], vt),
            lerp(NAVY_TOP[2], NAVY_BOT[2], vt),
        )
        for x in range(SIZE):
            dx = (x - cx) / (SIZE * 0.52)
            dy = (y - cy) / (SIZE * 0.52)
            glow = max(0.0, 1.0 - math.sqrt(dx * dx + dy * dy)) ** 2
            img_px = (
                min(255, base[0] + int(26 * glow)),
                min(255, base[1] + int(54 * glow)),
                min(255, base[2] + int(32 * glow)),
            )
            px[x, y] = img_px
    return img.convert("RGBA")


def gaussian_splat(
    base: Image.Image,
    cx: float,
    cy: float,
    radius: float,
    color: tuple[int, int, int],
    peak: float = 0.95,
) -> None:
    r = max(1, int(math.ceil(radius * 2.5)))
    side = r * 2
    alpha = Image.new("L", (side, side), 0)
    ap = alpha.load()
    assert ap is not None
    for y in range(side):
        dy = y - r
        for x in range(side):
            d = math.hypot(x - r, dy) / radius
            if d >= 2.5:
                continue
            a = math.exp(-2.1 * d * d) * peak
            ap[x, y] = max(0, min(255, int(a * 255)))
    layer = Image.new("RGBA", (side, side), color + (255,))
    layer.putalpha(alpha)
    base.alpha_composite(layer, (int(round(cx - r)), int(round(cy - r))))


def capsule(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    fill: tuple[int, int, int, int],
) -> None:
    left, top, right, bottom = box
    radius = (right - left) // 2
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def main() -> None:
    img = background()

    shadow = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).ellipse((512 - 250, 748, 512 + 250, 860), fill=(0, 0, 0, 110))
    img.alpha_composite(shadow.filter(ImageFilter.GaussianBlur(22)))

    stage = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    draw = ImageDraw.Draw(stage)

    # Turntable: thickness, then the platter, then a rim and spindle.
    draw.ellipse((512 - 228, 778, 512 + 228, 878), fill=DISC_SIDE + (255,))
    draw.ellipse((512 - 228, 718, 512 + 228, 818), fill=DISC_TOP + (255,))
    draw.ellipse((512 - 168, 736, 512 + 168, 800), outline=DISC_RIM + (255,), width=5)
    draw.ellipse((500, 758, 524, 778), fill=(186, 214, 196, 255))

    # Arms go down first so the torso covers their inner ends (they read as attached).
    # Opaque fills only: ImageDraw replaces pixels, so a translucent fill would punch a hole.
    arm = Image.new("RGBA", (72, 156), (0, 0, 0, 0))
    ImageDraw.Draw(arm).rounded_rectangle((6, 6, 66, 150), radius=30, fill=FIGURE + (255,))
    left = arm.rotate(16, expand=True, resample=Image.Resampling.BICUBIC)
    right = arm.rotate(-16, expand=True, resample=Image.Resampling.BICUBIC)
    stage.alpha_composite(left, (348, 508))
    stage.alpha_composite(right, (604, 508))

    # Featureless figure. Shade is an opaque copy shifted down-right; no face, no marks.
    capsule(draw, (426, 496, 626, 758), FIGURE_SHADE + (255,))
    capsule(draw, (412, 482, 612, 744), FIGURE + (255,))
    draw.ellipse((430, 333, 610, 513), fill=FIGURE_SHADE + (255,))
    draw.ellipse((416, 318, 596, 498), fill=FIGURE + (255,))

    img.alpha_composite(stage)

    # Capture orbit: colored gaussian dots around the figure, clear of the face.
    for x, y, radius, color, peak in (
        (512, 214, 40, (62, 198, 224), 0.96),
        (318, 300, 46, ACCENT, 1.0),
        (708, 308, 34, (242, 184, 75), 0.96),
        (246, 470, 28, (226, 91, 138), 0.94),
        (778, 478, 32, (123, 140, 255), 0.94),
        (330, 660, 20, (62, 198, 224), 0.9),
        (710, 652, 24, (240, 122, 74), 0.92),
        (390, 236, 16, (242, 184, 75), 0.88),
        (640, 228, 15, ACCENT, 0.9),
    ):
        gaussian_splat(img, x, y, radius, color, peak)

    # Opaque sRGB. iOS masks the square; the artwork does not pre-round it.
    flat = Image.new("RGB", (SIZE, SIZE), NAVY_BOT)
    flat.paste(img, mask=img.split()[-1])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    flat.save(OUT, "PNG", optimize=True)
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes, {flat.size[0]}x{flat.size[1]})")


if __name__ == "__main__":
    main()
