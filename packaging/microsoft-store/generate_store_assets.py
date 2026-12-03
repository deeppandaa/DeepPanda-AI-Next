"""Deterministic Microsoft Store MSIX Visual Asset Generator (Pillow).

Generates the required PNG tile assets for `AppxManifest.xml` without external graphics editors:
- StoreLogo.png        (50x50)
- Square44x44Logo.png  (44x44)
- Square150x150Logo.png (150x150)
- Wide310x150Logo.png  (310x150)
- LargeTile.png        (310x310)
"""

from __future__ import annotations

import argparse
from pathlib import Path

from PIL import Image, ImageDraw

STORE_SPECS: tuple[tuple[str, int, int], ...] = (
    ("StoreLogo.png", 50, 50),
    ("Square44x44Logo.png", 44, 44),
    ("Square150x150Logo.png", 150, 150),
    ("Wide310x150Logo.png", 310, 150),
    ("LargeTile.png", 310, 310),
)


def render_brand_tile(width: int, height: int) -> Image.Image:
    img = Image.new("RGBA", (width, height), (13, 19, 33, 255))
    draw = ImageDraw.Draw(img)

    # Subtle outer emerald frame
    pad = max(2, min(width, height) // 16)
    draw.rounded_rectangle(
        (pad, pad, width - 1 - pad, height - 1 - pad),
        radius=max(4, min(width, height) // 6),
        fill=(18, 28, 46, 255),
        outline=(16, 185, 129, 255),
        width=max(1, min(width, height) // 28),
    )

    # Stylized geometric DeepPanda emblem centered in the tile
    cx, cy = width // 2, height // 2
    r = max(8, int(min(width, height) * 0.28))

    # Ears
    ear_r = max(3, int(r * 0.38))
    for sign in (-1, 1):
        ex = cx + sign * int(r * 0.72)
        ey = cy - int(r * 0.68)
        draw.ellipse((ex - ear_r, ey - ear_r, ex + ear_r, ey + ear_r), fill=(16, 185, 129, 255))

    # Head circle
    draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(240, 249, 246, 255), outline=(16, 185, 129, 255), width=max(1, r // 10))

    # Eye patches
    eye_rx = max(2, int(r * 0.28))
    eye_ry = max(2, int(r * 0.22))
    for sign in (-1, 1):
        px = cx + sign * int(r * 0.40)
        py = cy - int(r * 0.10)
        draw.ellipse((px - eye_rx, py - eye_ry, px + eye_rx, py + eye_ry), fill=(15, 23, 42, 255))
        dot = max(1, eye_rx // 3)
        draw.ellipse((px - dot, py - dot, px + dot, py + dot), fill=(52, 211, 153, 255))

    # Nose
    nr = max(2, int(r * 0.14))
    ny = cy + int(r * 0.26)
    draw.ellipse((cx - nr, ny - nr // 2, cx + nr, ny + nr), fill=(15, 23, 42, 255))

    return img


def generate_all_assets(output_dir: Path) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for filename, w, h in STORE_SPECS:
        dest = output_dir / filename
        tile = render_brand_tile(w, h)
        tile.save(dest, format="PNG", optimize=True)
        written.append(dest)
    return written


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate Microsoft Store MSIX visual PNG assets.")
    parser.add_argument("--out", required=True, help="Output Assets directory path")
    args = parser.parse_args()
    files = generate_all_assets(Path(args.out).resolve())
    for f in files:
        print(f"Generated Store asset: {f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
