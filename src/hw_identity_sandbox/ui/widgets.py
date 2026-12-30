"""Small reusable Tk widgets for the redesigned interface."""

from __future__ import annotations

import tkinter as tk


class RoundedCard(tk.Frame):
    """A panel with slightly rounded corners, thin border and an inner body."""

    def __init__(
        self,
        parent: tk.Misc,
        *,
        fill: str,
        border: str,
        outer_bg: str,
        radius: int = 10,
        padx: int = 14,
        pady: int = 12,
        min_height: int | None = None,
        width: int | None = None,
    ) -> None:
        super().__init__(parent, bg=outer_bg, highlightthickness=0, bd=0)
        self._fill = fill
        self._border = border
        self._outer_bg = outer_bg
        self._radius = radius
        self._padx = padx
        self._pady = pady
        self._min_height = min_height
        self.canvas = tk.Canvas(
            self, bg=outer_bg, highlightthickness=0, bd=0,
            height=min_height or 1, width=width or 1,
        )
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self.canvas, bg=fill)
        self._window = self.canvas.create_window(padx, pady, anchor="nw", window=self.body)
        self._drawn_size = (0, 0)
        self._sync_after: str | None = None
        self.canvas.bind("<Configure>", lambda _e: self._sync())
        self.body.bind("<Configure>", lambda _e: self._schedule_sync())
        self.bind("<Destroy>", self._on_destroy, add="+")

    def _on_destroy(self, event) -> None:
        if event.widget is self and self._sync_after is not None:
            try:
                self.after_cancel(self._sync_after)
            except tk.TclError:
                pass
            self._sync_after = None

    def _schedule_sync(self) -> None:
        if self._sync_after is not None:
            return
        try:
            self._sync_after = self.after_idle(self._run_sync)
        except tk.TclError:
            self._sync_after = None

    def _run_sync(self) -> None:
        self._sync_after = None
        try:
            self._sync()
        except tk.TclError:
            pass

    def _draw(self, w: int, h: int) -> None:
        if (w, h) == self._drawn_size:
            return
        self._drawn_size = (w, h)
        self.canvas.delete("cardshape")
        r = max(1, min(self._radius, w // 2, h // 2))
        wf, hf = float(w), float(h)
        # Fill: two rectangles plus four corner ovals.
        self.canvas.create_rectangle(r, 0, w - r, h, fill=self._fill, outline="", tags=("cardshape", "cardfill"))
        self.canvas.create_rectangle(0, r, w, h - r, fill=self._fill, outline="", tags=("cardshape", "cardfill"))
        for x0, y0, x1, y1 in (
            (0, 0, 2 * r, 2 * r), (w - 2 * r, 0, w, 2 * r),
            (w - 2 * r, h - 2 * r, w, h), (0, h - 2 * r, 2 * r, h),
        ):
            self.canvas.create_oval(x0, y0, x1, y1, fill=self._fill, outline="", tags=("cardshape", "cardfill"))
        # Border thickness follows the DPI-scaled corner radius so outlines
        # stay visually equal on 100%-200% Windows display scaling.
        border = self._border
        width = max(1, int(round(self._radius / 10.0))) if self._radius > 10 else 1
        p = width / 2.0
        arc = 2 * r - p
        self.canvas.create_arc(p, p, arc, arc, start=90, extent=90, style=tk.ARC, outline=border, width=width, tags=("cardshape", "cardborder"))
        self.canvas.create_arc(w - arc, p, w - p, arc, start=0, extent=90, style=tk.ARC, outline=border, width=width, tags=("cardshape", "cardborder"))
        self.canvas.create_arc(w - arc, h - arc, w - p, h - p, start=270, extent=90, style=tk.ARC, outline=border, width=width, tags=("cardshape", "cardborder"))
        self.canvas.create_arc(p, h - arc, arc, h - p, start=180, extent=90, style=tk.ARC, outline=border, width=width, tags=("cardshape", "cardborder"))
        self.canvas.create_line(r, p, w - r, p, fill=border, width=width, tags=("cardshape", "cardborder"))
        self.canvas.create_line(r, hf - p, w - r, hf - p, fill=border, width=width, tags=("cardshape", "cardborder"))
        self.canvas.create_line(p, r, p, h - r, fill=border, width=width, tags=("cardshape", "cardborder"))
        self.canvas.create_line(wf - p, r, wf - p, h - r, fill=border, width=width, tags=("cardshape", "cardborder"))
        # Keep the embedded body above the painted card background.
        self.canvas.tag_raise(self._window)

    def _sync(self) -> None:
        cw = self.canvas.winfo_width()
        if cw <= 1:
            try:
                cw = int(float(self.canvas.cget("width")))
            except (tk.TclError, ValueError):
                cw = 1
        body_w = max(1, cw - 2 * self._padx)
        self.canvas.itemconfigure(self._window, width=body_w)
        needed = self.body.winfo_reqheight() + 2 * self._pady
        if self._min_height:
            needed = max(needed, self._min_height)
        needed = max(1, needed)
        try:
            current = int(float(self.canvas.cget("height")))
        except (tk.TclError, ValueError):
            current = 0
        if current != needed:
            self.canvas.configure(height=needed)
        self._draw(cw, needed)

    def set_border(self, color: str) -> None:
        if color == self._border:
            return
        self._border = color
        try:
            self.canvas.itemconfigure("cardborder", outline=color)
        except tk.TclError:
            pass

    def set_fill(self, color: str) -> None:
        if color == self._fill:
            return
        self._fill = color
        try:
            self.canvas.itemconfigure("cardfill", fill=color)
            self.body.configure(bg=color)
        except tk.TclError:
            pass

    def set_colors(self, fill: str, border: str) -> None:
        self.set_fill(fill)
        self.set_border(border)

    def refresh(self) -> None:
        """Repaint every card primitive (used after colours change while hidden)."""
        self._drawn_size = (0, 0)
        self._sync()

