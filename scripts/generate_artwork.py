"""Generate the bundled game artwork at several Windows DPI scales.

Developer tool only (not imported by the app, not bundled in the executable).
Requires Pillow (``pip install pillow``) and the Windows Segoe UI Black Italic
font; use the Rust source logo in ``scripts/artwork_sources/``.

Usage::

    python scripts/generate_artwork.py

Outputs ``card``, ``banner`` and ``logo`` PNGs for each game under
``src/hw_identity_sandbox/ui/assets/<game>/`` at 1x, 1.25x, 1.5x, 1.75x and 2x.
"""
from __future__ import annotations

import math
import random
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = Path(sys.argv[1]) if len(sys.argv) > 1 else ROOT / "src" / "hw_identity_sandbox" / "ui" / "assets"
SCALES = [(1.0, "1x"), (1.25, "1.25x"), (1.5, "1.5x"), (1.75, "1.75x"), (2.0, "2x")]
CARD = (330, 74)
BANNER = (1100, 220)
LOGO_BOX = (92, 22)
FONT_ITALIC_BLACK = r"C:\Windows\Fonts\seguibli.ttf"
RUST_LOGO_SRC = Path(__file__).resolve().parent / "artwork_sources" / "rust_logo.png"


def lerp(a, b, t):
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(len(a)))


def vertical_gradient(w, h, stops):
    img = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(img)
    stops = sorted(stops)
    for y in range(h):
        t = y / max(1, h - 1)
        c = stops[-1][1]
        for (p0, c0), (p1, c1) in zip(stops, stops[1:]):
            if p0 <= t <= p1:
                local = (t - p0) / max(1e-6, p1 - p0)
                c = lerp(c0, c1, local)
                break
        draw.line([(0, y), (w, y)], fill=c)
    return img


def add_glow(base: Image.Image, draw_fn, blur_radius: float) -> None:
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    draw_fn(ImageDraw.Draw(layer))
    layer = layer.filter(ImageFilter.GaussianBlur(blur_radius))
    base.alpha_composite(layer)


def add_grain(img: Image.Image, strength: float = 5.0, seed: int = 7) -> Image.Image:
    rng = random.Random(seed)
    w, h = img.size
    noise = Image.new("L", (w, h))
    noise.putdata([int(128 + rng.uniform(-strength, strength) * 4) for _ in range(w * h)])
    noise = noise.filter(ImageFilter.GaussianBlur(0.4))
    overlay = Image.merge("RGB", (noise, noise, noise))
    return Image.blend(img, overlay, 0.055)


def blurred_polygon(base: Image.Image, pts, fill, blur=0.0):
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    ImageDraw.Draw(layer).polygon(pts, fill=fill)
    if blur:
        layer = layer.filter(ImageFilter.GaussianBlur(blur))
    base.alpha_composite(layer)


def draw_pine(draw: ImageDraw.ImageDraw, cx, base_y, height, width, color, tiers=6):
    trunk_w = max(2, width * 0.10)
    draw.rectangle([cx - trunk_w / 2, base_y - height * 0.18, cx + trunk_w / 2, base_y], fill=color)
    for i in range(tiers):
        t0 = i / tiers
        t1 = (i + 1.3) / tiers
        y_top = base_y - height + height * 0.78 * t0
        y_bot = base_y - height * 0.10 - height * 0.66 * (1 - t1) * 0.35
        half = width * (0.18 + 0.62 * t1)
        draw.polygon([(cx, y_top), (cx - half, y_bot), (cx + half, y_bot)], fill=color)


def draw_shack(draw, x, base_y, w, h, color, roof, window_color, rng):
    draw.rectangle([x, base_y - h, x + w, base_y], fill=color)
    draw.polygon([(x - w * 0.08, base_y - h), (x + w * 0.12, base_y - h * 1.25), (x + w * 0.88, base_y - h * 1.25), (x + w * 1.08, base_y - h)], fill=roof)
    # Corrugated vertical lines
    for k in range(1, 5):
        xx = x + w * k / 5
        draw.line([(xx, base_y - h * 0.94), (xx, base_y - 2)], fill=lerp(color[:3], (0, 0, 0), 0.18), width=max(1, int(w * 0.012)))
    # Warm lit windows
    cols = rng.randint(1, max(1, int(w / 46)))
    for k in range(cols):
        ww = w * 0.105
        wh = h * 0.22
        wx = x + w * (0.18 + 0.52 * k / max(1, cols - 1) if cols > 1 else 0.36)
        wy = base_y - h * 0.62
        draw.rectangle([wx, wy, wx + ww, wy + wh], fill=window_color)
        draw.rectangle([wx + ww * 0.45, wy, wx + ww * 0.55, wy + wh], fill=lerp(window_color[:3], (0, 0, 0), 0.45))


def draw_robrun_scene(W, H, *, seed=3):
    rng = random.Random(seed)
    img = vertical_gradient(
        W, H,
        [
            (0.00, (18, 32, 54)),
            (0.28, (40, 70, 100)),
            (0.50, (112, 132, 146)),
            (0.63, (201, 158, 111)),
            (0.72, (222, 164, 104)),
            (1.00, (86, 56, 38)),
        ],
    ).convert("RGBA")
    horizon = int(H * 0.61)
    sun_x, sun_y = W * 0.77, horizon - H * 0.08

    # Sun glow and disk
    add_glow(img, lambda d: d.ellipse([sun_x - W * 0.16, sun_y - H * 0.30, sun_x + W * 0.16, sun_y + H * 0.30], fill=(255, 205, 130, 135)), H * 0.06)
    add_glow(img, lambda d: d.ellipse([sun_x - W * 0.035, sun_y - H * 0.085, sun_x + W * 0.035, sun_y + H * 0.085], fill=(255, 235, 190, 235)), H * 0.018)

    # Soft high clouds
    for cx, cy, rx, ry, a in [(0.18, 0.18, 0.24, 0.035, 75), (0.48, 0.11, 0.22, 0.030, 55), (0.86, 0.22, 0.18, 0.030, 70), (0.58, 0.30, 0.28, 0.022, 55)]:
        add_glow(img, lambda d, cx=cx, cy=cy, rx=rx, ry=ry, a=a: d.ellipse([W * (cx - rx), H * (cy - ry), W * (cx + rx), H * (cy + ry)], fill=(255, 235, 220, a)), H * 0.02)

    # Distant mesas and mountain ridges
    ridge_pts = [(0, horizon)]
    for i in range(25):
        x = W * i / 24
        peak = horizon - H * (0.055 + 0.05 * math.sin(i * 0.8 + 0.6) + 0.025 * math.sin(i * 2.1))
        ridge_pts.append((x, peak))
    ridge_pts += [(W, horizon), (0, horizon)]
    blurred_polygon(img, ridge_pts, (96, 88, 90, 225), H * 0.004)

    draw = ImageDraw.Draw(img, "RGBA")
    # Left mesa cluster
    left_mesa = [(0, horizon), (0, horizon - H * 0.17), (W * 0.06, horizon - H * 0.20), (W * 0.20, horizon - H * 0.205), (W * 0.245, horizon - H * 0.15), (W * 0.33, horizon - H * 0.135), (W * 0.38, horizon - H * 0.07), (W * 0.43, horizon)]
    draw.polygon(left_mesa, fill=(86, 70, 63, 255))
    left_face = [(0, horizon - H * 0.17), (W * 0.06, horizon - H * 0.20), (W * 0.20, horizon - H * 0.205), (W * 0.22, horizon - H * 0.10), (W * 0.08, horizon - H * 0.06), (0, horizon - H * 0.07)]
    draw.polygon(left_face, fill=(104, 79, 63, 255))
    draw.line([(0, horizon - H * 0.17), (W * 0.06, horizon - H * 0.20), (W * 0.20, horizon - H * 0.205)], fill=(214, 157, 108, 160), width=max(2, H // 220))

    # Right mesa cluster
    right_mesa = [(W, horizon), (W, horizon - H * 0.15), (W * 0.94, horizon - H * 0.19), (W * 0.82, horizon - H * 0.175), (W * 0.78, horizon - H * 0.11), (W * 0.70, horizon - H * 0.09), (W * 0.64, horizon)]
    draw.polygon(right_mesa, fill=(82, 68, 62, 255))
    right_face = [(W * 0.82, horizon - H * 0.175), (W * 0.94, horizon - H * 0.19), (W, horizon - H * 0.15), (W, horizon - H * 0.06), (W * 0.88, horizon - H * 0.08), (W * 0.77, horizon - H * 0.12)]
    draw.polygon(right_face, fill=(116, 84, 62, 255))
    draw.line([(W * 0.82, horizon - H * 0.175), (W * 0.94, horizon - H * 0.19), (W, horizon - H * 0.15)], fill=(224, 166, 110, 150), width=max(2, H // 220))

    base = horizon + H * 0.035
    # Settlement silhouettes on left and right, keeping center clean
    for specs in [
        (0.025, 0.085, 0.90), (0.105, 0.060, 0.65), (0.165, 0.075, 0.80), (0.245, 0.055, 0.58), (0.295, 0.040, 0.50),
        (0.735, 0.050, 0.56), (0.785, 0.070, 0.78), (0.855, 0.060, 0.70), (0.905, 0.075, 0.86),
    ]:
        x = W * specs[0]; w = W * specs[1]; h = H * specs[2] * 0.16
        draw_shack(draw, x, base, w, h, (56, 46, 43, 255), (39, 34, 34, 255), (240, 178, 88, 255), rng)
    # Water tower silhouette left
    wt_x = W * 0.115; wt_top = base - H * 0.25
    draw.rectangle([wt_x - W * 0.013, wt_top, wt_x + W * 0.013, wt_top + H * 0.055], fill=(48, 40, 38, 255))
    draw.polygon([(wt_x - W * 0.016, wt_top), (wt_x, wt_top - H * 0.035), (wt_x + W * 0.016, wt_top)], fill=(38, 32, 32, 255))
    for dx in (-0.010, 0.010):
        draw.line([(wt_x + W * dx, wt_top + H * 0.055), (wt_x + W * dx * 1.3, base)], fill=(46, 38, 36, 255), width=max(2, int(H * 0.008)))
    draw.line([(wt_x - W * 0.011, wt_top + H * 0.11), (wt_x + W * 0.012, wt_top + H * 0.08)], fill=(46, 38, 36, 255), width=max(1, int(H * 0.006)))
    # Power poles and wires
    for px in (0.33, 0.67):
        x = W * px
        draw.line([(x, base), (x + W * 0.003, base - H * 0.27)], fill=(45, 37, 35, 255), width=max(2, int(H * 0.009)))
        draw.line([(x - W * 0.016, base - H * 0.23), (x + W * 0.020, base - H * 0.23)], fill=(45, 37, 35, 255), width=max(1, int(H * 0.007)))
    draw.line([(W * 0.33, base - H * 0.23), (W * 0.5, base - H * 0.19), (W * 0.67, base - H * 0.23)], fill=(45, 37, 35, 120), width=max(1, int(H * 0.003)))

    # Dunes
    def dune(y_frac, amp, phase, color, opacity=255):
        pts = [(0, H)]
        for i in range(41):
            x = W * i / 40
            y = H * y_frac + H * amp * math.sin(i * 0.42 + phase) + H * amp * 0.4 * math.sin(i * 0.9 + phase * 2)
            pts.append((x, y))
        pts.append((W, H))
        draw.polygon(pts, fill=(*color, opacity))

    dune(0.68, 0.022, 0.2, (176, 127, 79))
    dune(0.76, 0.030, 1.4, (205, 150, 91))
    dune(0.85, 0.036, 2.3, (158, 105, 64))
    dune(0.94, 0.030, 0.8, (105, 68, 46))

    # Highlights on dune crests
    for y_frac, amp, phase, color in [(0.68, 0.022, 0.2, (232, 185, 130, 110)), (0.76, 0.030, 1.4, (244, 200, 140, 95))]:
        pts = []
        for i in range(41):
            x = W * i / 40
            y = H * y_frac + H * amp * math.sin(i * 0.42 + phase) + H * amp * 0.4 * math.sin(i * 0.9 + phase * 2)
            pts.append((x, y))
        draw.line(pts, fill=color, width=max(2, H // 180))

    # Small rocks and scrub near edges
    for _ in range(26):
        x = rng.choice([rng.uniform(0.0, 0.30), rng.uniform(0.70, 1.0)]) * W
        y = rng.uniform(0.84, 0.98) * H
        rw = rng.uniform(0.006, 0.015) * W
        rh = rw * rng.uniform(0.35, 0.55)
        draw.ellipse([x - rw, y - rh, x + rw, y + rh], fill=(72, 51, 39, 210))
    for _ in range(24):
        x = rng.choice([rng.uniform(0.02, 0.33), rng.uniform(0.67, 0.98)]) * W
        y = rng.uniform(0.86, 0.98) * H
        for k in range(4):
            dx = rng.uniform(-0.008, 0.008) * W
            draw.line([(x, y), (x + dx, y - H * rng.uniform(0.025, 0.055))], fill=(74, 58, 40, 190), width=max(1, H // 300))

    add_grain(img.convert("RGB"))
    img = img.convert("RGB")
    return img


def draw_rust_scene(W, H, *, seed=11):
    rng = random.Random(seed)
    img = vertical_gradient(
        W, H,
        [
            (0.00, (12, 19, 25)),
            (0.30, (27, 42, 49)),
            (0.56, (60, 76, 78)),
            (0.67, (138, 103, 76)),
            (0.78, (84, 72, 58)),
            (1.00, (22, 25, 26)),
        ],
    ).convert("RGBA")
    horizon = int(H * 0.64)
    glow_x, glow_y = W * 0.62, horizon - H * 0.05
    add_glow(img, lambda d: d.ellipse([glow_x - W * 0.22, glow_y - H * 0.22, glow_x + W * 0.22, glow_y + H * 0.22], fill=(214, 130, 74, 105)), H * 0.05)
    add_glow(img, lambda d: d.ellipse([glow_x - W * 0.05, glow_y - H * 0.09, glow_x + W * 0.05, glow_y + H * 0.10], fill=(244, 180, 112, 170)), H * 0.025)

    # Mist layers
    for cx, cy, rx, ry, a in [(0.22, 0.56, 0.32, 0.04, 80), (0.72, 0.51, 0.30, 0.035, 65), (0.5, 0.62, 0.5, 0.045, 70), (0.86, 0.42, 0.2, 0.025, 55)]:
        add_glow(img, lambda d, cx=cx, cy=cy, rx=rx, ry=ry, a=a: d.ellipse([W * (cx - rx), H * (cy - ry), W * (cx + rx), H * (cy + ry)], fill=(196, 205, 205, a)), H * 0.035)

    # Distant pine ridges
    def forest_ridge(base_frac, amp, color, seedv, step=14):
        rr = random.Random(seedv)
        layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        pts = [(0, H)]
        for i in range(step * 2 + 1):
            x = W * i / (step * 2)
            y = H * base_frac - H * amp * rr.uniform(0.2, 1.0) - H * amp * 0.4 * math.sin(i * 0.7)
            pts.append((x, y))
        pts.append((W, H))
        d.polygon(pts, fill=color)
        for _ in range(step):
            x = rr.uniform(0, W)
            base_y = H * base_frac + H * amp * 0.25
            hh = H * rr.uniform(0.12, 0.25)
            draw_pine(d, x, base_y, hh, hh * 0.42, color, tiers=5)
        img.alpha_composite(layer)

    forest_ridge(0.64, 0.09, (34, 52, 57, 200), 21, step=30)
    forest_ridge(0.68, 0.11, (24, 39, 44, 235), 22, step=24)

    draw = ImageDraw.Draw(img, "RGBA")
    base = horizon + H * 0.12

    # Rusted industrial outpost silhouette on the right
    # Warehouse
    wx, wy, ww = W * 0.70, base - H * 0.20, W * 0.22
    draw.rectangle([wx, wy, wx + ww, base], fill=(18, 23, 26, 255))
    # simple layered roof + wall
    draw.polygon([(wx, wy), (wx + ww * 0.5, wy - H * 0.09), (wx + ww, wy)], fill=(13, 17, 19, 255))
    draw.rectangle([wx, wy, wx + ww, base], fill=(18, 23, 26, 255))
    for k in range(1, 10):
        xx = wx + ww * k / 10
        draw.line([(xx, wy + 3), (xx, base - 2)], fill=(28, 35, 37, 255), width=max(1, H // 260))
    # lit windows and door
    for k in range(3):
        lx = wx + ww * (0.16 + 0.27 * k)
        ly = wy + H * 0.075
        lw, lh = ww * 0.085, H * 0.055
        draw.rectangle([lx, ly, lx + lw, ly + lh], fill=(224, 156, 76, 245))
        draw.line([(lx + lw / 2, ly), (lx + lw / 2, ly + lh)], fill=(73, 51, 34, 255), width=max(1, H // 300))
        add_glow(img, lambda d, lx=lx, ly=ly, lw=lw, lh=lh: d.rectangle([lx - lw * 0.4, ly - lh * 0.4, lx + lw * 1.4, ly + lh * 1.4], fill=(240, 160, 80, 60)), H * 0.02)
    # Tall chimney
    cx = W * 0.915; c_top = base - H * 0.42; c_w = W * 0.018
    draw.polygon([(cx - c_w * 0.8, base), (cx - c_w * 0.55, c_top), (cx + c_w * 0.55, c_top), (cx + c_w * 0.8, base)], fill=(16, 21, 24, 255))
    draw.rectangle([cx - c_w * 0.72, c_top, cx + c_w * 0.72, c_top + H * 0.018], fill=(36, 44, 46, 255))
    draw.rectangle([cx - c_w * 0.66, c_top + H * 0.16, cx + c_w * 0.66, c_top + H * 0.18], fill=(139, 78, 45, 235))
    draw.rectangle([cx - c_w * 0.6, c_top + H * 0.30, cx + c_w * 0.6, c_top + H * 0.32], fill=(139, 78, 45, 220))
    # Smoke/steam from chimney
    for k, (sx, sy, rx, ry, a) in enumerate([(0.0, -0.03, 0.035, 0.02, 55), (0.025, -0.075, 0.06, 0.028, 40), (0.055, -0.13, 0.085, 0.035, 28)]):
        add_glow(img, lambda d, sx=sx, sy=sy, rx=rx, ry=ry, a=a: d.ellipse([cx + W * (sx - rx), c_top + H * (sy - ry), cx + W * (sx + rx), c_top + H * (sy + ry)], fill=(180, 190, 192, a)), H * 0.03)

    # Left side: rusted truck/shack and pines, lower density
    draw.rectangle([W * 0.055, base - H * 0.055, W * 0.145, base + H * 0.005], fill=(20, 24, 26, 255))
    draw.rectangle([W * 0.075, base - H * 0.105, W * 0.128, base - H * 0.055], fill=(25, 30, 32, 255))
    draw.rectangle([W * 0.082, base - H * 0.096, W * 0.103, base - H * 0.072], fill=(38, 47, 50, 255))
    for wheel_x in (0.078, 0.132):
        draw.ellipse([W * wheel_x - H * 0.03, base - H * 0.022, W * wheel_x + H * 0.03, base + H * 0.038], fill=(12, 14, 15, 255))
    draw.rectangle([W * 0.155, base - H * 0.055, W * 0.177, base], fill=(36, 40, 38, 255))
    draw.rectangle([W * 0.152, base - H * 0.075, W * 0.180, base - H * 0.055], fill=(70, 45, 32, 255))

    # Mid trees in front
    for x_frac, h_frac, w_frac in [(0.02, 0.40, 0.072), (0.115, 0.24, 0.050), (0.205, 0.34, 0.066), (0.285, 0.22, 0.048), (0.955, 0.36, 0.070), (0.655, 0.24, 0.050), (0.605, 0.30, 0.058)]:
        draw_pine(draw, W * x_frac, base + H * 0.02, H * h_frac, W * w_frac, (12, 20, 22, 255))

    # Foreground ground
    ground = [(0, H)]
    for i in range(41):
        x = W * i / 40
        y = H * 0.82 + H * 0.035 * math.sin(i * 0.5 + 0.5) + H * 0.02 * math.sin(i * 1.3)
        ground.append((x, y))
    ground.append((W, H))
    draw.polygon(ground, fill=(15, 19, 20, 255))
    # Ground fog band
    add_glow(img, lambda d: d.ellipse([-W * 0.1, H * 0.72, W * 0.45, H * 0.86], fill=(126, 146, 148, 55)), H * 0.06)
    add_glow(img, lambda d: d.ellipse([W * 0.55, H * 0.74, W * 1.1, H * 0.88], fill=(126, 146, 148, 45)), H * 0.06)

    # Rust-orange grass tufts and stones in foreground, edges only
    draw = ImageDraw.Draw(img, "RGBA")
    for _ in range(40):
        x = rng.choice([rng.uniform(0.01, 0.24), rng.uniform(0.76, 0.99)]) * W
        y = rng.uniform(0.86, 0.98) * H
        colour = rng.choice([(128, 82, 48, 220), (86, 72, 46, 210), (55, 74, 62, 200)])
        for k in range(4):
            dx = rng.uniform(-0.009, 0.009) * W
            draw.line([(x, y), (x + dx, y - H * rng.uniform(0.035, 0.08))], fill=colour, width=max(1, H // 280))
    for _ in range(18):
        x = rng.choice([rng.uniform(0.01, 0.28), rng.uniform(0.72, 0.99)]) * W
        y = rng.uniform(0.90, 0.99) * H
        rw = rng.uniform(0.007, 0.016) * W
        draw.ellipse([x - rw, y - rw * 0.42, x + rw, y + rw * 0.42], fill=(32, 35, 35, 230))

    return add_grain(img.convert("RGB"), 5.5, seed=13)


def draw_traveler(draw: ImageDraw.ImageDraw, cx, top, h, W):
    """Original lone-traveler silhouette seen from behind, with warm rim light."""
    dark = (25, 27, 32, 255)
    boot = (15, 15, 18, 255)
    jacket = (33, 43, 51, 255)
    jacket_dark = (23, 31, 38, 255)
    pack = (66, 49, 38, 255)
    pack_dark = (43, 33, 27, 255)
    skin = (48, 39, 35, 255)
    rim = (231, 160, 96, 230)
    w = h * 0.36
    bottom = top + h
    hip_y = top + h * 0.57
    hem_y = top + h * 0.66
    # Boots and legs
    draw.polygon([(cx - w * 0.28, hip_y), (cx - w * 0.04, hip_y), (cx - w * 0.10, bottom - h * 0.075), (cx - w * 0.31, bottom - h * 0.075)], fill=dark)
    draw.polygon([(cx + w * 0.04, hip_y), (cx + w * 0.28, hip_y), (cx + w * 0.31, bottom - h * 0.075), (cx + w * 0.10, bottom - h * 0.075)], fill=dark)
    draw.rounded_rectangle([cx - w * 0.39, bottom - h * 0.095, cx - w * 0.02, bottom], radius=h * 0.038, fill=boot)
    draw.rounded_rectangle([cx + w * 0.02, bottom - h * 0.095, cx + w * 0.39, bottom], radius=h * 0.038, fill=boot)
    draw.line([(cx + w * 0.27, hip_y + h * 0.06), (cx + w * 0.31, bottom - h * 0.12)], fill=rim, width=max(1, int(h * 0.012)))
    draw.line([(cx - w * 0.27, hip_y + h * 0.06), (cx - w * 0.30, bottom - h * 0.12)], fill=(70, 85, 94, 160), width=max(1, int(h * 0.009)))
    # Long coat / torso
    shoulders = top + h * 0.19
    draw.polygon([(cx - w * 0.40, shoulders), (cx + w * 0.40, shoulders), (cx + w * 0.35, hip_y), (cx + w * 0.38, hem_y), (cx + w * 0.03, hem_y), (cx, hip_y), (cx - w * 0.03, hem_y), (cx - w * 0.38, hem_y), (cx - w * 0.35, hip_y)], fill=jacket)
    draw.polygon([(cx - w * 0.38, hem_y), (cx - w * 0.03, hem_y), (cx, hip_y), (cx - w * 0.20, hip_y)], fill=jacket_dark)
    # Arms and shoulders
    draw.polygon([(cx - w * 0.40, shoulders + h * 0.005), (cx - w * 0.53, shoulders + h * 0.045), (cx - w * 0.49, hip_y + h * 0.03), (cx - w * 0.34, hip_y)], fill=jacket)
    draw.polygon([(cx + w * 0.40, shoulders + h * 0.005), (cx + w * 0.53, shoulders + h * 0.045), (cx + w * 0.49, hip_y + h * 0.03), (cx + w * 0.34, hip_y)], fill=jacket)
    draw.line([(cx + w * 0.50, shoulders + h * 0.06), (cx + w * 0.47, hip_y + h * 0.015)], fill=rim, width=max(1, int(h * 0.010)))
    # Head with broad-brim hat
    hx, hy = cx, top + h * 0.098
    draw.ellipse([hx - h * 0.068, hy - h * 0.078, hx + h * 0.068, hy + h * 0.088], fill=skin)
    draw.pieslice([hx - h * 0.075, hy - h * 0.112, hx + h * 0.075, hy + h * 0.048], 180, 360, fill=(27, 27, 31, 255))
    draw.rounded_rectangle([hx - h * 0.112, hy - h * 0.060, hx + h * 0.112, hy - h * 0.018], radius=h * 0.022, fill=(31, 31, 35, 255))
    draw.arc([hx - h * 0.068, hy - h * 0.078, hx + h * 0.068, hy + h * 0.088], 292, 38, fill=rim, width=max(1, int(h * 0.012)))
    draw.arc([hx - h * 0.072, hy - h * 0.112, hx + h * 0.072, hy + h * 0.02], 285, 350, fill=(94, 66, 48, 200), width=max(1, int(h * 0.012)))
    # Large expedition backpack with bedroll and side pocket
    px0 = cx - w * 0.32; px1 = cx + w * 0.34
    py0 = top + h * 0.185; py1 = top + h * 0.515
    draw.rounded_rectangle([px0, py0, px1, py1], radius=h * 0.058, fill=pack)
    draw.rounded_rectangle([px0 + w * 0.20, py0 + h * 0.04, px1 - w * 0.16, py0 + h * 0.135], radius=h * 0.025, fill=pack_dark)
    draw.rounded_rectangle([px0 + w * 0.09, py1 - h * 0.155, px1 - w * 0.07, py1 - h * 0.03], radius=h * 0.036, fill=pack_dark)
    draw.rounded_rectangle([px0 - w * 0.08, py0 - h * 0.082, px1 + w * 0.08, py0 - h * 0.010], radius=h * 0.036, fill=(91, 70, 48, 255))
    draw.ellipse([px0 - w * 0.08, py0 - h * 0.082, px0 + w * 0.03, py0 - h * 0.010], fill=(116, 90, 60, 255))
    draw.ellipse([px1 - w * 0.015, py0 - h * 0.082, px1 + w * 0.08, py0 - h * 0.010], fill=(70, 53, 37, 255))
    draw.line([(px1 - w * 0.025, py0 + h * 0.02), (px1 - w * 0.025, py1 - h * 0.025)], fill=rim, width=max(1, int(h * 0.013)))
    draw.line([(px0 + w * 0.16, py0), (px0 + w * 0.11, py1)], fill=(29, 24, 22, 220), width=max(1, int(h * 0.017)))
    draw.line([(px0 + w * 0.48, py0), (px0 + w * 0.52, py1)], fill=(29, 24, 22, 220), width=max(1, int(h * 0.017)))
    for sx in (px0 + w * 0.04, px1 - w * 0.15):
        draw.line([(sx, py0 - h * 0.078), (sx, py0 + h * 0.006)], fill=(39, 30, 24, 255), width=max(1, int(h * 0.014)))
    # Hanging canteen on the left hip
    draw.rounded_rectangle([cx - w * 0.49, hip_y - h * 0.015, cx - w * 0.37, hip_y + h * 0.060], radius=h * 0.02, fill=(48, 48, 46, 255))
    draw.rectangle([cx - w * 0.45, hip_y - h * 0.035, cx - w * 0.41, hip_y - h * 0.015], fill=(72, 56, 42, 255))


def wordmark_layer(word: str, target_h: int, tracking: float, *, space_scale: float = 0.40) -> Image.Image:
    """Render a crisp word with tracking onto a transparent layer, cropped to its ink."""
    font_path = FONT_ITALIC_BLACK
    size = max(12, int(target_h * 1.4))
    for _ in range(4):
        font = ImageFont.truetype(font_path, size)
        bbox = font.getbbox(word)
        ink_h = max(1, bbox[3] - bbox[1])
        size = max(8, int(round(size * target_h / ink_h)))
    font = ImageFont.truetype(font_path, size)
    pad = size
    tmp = Image.new("L", (size * (len(word) + 3), size * 3), 0)
    d = ImageDraw.Draw(tmp)
    x = pad
    for ch in word:
        if ch == " ":
            x += font.getlength(" ") * space_scale
            continue
        d.text((x, pad), ch, font=font, fill=255)
        x += font.getlength(ch) + tracking
    bbox = tmp.getbbox()
    mask = tmp.crop(bbox)
    w, h = mask.size
    grad = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for y in range(h):
        t = y / max(1, h - 1)
        col = (255, 255, 255) if t < 0.45 else lerp((255, 255, 255), (216, 221, 233), (t - 0.45) / 0.55)
        gd.line([(0, y), (w, y)], fill=(*col, 255))
    grad.putalpha(mask)
    return grad


def paste_wordmark(scene: Image.Image, cx: int, cy: int, target_h: int, *, max_width: int, split_with=None, shadow=True, color_alpha=255):
    """Paste one word, or split ROB/RUN around a centered gap, onto the scene."""
    tracking = target_h * 0.012
    if split_with is None:
        layer = wordmark_layer("ROB RUN", target_h, tracking)
        if layer.width > max_width:
            scale = max_width / layer.width
            layer = layer.resize((max_width, max(1, int(layer.height * scale))), Image.LANCZOS)
        x = int(cx - layer.width / 2); y = int(cy - layer.height / 2)
        paste_layer(scene, layer, x, y, shadow=shadow, shadow_alpha=160)
        return layer
    gap = split_with
    w1 = wordmark_layer("ROB", target_h, tracking)
    w2 = wordmark_layer("RUN", target_h, tracking)
    total = w1.width + gap + w2.width
    if total > max_width:
        factor = max_width / total
        target_h = max(8, int(target_h * factor))
        w1 = wordmark_layer("ROB", target_h, tracking)
        w2 = wordmark_layer("RUN", target_h, tracking)
        total = w1.width + gap + w2.width
    left = int(cx - total / 2)
    y1 = int(cy - w1.height / 2)
    paste_layer(scene, w1, left, y1, shadow=shadow, shadow_alpha=160)
    paste_layer(scene, w2, left + w1.width + gap, int(cy - w2.height / 2), shadow=shadow, shadow_alpha=160)
    return w1, w2


def paste_layer(scene: Image.Image, layer: Image.Image, x: int, y: int, *, shadow=True, shadow_alpha=150, shadow_offset=None, blur=None):
    if shadow:
        off = shadow_offset if shadow_offset is not None else (0, max(1, layer.height // 16))
        alpha = layer.getchannel("A")
        sh = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        sh.putalpha(alpha.point(lambda v: int(v * shadow_alpha / 255)))
        radius = blur if blur is not None else max(2, layer.height * 0.055)
        sh = sh.filter(ImageFilter.GaussianBlur(radius))
        scene.alpha_composite(sh, (max(0, x + off[0]), max(0, y + off[1])))
        scene.alpha_composite(sh, (max(0, x - off[0]), max(0, y + off[1])))
        scene.alpha_composite(sh, (max(0, x), max(0, y + off[1] * 2)))
    scene.alpha_composite(layer, (max(0, x), max(0, y)))


def compose_robrun(logical_w, logical_h, kind):
    S = 4
    W, H = logical_w * S, logical_h * S
    scene = draw_robrun_scene(W, H, seed=3 if kind == "banner" else 5).convert("RGBA")
    draw = ImageDraw.Draw(scene, "RGBA")
    # Centered lone traveler
    th_char = int(H * (0.78 if kind == "banner" else 0.76))
    draw_traveler(draw, int(W * 0.5), int(H * 0.075), th_char, W)
    # Split wordmark around traveler
    text_h = int(H * (0.50 if kind == "banner" else 0.50))
    gap = max(int(text_h * 1.26), int(th_char * 0.30 * 1.70))
    max_width = int(W * (0.78 if kind == "banner" else 0.90))
    paste_wordmark(scene, int(W * 0.5), int(H * 0.49), text_h, max_width=max_width, split_with=gap)
    # Subtle bottom vignette to seat artwork on dark UI
    vig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vig)
    for i in range(10):
        a = int(55 * (i / 10) ** 1.6)
        vd.rectangle([0, H - H * 0.16 + i * H * 0.016, W, H], fill=(5, 7, 12, a))
    scene.alpha_composite(vig)
    return scene.convert("RGB")


def compose_rust(logical_w, logical_h, kind):
    S = 4
    W, H = logical_w * S, logical_h * S
    scene = draw_rust_scene(W, H, seed=11 if kind == "banner" else 15).convert("RGBA")
    # Soft center vignette so the logo stays readable; scene remains visible
    add_glow(scene, lambda d: d.ellipse([W * 0.26, H * 0.14, W * 0.74, H * 0.86], fill=(7, 11, 14, 118)), H * 0.08)
    logo = Image.open(RUST_LOGO_SRC).convert("RGBA")
    bbox = logo.getbbox()
    logo = logo.crop(bbox)
    target_h = int(H * (0.52 if kind == "banner" else 0.62))
    ratio = logo.width / logo.height
    if target_h * ratio > W * (0.46 if kind == "banner" else 0.66):
        target_h = int(W * (0.46 if kind == "banner" else 0.66) / ratio)
    tw = max(1, int(target_h * ratio))
    logo = logo.resize((tw, target_h), Image.LANCZOS)
    paste_layer(scene, logo, int(W / 2 - tw / 2), int(H * 0.5 - target_h / 2), shadow=True, shadow_alpha=145, blur=H * 0.02)
    # Bottom vignette
    vig = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vig)
    for i in range(10):
        a = int(50 * (i / 10) ** 1.6)
        vd.rectangle([0, H - H * 0.16 + i * H * 0.016, W, H], fill=(4, 7, 10, a))
    scene.alpha_composite(vig)
    return scene.convert("RGB")


def compact_logo(game: str):
    S = 4
    W, H = LOGO_BOX[0] * S, LOGO_BOX[1] * S
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if game == "robrun":
        word = wordmark_layer("ROB RUN", int(H * 0.84), tracking=H * 0.02)
        if word.width > W * 0.94:
            scale = W * 0.94 / word.width
            word = word.resize((int(word.width * scale), int(word.height * scale)), Image.LANCZOS)
        layer.alpha_composite(word, ((W - word.width) // 2, (H - word.height) // 2))
    else:
        logo = Image.open(RUST_LOGO_SRC).convert("RGBA")
        logo = logo.crop(logo.getbbox())
        th = int(H * 0.88)
        tw = int(round(logo.width / logo.height * th))
        if tw > W * 0.96:
            tw = int(W * 0.96); th = int(round(tw * logo.height / logo.width))
        logo = logo.resize((tw, th), Image.LANCZOS)
        layer.alpha_composite(logo, ((W - tw) // 2, (H - th) // 2))
    return layer


def save_variants(img: Image.Image, base: Path, logical: tuple[int, int], prefix: str):
    base.mkdir(parents=True, exist_ok=True)
    # img is 4x logical master (or a transparent logo master at 4x logical box)
    for scale, tag in SCALES:
        tw = max(1, int(round(logical[0] * scale)))
        th = max(1, int(round(logical[1] * scale)))
        out = img.resize((tw, th), Image.LANCZOS) if img.size != (tw, th) else img
        path = base / f"{prefix}@{tag}.png"
        if prefix == "logo":
            out.save(path, optimize=True)
        else:
            out.save(path, optimize=True)
        print(path.name, out.size, path.stat().st_size)


def main():
    for game in ("robrun", "rust"):
        gdir = OUT / game
        for kind, logical in (("card", CARD), ("banner", BANNER)):
            master = compose_robrun(logical[0], logical[1], kind) if game == "robrun" else compose_rust(logical[0], logical[1], kind)
            save_variants(master, gdir, logical, kind)
        save_variants(compact_logo(game), gdir, LOGO_BOX, "logo")
    print(f"Artwork written to {OUT}")


if __name__ == "__main__":
    main()
