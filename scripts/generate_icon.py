"""Generate the local application icon (development-only Pillow script).

The icon is original artwork: the app's purple "layers" mark on a dark rounded
tile. It is written as a multi-size Windows ICO used both for the executable
resource and for the Tk window icon. Pillow is not a runtime or build dependency.
"""

from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "hw_identity_sandbox" / "resources" / "app.ico"
SIZES = (256, 128, 64, 48, 32, 24, 16)

BG = "#15151B"
BORDER = "#7C5CDB"
INNER = "#241D3A"
MARK_TOP = "#C3B0FF"
MARK_MID = "#A98CFA"
MARK_LOW = "#8E6BE8"


def draw_master(size: int = 1024) -> Image.Image:
    scale = size / 1024.0
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)

    def s(v: float) -> int:
        return round(v * scale)

    # Dark rounded tile with a purple border and a subtle inner plate.
    d.rounded_rectangle((s(56), s(56), s(968), s(968)), radius=s(212), fill=BG, outline=BORDER, width=s(34))
    d.rounded_rectangle((s(132), s(132), s(892), s(892)), radius=s(150), fill=INNER)
    d.rounded_rectangle((s(132), s(132), s(892), s(892)), radius=s(150), outline="#32254F", width=s(10))

    # Layers mark from ui/icons.py, scaled up with round caps and joins.
    x0, y0, mark = 200.0, 182.0, 624.0
    stroke = 72.0

    def pt(nx: float, ny: float) -> tuple[int, int]:
        return (s(x0 + nx * mark), s(y0 + ny * mark))

    def chevron(points: list[tuple[float, float]], color: str) -> None:
        coords = [pt(nx, ny) for nx, ny in points]
        d.line(coords, fill=color, width=s(stroke), joint="curve")
        r = stroke / 2.0
        for cx, cy in coords:
            d.ellipse((cx - s(r), cy - s(r), cx + s(r), cy + s(r)), fill=color)

    # Three stacked layers, top to bottom, with slight brightness steps.
    chevron([(0.15, 0.34), (0.50, 0.13), (0.85, 0.34)], MARK_TOP)
    chevron([(0.15, 0.54), (0.50, 0.33), (0.85, 0.54)], MARK_MID)
    chevron([(0.15, 0.74), (0.50, 0.53), (0.85, 0.74)], MARK_LOW)
    return img


def main() -> int:
    master = draw_master()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    # Pillow builds every ICO size from the high-resolution master.
    master.save(OUT, format="ICO", sizes=[(n, n) for n in SIZES])
    print(f"Wrote {OUT} ({OUT.stat().st_size} bytes)")
    if len(sys.argv) > 1:
        preview = Path(sys.argv[1])
        master.resize((256, 256), Image.Resampling.LANCZOS).save(preview)
        print(f"Wrote preview {preview}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
