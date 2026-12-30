"""Small vector-style icons drawn directly on Tk canvases.

The application does not ship an icon font or a third-party image library, so
the minimalist line icons are drawn with Tk canvas primitives. Each icon fits
inside a square of ``size`` pixels and uses one accent colour.
"""

from __future__ import annotations

import tkinter as tk


def draw_icon(canvas: tk.Canvas, name: str, cx: float, cy: float, size: float, color: str, width: float | None = None) -> None:
    """Draw icon ``name`` centred at (cx, cy) with a bounding size of ``size``."""
    w = width if width is not None else max(1.4, size * 0.085)
    r = size / 2.0
    x0, y0, x1, y1 = cx - r, cy - r, cx + r, cy + r

    def p(nx: float, ny: float) -> tuple[float, float]:
        return (x0 + nx * size, y0 + ny * size)

    def line(*points: tuple[float, float], fill: str | None = None, close: bool = False) -> None:
        coords: list[float] = []
        for nx, ny in points:
            px, py = p(nx, ny)
            coords.extend((px, py))
        if close:
            coords.extend(coords[:2])
        canvas.create_line(*coords, fill=fill or color, width=w, capstyle=tk.ROUND, joinstyle=tk.ROUND)

    if name == "layers":
        for dy in (0.0, 0.22, 0.44):
            line((0.14, 0.34 + dy), (0.5, 0.12 + dy), (0.86, 0.34 + dy))
        line((0.14, 0.34), (0.5, 0.56), (0.86, 0.34))
        line((0.14, 0.56), (0.5, 0.78), (0.86, 0.56))
    elif name == "slashes":
        for dx in (0.0, 0.22, 0.44):
            line((0.12 + dx, 0.82), (0.5 + dx, 0.18))
    elif name == "shield_check":
        canvas.create_polygon(
            p(0.5, 0.07), p(0.84, 0.20), p(0.84, 0.50), p(0.76, 0.70),
            p(0.5, 0.92), p(0.24, 0.70), p(0.16, 0.50), p(0.16, 0.20),
            fill="#2A1D46", outline=color, width=w, smooth=True,
        )
        line((0.33, 0.50), (0.45, 0.62), (0.69, 0.37))
    elif name == "broom":
        line((0.68, 0.14), (0.36, 0.56))
        canvas.create_polygon(
            p(0.22, 0.56), p(0.50, 0.70), p(0.64, 0.88), p(0.30, 0.90), p(0.12, 0.72),
            fill="", outline=color, width=w, joinstyle=tk.ROUND,
        )
        line((0.26, 0.66), (0.30, 0.86))
        line((0.38, 0.66), (0.46, 0.84))
    elif name == "fingerprint":
        for inset, start, extent in ((0.0, 200, 250), (0.0, 340, 55), (0.14, 210, 230), (0.14, 335, 55), (0.28, 220, 180), (0.28, 40, 60)):
            inset_px = inset * size
            canvas.create_arc(
                x0 + inset_px, y0 + inset_px, x1 - inset_px, y1 - inset_px,
                start=start, extent=extent, style=tk.ARC, outline=color, width=w,
            )
        line((0.5, 0.38), (0.5, 0.68))
        line((0.36, 0.5), (0.36, 0.72))
        line((0.64, 0.5), (0.64, 0.66), (0.56, 0.84))
    elif name == "clock":
        canvas.create_oval(x0 + size * 0.1, y0 + size * 0.1, x1 - size * 0.1, y1 - size * 0.1, outline=color, width=w)
        line((0.5, 0.25), (0.5, 0.52), (0.68, 0.62))
    elif name == "gamepad":
        line((0.28, 0.32), (0.72, 0.32), (0.90, 0.62), (0.82, 0.78), (0.64, 0.68), (0.36, 0.68), (0.18, 0.78), (0.10, 0.62), (0.28, 0.32), close=True)
        line((0.34, 0.5), (0.34, 0.62))
        line((0.28, 0.56), (0.40, 0.56))
        canvas.create_oval(*p(0.62, 0.48), *p(0.68, 0.54), fill=color, outline=color)
        canvas.create_oval(*p(0.72, 0.58), *p(0.78, 0.64), fill=color, outline=color)
    elif name == "database":
        canvas.create_oval(x0 + size * 0.16, y0 + size * 0.10, x1 - size * 0.16, y0 + size * 0.34, outline=color, width=w)
        line((0.16, 0.22), (0.16, 0.78))
        line((0.84, 0.22), (0.84, 0.78))
        canvas.create_arc(x0 + size * 0.16, y0 + size * 0.64, x1 - size * 0.16, y0 + size * 0.90, start=180, extent=180, style=tk.ARC, outline=color, width=w)
        canvas.create_arc(x0 + size * 0.16, y0 + size * 0.40, x1 - size * 0.16, y0 + size * 0.66, start=180, extent=180, style=tk.ARC, outline=color, width=w)
    elif name == "gear":
        import math

        for i in range(8):
            angle = i * math.pi / 4
            cx1, cy1 = cx + math.cos(angle) * size * 0.34, cy + math.sin(angle) * size * 0.34
            cx2, cy2 = cx + math.cos(angle) * size * 0.45, cy + math.sin(angle) * size * 0.45
            canvas.create_line(cx1, cy1, cx2, cy2, fill=color, width=w * 1.5, capstyle=tk.ROUND)
        canvas.create_oval(x0 + size * 0.22, y0 + size * 0.22, x1 - size * 0.22, y1 - size * 0.22, outline=color, width=w)
        canvas.create_oval(x0 + size * 0.42, y0 + size * 0.42, x1 - size * 0.42, y1 - size * 0.42, outline=color, width=w * 0.7)
    elif name == "arrow_right":
        line((0.36, 0.20), (0.68, 0.50), (0.36, 0.80))
    elif name == "arrow_left":
        line((0.64, 0.20), (0.32, 0.50), (0.64, 0.80))
    elif name == "info":
        canvas.create_oval(x0 + size * 0.10, y0 + size * 0.10, x1 - size * 0.10, y1 - size * 0.10, outline=color, width=w)
        canvas.create_oval(*p(0.46, 0.28), *p(0.54, 0.36), fill=color, outline=color)
        line((0.5, 0.46), (0.5, 0.72))
    elif name == "warning":
        canvas.create_polygon(
            p(0.5, 0.10), p(0.94, 0.86), p(0.06, 0.86),
            fill="#3A2A10", outline=color, width=w, joinstyle=tk.ROUND,
        )
        line((0.5, 0.36), (0.5, 0.60))
        canvas.create_oval(*p(0.46, 0.70), *p(0.54, 0.78), fill=color, outline=color)
    elif name == "check":
        line((0.20, 0.52), (0.42, 0.74), (0.82, 0.28))
    elif name == "check_circle":
        canvas.create_oval(x0 + size * 0.08, y0 + size * 0.08, x1 - size * 0.08, y1 - size * 0.08, outline=color, width=w * 1.3)
        line((0.28, 0.52), (0.44, 0.68), (0.74, 0.34))
    elif name == "x":
        line((0.24, 0.24), (0.76, 0.76))
        line((0.76, 0.24), (0.24, 0.76))
    elif name == "x_circle":
        canvas.create_oval(x0 + size * 0.08, y0 + size * 0.08, x1 - size * 0.08, y1 - size * 0.08, outline=color, width=w * 1.2)
        line((0.32, 0.32), (0.68, 0.68))
        line((0.68, 0.32), (0.32, 0.68))
    elif name == "restore":
        canvas.create_arc(x0 + size * 0.16, y0 + size * 0.16, x1 - size * 0.16, y1 - size * 0.16, start=40, extent=260, style=tk.ARC, outline=color, width=w)
        line((0.20, 0.26), (0.34, 0.52), (0.56, 0.40))
    elif name == "trash":
        line((0.18, 0.28), (0.82, 0.28))
        line((0.38, 0.28), (0.40, 0.14), (0.60, 0.14), (0.62, 0.28))
        line((0.26, 0.28), (0.31, 0.86), (0.69, 0.86), (0.74, 0.28))
        line((0.42, 0.42), (0.43, 0.72))
        line((0.58, 0.42), (0.57, 0.72))
    elif name == "open":
        line((0.22, 0.56), (0.22, 0.82), (0.78, 0.82), (0.78, 0.56))
        line((0.50, 0.72), (0.50, 0.16))
        line((0.32, 0.34), (0.50, 0.16), (0.68, 0.34))
    elif name == "folder":
        line((0.10, 0.28), (0.22, 0.28), (0.32, 0.38), (0.90, 0.38), (0.90, 0.82), (0.10, 0.82), (0.10, 0.28), close=True)
    else:
        canvas.create_oval(x0 + size * 0.2, y0 + size * 0.2, x1 - size * 0.2, y1 - size * 0.2, outline=color, width=w)


def icon_widget(parent: tk.Misc, name: str, size: int, color: str, bg: str, *, pad: int = 0) -> tk.Canvas:
    """Return a canvas widget containing icon ``name``."""
    extent = size + pad * 2
    canvas = tk.Canvas(parent, width=extent, height=extent, bg=bg, highlightthickness=0, bd=0)
    draw_icon(canvas, name, extent / 2.0, extent / 2.0, size, color)
    return canvas
