"""Tkinter interface for Hardware Identity Sandbox.

The interface is deliberately thin: all rules live in SandboxService. The UI
only renders state, asks for confirmation on destructive actions, and runs
slow read-only system checks on a background thread.
"""

from __future__ import annotations

import ctypes
import os
import queue
import sys
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from .. import APP_NAME, __version__
from ..backup_crypto import encryption_available, passphrase_encryption_available
from ..capabilities import HostCapabilities, MockCapabilityProvider, vtpm_readiness_reason
from ..cleaner import (
    GROUP_LABELS,
    GROUP_ROBRUN,
    GROUP_RUST,
    GROUP_SANDBOX,
    BackupRecord,
    CleanerCancelled,
    CleanerError,
    CleanerService,
    CleanupCandidate,
    ScanResult,
    format_bytes,
)
from ..compatibility import FAIL, INFO, PASS, WARN, CheckResult, overall_status, summarize_checks
from ..diagnostics import shorten_session_id
from ..errors import SandboxError
from ..inventory import MockInventoryProvider
from ..models import Lifetime, clean_name, parse_utc, simulated_values
from ..service import SandboxService
from . import theme as T
from .flow import FlowMixin
from .icons import draw_icon
from .widgets import RoundedCard

_SCALE = 1.0


def S(value: float) -> int:
    """Scale a logical pixel value for the current display DPI."""
    return max(1, int(round(value * _SCALE)))


def font(size: int = 10, weight: str = "normal", family: str = T.FONT) -> tuple[str, int, str]:
    return (family, size, weight) if weight != "normal" else (family, size)


def _format_local(iso_timestamp: str) -> str:
    try:
        return parse_utc(iso_timestamp).astimezone().strftime("%d %b %Y, %H:%M")
    except (TypeError, ValueError):
        return iso_timestamp or "unknown"


def _resource_path(*parts: str) -> Path:
    """Resolve a bundled resource in a one-file build or a source checkout."""
    bundled = Path(getattr(sys, "_MEIPASS", "")) / "hw_identity_sandbox" / "resources"
    local = Path(__file__).resolve().parents[1] / "resources"
    for root in (bundled, local):
        candidate = root.joinpath(*parts)
        if candidate.is_file():
            return candidate
    return local.joinpath(*parts)


_BUTTON_STYLES = {
    "primary": {"bg": T.PURPLE, "fg": "#FFFFFF", "active_bg": T.PURPLE_DARK, "border": T.PURPLE},
    "secondary": {"bg": T.SUBTLE_BG, "fg": T.TEXT, "active_bg": T.PURPLE_BG, "border": T.BORDER},
    "danger": {"bg": T.SUBTLE_BG, "fg": T.RED_BRIGHT, "active_bg": T.RED_BG, "border": T.BORDER},
}


def enable_dpi_awareness() -> None:
    """Ask Windows for crisp, DPI-aware rendering before Tk starts."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # System DPI aware
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class SandboxApp(FlowMixin, tk.Tk):
    """Main window."""

    def __init__(self, service: SandboxService, *, mock_mode: bool = False, cleaner: CleanerService | None = None) -> None:
        super().__init__()
        global _SCALE
        self.service = service
        self.logger = service.logger
        self.mock_mode = mock_mode
        self.cleaner = cleaner or CleanerService(service.data_dir, sandbox_service=service)
        self.service.cleaner = self.cleaner
        self._scale = max(1.0, self.winfo_fpixels("1i") / 96.0)
        _SCALE = self._scale

        self._rendering = False
        self._closing = False
        self._system_worker_running = False
        self._physical_selected_key: str | None = None
        self._saved_selected_id: str | None = None
        self._saved_backups: list = []
        self._compat_selected_id: str | None = None
        self._cleaner_plan: ScanResult | None = None
        self._cleaner_selected_id: str | None = None
        self._cleaner_busy = False
        self._cleaner_scanning = False
        self._cleaner_cancellable = False
        self._cleaner_job_label = ""
        self._cleaner_cancel_event: threading.Event | None = None
        self._cleaner_backups: list[BackupRecord] = []
        self._backup_window: tk.Toplevel | None = None
        self._bm_tree: ttk.Treeview | None = None
        self._bm_policy_vars: dict[str, tk.StringVar] = {}
        self._bm_encrypt_var = tk.BooleanVar(value=False)
        self._cleaner_backup_window: tk.Toplevel | None = None
        self._cb_tree: ttk.Treeview | None = None
        self._cb_detail: tk.Text | None = None
        self._cb_status_var = tk.StringVar(value="")
        self._cb_status_sticky: str | None = None
        self._cb_buttons: dict[str, tk.Button] = {}
        self._folder_window: tk.Toplevel | None = None
        self._folder_tree: ttk.Treeview | None = None
        self._folder_rows: list[tuple[str, Path]] = []
        self._folder_buttons: dict[str, tk.Button] = {}
        self._folder_status_var = tk.StringVar(value="")
        self._toast_seq = 0
        self.current_page = "home"
        self._init_flow_state()

        self.title(f"{APP_NAME}{' - Mock data' if mock_mode else ''}")
        self.configure(bg=T.BG)
        try:
            icon = _resource_path("app.ico")
            if icon.is_file():
                self.iconbitmap(str(icon))
                self.iconbitmap(default=str(icon))
        except tk.TclError:
            pass
        self._restoring_frameless = False
        self._footer_toast: tuple[str, str] | None = None
        try:
            self.overrideredirect(True)
        except tk.TclError:
            pass
        self._set_geometry()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self._init_vars()
        self._init_styles()
        self._build_layout()
        self._show_page("home")
        self.refresh_all()
        self.report_callback_exception = self._handle_callback_exception
        startup_notes = list(getattr(service, "startup_notes", []) or [])
        if startup_notes:
            self._toast(f"Session recovery: {startup_notes[0]}")
        self._initial_refresh_id = self.after(120, lambda: self._system_refresh_async(False))
        self.after(80, self._apply_appwindow_style)

    # ------------------------------------------------------------------ setup
    def _set_geometry(self) -> None:
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        width = min(S(1160), max(S(900), screen_w - S(60)))
        height = min(S(740), max(S(680), screen_h - S(90)))
        x = max(0, (screen_w - width) // 2)
        y = max(0, (screen_h - height) // 2 - S(10))
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.minsize(min(S(1040), screen_w - S(40)), min(S(680), screen_h - S(90)))
        self._window_geometry = f"{width}x{height}+{x}+{y}"

    def _init_vars(self) -> None:
        self.toast_var = tk.StringVar(value="")
        self.env_status_var = tk.StringVar(value="")
        self.env_session_var = tk.StringVar(value="")
        self.env_hint_var = tk.StringVar(value="")

        self.physical_subtitle_var = tk.StringVar(value="")
        self.physical_source_var = tk.StringVar(value="")
        self.physical_footer_var = tk.StringVar(value="")

        self.sim_title_var = tk.StringVar(value="")
        self.empty_title_var = tk.StringVar(value="")
        self.empty_body_var = tk.StringVar(value="")
        self.name_var = tk.StringVar(value="")
        self.tpm_var = tk.BooleanVar(value=False)
        self.tpm_detail_var = tk.StringVar(value="")
        self.lifetime_var = tk.StringVar(value="")

        self.saved_count_var = tk.StringVar(value="")
        self.compat_overall_var = tk.StringVar(value="")
        self.compat_counts_var = tk.StringVar(value="")
        self.compat_tpm_title_var = tk.StringVar(value="Virtual TPM plan")
        self.compat_tpm_detail_var = tk.StringVar(value="")
        self.compat_tpm_badge_var = tk.StringVar(value="NO PROFILE")
        self.compat_detail_var = tk.StringVar(value="")

        self.cleaner_rust_var = tk.BooleanVar(value=True)
        self.cleaner_robrun_var = tk.BooleanVar(value=True)
        self.cleaner_sandbox_var = tk.BooleanVar(value=True)
        self.cleaner_rust_status_var = tk.StringVar(value="Not scanned yet.")
        self.cleaner_robrun_status_var = tk.StringVar(value="Not scanned yet.")
        self.cleaner_sandbox_status_var = tk.StringVar(value="Not scanned yet.")
        self.cleaner_status_var = tk.StringVar(value="Ready to scan approved locations.")
        self.cleaner_total_var = tk.StringVar(value="")
        self.cleaner_backup_var = tk.StringVar(value="No backups yet.")
        self.cleaner_result_var = tk.StringVar(value="No cleanup has run in this session.")
        self.cleaner_passphrase_var = tk.StringVar(value="")

    def _init_styles(self) -> None:
        style = ttk.Style(self)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure(
            "Hwis.Treeview",
            background=T.CARD,
            fieldbackground=T.CARD,
            foreground=T.TEXT,
            rowheight=S(33),
            font=font(10),
            borderwidth=0,
            relief="flat",
        )
        style.map(
            "Hwis.Treeview",
            background=[("selected", T.SELECTION_BG)],
            foreground=[("selected", T.TEXT)],
        )
        style.configure(
            "Hwis.Treeview.Heading",
            background=T.SUBTLE_BG,
            foreground=T.MUTED,
            font=font(9, "bold"),
            relief="flat",
            borderwidth=0,
            padding=(S(8), S(7)),
        )
        style.map("Hwis.Treeview.Heading", background=[("active", T.SUBTLE_BG)])
        style.layout("Hwis.Treeview", [("Hwis.Treeview.treearea", {"sticky": "nswe"})])
        style.configure(
            "Hwis.Vertical.TScrollbar",
            background=T.BORDER_STRONG,
            troughcolor=T.SUBTLE_BG,
            bordercolor=T.SUBTLE_BG,
            arrowcolor=T.MUTED,
            relief="flat",
            width=S(12),
            arrowsize=S(12),
        )
        style.map("Hwis.Vertical.TScrollbar", background=[("active", "#55556A")])
        style.configure(
            "Hwis.Horizontal.TProgressbar",
            background=T.PURPLE_BRIGHT,
            troughcolor=T.BORDER,
            bordercolor=T.BORDER,
            lightcolor=T.PURPLE_BRIGHT,
            darkcolor=T.PURPLE_BRIGHT,
            thickness=S(8),
        )

    # ------------------------------------------------------------------ widget helpers
    def _button(self, parent: tk.Misc, text: str, command, kind: str = "secondary", **kwargs) -> tk.Button:
        st = _BUTTON_STYLES[kind]
        return tk.Button(
            parent,
            text=text,
            command=command,
            font=font(10, "bold"),
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=st["border"],
            highlightcolor=T.PURPLE_BRIGHT,
            bg=st["bg"],
            fg=st["fg"],
            activebackground=st["active_bg"],
            activeforeground=st["fg"],
            disabledforeground=T.DISABLED_FG,
            cursor="hand2",
            padx=S(15),
            pady=S(8),
            takefocus=1,
            **kwargs,
        )

    def _enable_button(self, button: tk.Button | None, enabled: bool, kind: str = "secondary") -> None:
        if button is None:
            return
        st = _BUTTON_STYLES[kind]
        button.configure(
            state=tk.NORMAL if enabled else tk.DISABLED,
            bg=st["bg"] if enabled else T.DISABLED_BG,
            fg=st["fg"] if enabled else T.DISABLED_FG,
            activebackground=st["active_bg"],
            highlightbackground=st["border"] if enabled else T.BORDER,
            cursor="hand2" if enabled else "arrow",
        )

    def _sidebar_button(self, parent: tk.Misc, text: str, command) -> tk.Button:
        return tk.Button(
            parent,
            text=text,
            command=command,
            font=font(9, "bold"),
            relief="flat",
            bd=0,
            highlightthickness=0,
            bg=T.SIDEBAR_BUTTON,
            fg="#FFFFFF",
            activebackground=T.SIDEBAR_BUTTON_HOVER,
            activeforeground="#FFFFFF",
            cursor="hand2",
            padx=S(10),
            pady=S(6),
            takefocus=1,
        )

    def _page_header(self, parent: tk.Misc, title: str, subtitle: str) -> tuple[tk.Frame, tk.Frame]:
        header = tk.Frame(parent, bg=T.BG)
        header.pack(fill="x", padx=S(28), pady=(S(24), S(14)))
        left = tk.Frame(header, bg=T.BG)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=title, font=font(20, "bold"), bg=T.BG, fg=T.TEXT, anchor="w").pack(anchor="w")
        tk.Label(
            left,
            text=subtitle,
            font=font(10),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(640),
        ).pack(anchor="w", pady=(S(4), 0))
        actions = tk.Frame(header, bg=T.BG)
        actions.pack(side="right", anchor="n", padx=(S(12), 0))
        return header, actions

    def _card(self, parent: tk.Misc, accent: str) -> tuple[tk.Frame, tk.Frame]:
        outer = tk.Frame(parent, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        stripe = tk.Frame(outer, bg=accent, height=S(3))
        stripe.pack(fill="x")
        inner = tk.Frame(outer, bg=T.CARD)
        inner.pack(fill="both", expand=True, padx=S(18), pady=S(14))
        return outer, inner

    def _tree(
        self,
        parent: tk.Misc,
        columns: list[tuple[str, str, int, bool]],
        *,
        height: int,
    ) -> tuple[tk.Frame, ttk.Treeview]:
        frame = tk.Frame(parent, bg=T.CARD)
        tree = ttk.Treeview(
            frame,
            columns=[col[0] for col in columns],
            show="headings",
            height=height,
            style="Hwis.Treeview",
            selectmode="browse",
        )
        for col_id, heading, width, stretch in columns:
            tree.heading(col_id, text=heading, anchor="w")
            tree.column(col_id, width=S(width), minwidth=S(min(width, 70)), anchor="w", stretch=stretch)
        scroll = ttk.Scrollbar(frame, orient="vertical", command=tree.yview, style="Hwis.Vertical.TScrollbar")
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        tree.tag_configure("muted", foreground=T.FAINT)
        tree.tag_configure(PASS, foreground=T.GREEN_BRIGHT)
        tree.tag_configure(WARN, foreground=T.AMBER_BRIGHT)
        tree.tag_configure(FAIL, foreground=T.RED_BRIGHT)
        tree.tag_configure(INFO, foreground=T.BLUE)
        return frame, tree

    def _text_area(self, parent: tk.Misc, *, height: int) -> tuple[tk.Frame, tk.Text]:
        frame = tk.Frame(parent, bg=T.SUBTLE_BG, highlightthickness=1, highlightbackground=T.BORDER)
        text = tk.Text(
            frame,
            height=height,
            wrap="word",
            font=font(9, family=T.MONO),
            bg=T.SUBTLE_BG,
            fg=T.TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=S(12),
            pady=S(10),
            spacing1=S(1),
            spacing3=S(1),
            state=tk.DISABLED,
            cursor="arrow",
        )
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview, style="Hwis.Vertical.TScrollbar")
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        return frame, text

    # ------------------------------------------------------------------ layout
    def _build_layout(self) -> None:
        self._build_titlebar()
        self._build_footer()
        self._body = tk.Frame(self, bg=T.BG)
        self._body.pack(fill="both", expand=True)

        self.sidebar = tk.Frame(self._body, bg=T.SIDEBAR, width=S(176))
        self.sidebar.pack(side="left", fill="y")
        self.sidebar.pack_propagate(False)
        self._sidebar_shown = True
        self._build_shell_sidebar()

        self.content = tk.Frame(self._body, bg=T.BG)
        self.content.pack(side="left", fill="both", expand=True)
        self.content.grid_rowconfigure(0, weight=1)
        self.content.grid_columnconfigure(0, weight=1)

        self.pages: dict[str, tk.Frame] = {}
        self._build_workspace_page()
        self._build_cleaner_page()
        self._build_saved_page()
        self._build_compatibility_page()
        self._build_diagnostics_page()
        self._build_flow_pages()
        for page in self.pages.values():
            page.grid(row=0, column=0, sticky="nsew")
        self._mgmt_pages = {
            "profiles", "backups", "settings", "workspace", "cleaner",
            "saved", "compatibility", "diagnostics",
        }

    # ------------------------------------------------------------------ window chrome
    def _build_titlebar(self) -> None:
        outer = tk.Frame(self, bg=T.BG)
        outer.pack(fill="x")
        bar = tk.Frame(outer, bg=T.BG, height=S(42))
        bar.pack(fill="x")
        bar.pack_propagate(False)

        left = tk.Frame(bar, bg=T.BG, cursor="fleur")
        left.pack(side="left", fill="y", padx=(S(14), 0))
        logo = tk.Canvas(left, width=S(26), height=S(26), bg=T.BG, highlightthickness=0, bd=0, cursor="fleur")
        draw_icon(logo, "layers", S(13), S(13), S(20), T.PURPLE_BRIGHT, width=max(1.6, S(1.6)))
        logo.pack(side="left", pady=S(8))
        text_col = tk.Frame(left, bg=T.BG, cursor="fleur")
        text_col.pack(side="left", padx=(S(8), 0), pady=(S(5), 0))
        title = tk.Label(text_col, text=APP_NAME, font=font(10, "bold"), bg=T.BG, fg=T.TEXT, cursor="fleur")
        title.pack(anchor="w")
        subtitle = tk.Label(
            text_col, text="Cleaner · Sandbox · Simulation", font=font(8), bg=T.BG, fg=T.MUTED, cursor="fleur"
        )
        subtitle.pack(anchor="w", pady=(S(-2), 0))

        right = tk.Frame(bar, bg=T.BG)
        right.pack(side="right", fill="y")
        close_btn = tk.Button(
            right, text="✕", command=self._on_close, font=("Segoe UI", 10), bg=T.BG, fg=T.MUTED,
            activebackground="#7F1D1D", activeforeground="#FFFFFF", relief="flat", bd=0,
            highlightthickness=0, cursor="hand2", padx=S(15), pady=0, takefocus=1,
        )
        close_btn.pack(side="right", fill="y")
        min_btn = tk.Button(
            right, text="—", command=self._minimize_window, font=("Segoe UI", 10), bg=T.BG, fg=T.MUTED,
            activebackground=T.CARD_HOVER, activeforeground=T.TEXT, relief="flat", bd=0,
            highlightthickness=0, cursor="hand2", padx=S(15), pady=0, takefocus=1,
        )
        min_btn.pack(side="right", fill="y")

        drag = {"x": 0, "y": 0}

        def start(event):
            drag["x"], drag["y"] = event.x_root - self.winfo_x(), event.y_root - self.winfo_y()

        def move(event):
            self.geometry(f"+{event.x_root - drag['x']}+{event.y_root - drag['y']}")

        for widget in (outer, bar, left, logo, text_col, title, subtitle):
            widget.bind("<ButtonPress-1>", start)
            widget.bind("<B1-Motion>", move)
        tk.Frame(outer, bg=T.BORDER, height=1).pack(fill="x")
        self._titlebar = outer

    def _apply_appwindow_style(self) -> None:
        """Keep the frameless window visible in the Windows taskbar and Alt+Tab."""
        if os.name != "nt" or self._closing:
            return
        try:
            self.update_idletasks()
            hwnd = int(self.wm_frame(), 16)
            if not hwnd:
                return
            user32 = ctypes.windll.user32
            user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            user32.GetWindowLongW.restype = ctypes.c_long
            user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
            user32.SetWindowLongW.restype = ctypes.c_long
            exstyle = user32.GetWindowLongW(ctypes.c_void_p(hwnd), -20)
            new_style = (exstyle | 0x00040000) & ~0x00000080  # WS_EX_APPWINDOW, not WS_EX_TOOLWINDOW
            if new_style != exstyle:
                user32.SetWindowLongW(ctypes.c_void_p(hwnd), -20, new_style)
        except Exception:
            pass

    def _minimize_window(self) -> None:
        # A frameless window needs the native window briefly so the taskbar can restore it.
        if self._restoring_frameless:
            return
        self._restoring_frameless = True
        self._restore_geometry = self.geometry()
        try:
            self.overrideredirect(False)
            self.update_idletasks()
            self.iconify()
        except tk.TclError:
            self._restoring_frameless = False
            return
        self.after(120, self._wait_for_restore)

    def _wait_for_restore(self) -> None:
        if self._closing:
            return
        try:
            if self.state() == "normal":
                self._finish_restore_frameless()
                return
            self.after(120, self._wait_for_restore)
        except tk.TclError:
            self._restoring_frameless = False

    def _finish_restore_frameless(self) -> None:
        try:
            self.overrideredirect(True)
            if getattr(self, "_restore_geometry", None):
                self.geometry(self._restore_geometry)
            self._apply_appwindow_style()
        except tk.TclError:
            pass
        self._restoring_frameless = False

    def _build_footer(self) -> None:
        outer = tk.Frame(self, bg=T.BG)
        outer.pack(side="bottom", fill="x")
        tk.Frame(outer, bg=T.BORDER, height=1).pack(fill="x")
        bar = tk.Frame(outer, bg=T.BG, height=S(34))
        bar.pack(fill="x")
        bar.pack_propagate(False)

        self.footer_status_var = tk.StringVar(value="Ready")
        self.footer_dot = tk.Label(bar, text="●", font=("Segoe UI", 8), bg=T.BG, fg=T.GREEN_BRIGHT)
        self.footer_dot.pack(side="left", padx=(S(16), S(6)))
        self.footer_status_label = tk.Label(
            bar, textvariable=self.footer_status_var, font=font(8), bg=T.BG, fg=T.MUTED, anchor="w"
        )
        self.footer_status_label.pack(side="left")

        pill = tk.Label(
            bar, text=f"v{__version__}", font=font(8, "bold"), bg=T.SUBTLE_BG, fg=T.TEXT,
            padx=S(8), pady=S(2), highlightthickness=1, highlightbackground=T.BORDER,
        )
        pill.pack(side="right", padx=(S(6), S(14)))
        for label, key in (("Settings", "settings"), ("Backups", "backups"), ("Profiles", "profiles")):
            btn = tk.Button(
                bar, text=label, command=lambda k=key: self._show_page(k), font=font(8),
                bg=T.BG, fg=T.MUTED, activebackground=T.BG, activeforeground=T.PURPLE_SOFT,
                relief="flat", bd=0, highlightthickness=0, cursor="hand2", padx=S(6), pady=0, takefocus=1,
            )
            btn.pack(side="right")
        self._footer = outer

    def _update_footer(self) -> None:
        if getattr(self, "_closing", False) or not hasattr(self, "footer_status_var"):
            return
        toast = getattr(self, "_footer_toast", None)
        if toast:
            text, kind = toast
            self.footer_status_var.set(text)
            self.footer_dot.configure(fg=T.RED if kind == "error" else T.GREEN_BRIGHT)
            return
        page = getattr(self, "current_page", "home")
        dot = T.GREEN_BRIGHT
        text = "Ready"
        if page == "home":
            status = getattr(self, "_game_status", None)
            if status is None:
                text, dot = "Checking game installations...", T.MUTED
            elif any(item.get("error") for item in status.values()):
                text, dot = "Detection needs attention", T.AMBER_BRIGHT
            else:
                text, dot = "System ready", T.GREEN_BRIGHT
        elif page in ("game", "identity"):
            gid = getattr(self, "_selected_game", None)
            status = (getattr(self, "_game_status", None) or {}).get(gid, {}) if gid else {}
            game = next((g for g in (("robrun", "ROB RUN"), ("rust", "Rust")) if g[0] == gid), None)
            name = game[1] if game else "Game"
            if gid is None:
                text, dot = "Ready", T.GREEN_BRIGHT
            elif getattr(self, "_game_status", None) is None:
                text, dot = "Checking installation...", T.MUTED
            elif status.get("error"):
                text, dot = "Installation detection needs attention", T.AMBER_BRIGHT
            elif status.get("installed"):
                text, dot = f"{name} detected (read-only)", T.GREEN_BRIGHT
            else:
                text, dot = f"{name} not installed", T.FAINT
        elif page == "progress":
            text, dot = ("Operation running — " + self._flow_progress_stage_var.get()) if getattr(self, "_flow_busy", False) else "Ready", T.PURPLE_BRIGHT
        elif page == "result":
            data = getattr(self, "_flow_result", None) or {}
            status = str(data.get("status", "Completed"))
            if status in ("Completed", "Nothing to clean"):
                text, dot = "Operation completed", T.GREEN_BRIGHT
            elif status == "Simulated only":
                text, dot = "Simulation only — no VM or OS isolation", T.PURPLE_BRIGHT
            elif status in ("Cancelled", "Completed with warnings"):
                text, dot = f"Operation {status.lower()}", T.AMBER_BRIGHT
            else:
                text, dot = f"Operation {status.lower()}", T.RED_BRIGHT
        elif page == "profiles":
            active = self.service.environment_active
            text = "Simulation active — app data only" if active else "Simulation only — no VM or OS isolation"
            dot = T.GREEN_BRIGHT if active else T.PURPLE_BRIGHT
        elif page == "backups":
            text, dot = "Local backups — verification available", T.PURPLE_BRIGHT
        else:
            active = self.service.environment_active
            text = "App session active" if active else "App session ended"
            dot = T.GREEN_BRIGHT if active else T.FAINT
        self.footer_status_var.set(text)
        self.footer_dot.configure(fg=dot)

    # ------------------------------------------------------------------ management sidebar
    def _build_shell_sidebar(self) -> None:
        tk.Frame(self.sidebar, bg=T.SIDEBAR, height=S(8)).pack(fill="x")
        self._mgmt_nav: dict[str, dict] = {}
        for key, label, icon_name in (
            ("home", "Games", "gamepad"),
            ("profiles", "Profiles", "layers"),
            ("backups", "Backups", "database"),
            ("settings", "Settings", "gear"),
        ):
            card = RoundedCard(
                self.sidebar, fill=T.SIDEBAR, border=T.SIDEBAR, outer_bg=T.SIDEBAR, radius=S(8),
                padx=S(10), pady=0, min_height=S(36),
            )
            card.pack(fill="x", padx=S(6), pady=S(2))
            card.canvas.configure(cursor="hand2")
            row = card.body
            row.configure(bg=T.SIDEBAR, cursor="hand2")
            ic = tk.Canvas(row, width=S(22), height=S(22), bg=T.SIDEBAR, highlightthickness=0, bd=0, cursor="hand2")
            draw_icon(ic, icon_name, S(11), S(11), S(16), T.MUTED)
            ic.pack(side="left", padx=(0, S(8)), pady=S(7))
            lbl = tk.Label(row, text=label, font=font(9), bg=T.SIDEBAR, fg=T.SIDEBAR_TEXT, cursor="hand2", anchor="w")
            lbl.pack(side="left", fill="x", expand=True, pady=S(8))

            def select(_event=None, k=key):
                self._show_page(k)

            def hover(on=True, c=card, r=row, canvas_icon=ic, l=lbl, k=key):
                if getattr(self, "_active_nav", "") == k:
                    return
                bg = T.SUBTLE_BG if on else T.SIDEBAR
                border = T.BORDER if on else T.SIDEBAR
                c.set_colors(bg, border)
                r.configure(bg=bg)
                canvas_icon.configure(bg=bg)
                l.configure(bg=bg, fg=T.TEXT if on else T.SIDEBAR_TEXT)

            widgets = (card.canvas, row, ic, lbl)
            for widget in widgets:
                widget.bind("<Button-1>", select)
            self._bind_hover_region(card, widgets, lambda: hover(True), lambda: hover(False))
            self._mgmt_nav[key] = {
                "row": row, "card": card, "icon": ic, "label": lbl, "icon_name": icon_name,
            }

        tk.Frame(self.sidebar, bg=T.BORDER, height=1).pack(fill="x", padx=S(12), pady=(S(10), S(8)))
        tk.Label(
            self.sidebar, text="Simulation only", font=font(7, "bold"), bg=T.SIDEBAR, fg=T.SIDEBAR_MUTED, anchor="w"
        ).pack(fill="x", padx=S(16))
        tk.Label(
            self.sidebar, text="No VM or OS isolation", font=font(7), bg=T.SIDEBAR, fg=T.SIDEBAR_MUTED, anchor="w"
        ).pack(fill="x", padx=S(16), pady=(S(1), 0))

    def _set_nav_active(self, active: str) -> None:
        self._active_nav = active
        for key, parts in getattr(self, "_mgmt_nav", {}).items():
            selected = key == active
            bg = T.PURPLE_BG if selected else T.SIDEBAR
            fg = "#FFFFFF" if selected else T.SIDEBAR_TEXT
            parts["card"].set_colors(bg, T.PURPLE if selected else T.SIDEBAR)
            parts["card"].refresh()
            parts["row"].configure(bg=bg)
            parts["icon"].configure(bg=bg)
            parts["label"].configure(bg=bg, fg=fg, font=font(9, "bold") if selected else font(9))
            parts["icon"].delete("all")
            draw_icon(
                parts["icon"], parts["icon_name"], S(11), S(11), S(16),
                T.PURPLE_BRIGHT if selected else T.MUTED,
            )

    def _build_workspace_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["workspace"] = page
        self._page_header(
            page,
            "Workspace",
            "Compare the physical hardware on this computer with a simulated profile stored by this app. "
            "Physical values are read-only. Simulated values never touch the host or other software.",
        )

        body = tk.Frame(page, bg=T.BG)
        body.pack(fill="both", expand=True, padx=S(28))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=1, uniform="cards")
        body.grid_columnconfigure(1, weight=1, uniform="cards")

        # ---- physical card
        physical, p_inner = self._card(body, T.TEAL)
        physical.grid(row=0, column=0, sticky="nsew", padx=(0, S(8)))
        top = tk.Frame(p_inner, bg=T.CARD)
        top.pack(fill="x")
        tk.Label(top, text="PHYSICAL HARDWARE", font=font(8, "bold"), bg=T.CARD, fg=T.TEAL).pack(side="left")
        tk.Label(
            top,
            text="READ-ONLY",
            font=font(7, "bold"),
            bg=T.TEAL_BG,
            fg=T.TEAL,
            padx=S(7),
            pady=S(2),
        ).pack(side="right")
        tk.Label(p_inner, text="This computer", font=font(14, "bold"), bg=T.CARD, fg=T.TEXT, anchor="w").pack(
            fill="x", pady=(S(5), 0)
        )
        tk.Label(
            p_inner,
            textvariable=self.physical_subtitle_var,
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(390),
        ).pack(fill="x", pady=(S(2), 0))

        self.physical_tree_frame, self.physical_tree = self._tree(
            p_inner,
            [("identifier", "Identifier", 132, True), ("value", "Value", 258, True)],
            height=10,
        )
        self.physical_tree_frame.pack(fill="both", expand=True, pady=(S(10), S(6)))
        self.physical_tree.bind("<<TreeviewSelect>>", self._on_physical_select)

        tk.Label(
            p_inner,
            textvariable=self.physical_source_var,
            font=font(8),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(400),
        ).pack(fill="x")
        tk.Label(
            p_inner,
            textvariable=self.physical_footer_var,
            font=font(8),
            bg=T.CARD,
            fg=T.FAINT,
            anchor="w",
            justify="left",
            wraplength=S(400),
        ).pack(fill="x", pady=(S(4), 0))

        # ---- simulated card
        simulated, s_inner = self._card(body, T.AMBER_BRIGHT)
        simulated.grid(row=0, column=1, sticky="nsew", padx=(S(8), 0))
        top = tk.Frame(s_inner, bg=T.CARD)
        top.pack(fill="x")
        tk.Label(top, text="SIMULATED PROFILE", font=font(8, "bold"), bg=T.CARD, fg=T.AMBER).pack(side="left")
        tk.Label(
            top,
            text="SANDBOX ONLY",
            font=font(7, "bold"),
            bg=T.AMBER_BG,
            fg=T.AMBER,
            padx=S(7),
            pady=S(2),
        ).pack(side="right")
        tk.Label(
            s_inner,
            textvariable=self.sim_title_var,
            font=font(14, "bold"),
            bg=T.CARD,
            fg=T.TEXT,
            anchor="w",
            justify="left",
            wraplength=S(390),
        ).pack(fill="x", pady=(S(5), 0))
        tk.Label(
            s_inner,
            text="Nothing here is written to the host. These values exist only in this sandbox and in exports.",
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(390),
        ).pack(fill="x", pady=(S(2), 0))

        tk.Label(s_inner, text="Profile name", font=font(8, "bold"), bg=T.CARD, fg=T.MUTED, anchor="w").pack(
            fill="x", pady=(S(10), 0)
        )
        self.name_entry = tk.Entry(
            s_inner,
            textvariable=self.name_var,
            font=font(10),
            relief="flat",
            bg=T.SUBTLE_BG,
            fg=T.TEXT,
            disabledbackground=T.SUBTLE_BG,
            disabledforeground=T.FAINT,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.AMBER_BRIGHT,
            insertbackground=T.TEXT,
        )
        self.name_entry.pack(fill="x", pady=(S(3), 0), ipady=S(5))
        self.name_entry.bind("<FocusOut>", self._on_name_commit)
        self.name_entry.bind("<Return>", self._on_name_return)

        self.sim_tree_frame, self.sim_tree = self._tree(
            s_inner,
            [("identifier", "Identifier", 132, True), ("value", "Simulated value", 258, True)],
            height=8,
        )
        self.sim_tree_frame.pack(fill="both", expand=True, pady=(S(10), 0))

        self.empty_frame = tk.Frame(self.sim_tree_frame, bg=T.CARD)
        tk.Label(
            self.empty_frame,
            textvariable=self.empty_title_var,
            font=font(11, "bold"),
            bg=T.CARD,
            fg=T.TEXT,
        ).pack(pady=(0, S(5)))
        tk.Label(
            self.empty_frame,
            textvariable=self.empty_body_var,
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            justify="center",
            wraplength=S(300),
        ).pack()

        self.tpm_check = tk.Checkbutton(
            s_inner,
            text="Configure virtual TPM (Hyper-V Gen 2)",
            variable=self.tpm_var,
            command=self._on_tpm_toggle,
            font=font(9, "bold"),
            bg=T.CARD,
            fg=T.TEXT,
            activebackground=T.CARD,
            activeforeground=T.TEXT,
            selectcolor=T.CARD,
            disabledforeground=T.FAINT,
            highlightthickness=0,
            bd=0,
            anchor="w",
            cursor="hand2",
            padx=0,
        )
        self.tpm_check.pack(anchor="w", pady=(S(9), 0))
        tk.Label(
            s_inner,
            textvariable=self.tpm_detail_var,
            font=font(8),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(390),
        ).pack(fill="x", pady=(S(2), 0))
        tk.Label(
            s_inner,
            textvariable=self.lifetime_var,
            font=font(8, "bold"),
            bg=T.CARD,
            fg=T.AMBER,
            anchor="w",
            justify="left",
            wraplength=S(390),
        ).pack(fill="x", pady=(S(8), 0))

        # ---- action bar
        actions = tk.Frame(page, bg=T.BG)
        actions.pack(fill="x", padx=S(28), pady=(S(14), S(4)))
        self.generate_btn = self._button(actions, "Generate profile", self._on_generate, "primary")
        self.generate_btn.pack(side="left", padx=(0, S(8)))
        self.save_btn = self._button(actions, "Save profile", self._on_save, "secondary")
        self.save_btn.pack(side="left", padx=(0, S(8)))
        self.reset_btn = self._button(actions, "Reset", self._on_reset, "secondary")
        self.reset_btn.pack(side="left", padx=(0, S(8)))
        self.export_btn = self._button(actions, "Export VM bundle...", self._on_export_current, "secondary")
        self.export_btn.pack(side="right")

        self.toast_label = tk.Label(
            page,
            textvariable=self.toast_var,
            font=font(9),
            bg=T.BG,
            fg=T.GREEN,
            anchor="w",
            justify="left",
            wraplength=S(900),
        )
        self.toast_label.pack(fill="x", padx=S(28), pady=(S(2), S(12)))

    # ------------------------------------------------------------------ cleaner page
    def _build_cleaner_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["cleaner"] = page
        _, actions = self._page_header(
            page,
            "Cleaner",
            "Remove supported temp files, caches, logs and crash dumps for Rust and Robrun (ROB RUN), "
            "plus sandbox leftovers. Every file removal is backed up. Saved profiles are never touched.",
        )
        self.cleaner_scan_btn = self._button(actions, "Scan now", self._on_cleaner_scan, "secondary")
        self.cleaner_scan_btn.pack(side="left", padx=(0, S(8)))
        self.cleaner_clean_btn = self._button(actions, "Clean selected", self._on_cleaner_clean, "primary")
        self.cleaner_clean_btn.pack(side="left")

        body = tk.Frame(page, bg=T.BG)
        body.pack(fill="both", expand=True, padx=S(28), pady=(0, S(18)))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(1, weight=1)

        # ---- options
        options_card, oi = self._card(body, T.AMBER_BRIGHT)
        options_card.grid(row=0, column=0, sticky="ew")
        self.cleaner_options_card = options_card
        top = tk.Frame(oi, bg=T.CARD)
        top.pack(fill="x")
        tk.Label(top, text="CLEANING OPTIONS", font=font(8, "bold"), bg=T.CARD, fg=T.AMBER).pack(side="left")
        tk.Label(
            top,
            text="AUTOMATIC BACKUP",
            font=font(7, "bold"),
            bg=T.AMBER_BG,
            fg=T.AMBER,
            padx=S(7),
            pady=S(2),
        ).pack(side="right")
        pass_row = tk.Frame(top, bg=T.CARD)
        pass_row.pack(side="left", padx=(S(18), 0))
        tk.Label(
            pass_row,
            text="New backup passphrase (optional):",
            font=font(8),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
        ).pack(side="left")
        self.cleaner_passphrase_entry = tk.Entry(
            pass_row,
            textvariable=self.cleaner_passphrase_var,
            show="*",
            width=22,
            font=font(8),
            relief="flat",
            bg=T.CARD,
            fg=T.TEXT,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.AMBER_BRIGHT,
            insertbackground=T.TEXT,
        )
        self.cleaner_passphrase_entry.pack(side="left", padx=(S(6), S(6)), ipady=S(1))
        tk.Label(
            pass_row,
            text="8+ characters. Leave empty to use the backup setting.",
            font=font(8),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
        ).pack(side="left")
        options = tk.Frame(oi, bg=T.CARD)
        options.pack(fill="x", pady=(S(7), 0))
        self.cleaner_group_checks: list[tuple[tk.Checkbutton, tk.BooleanVar]] = []
        option_defs = (
            (GROUP_RUST, "Rust", self.cleaner_rust_var, self.cleaner_rust_status_var),
            (GROUP_ROBRUN, "Robrun (ROB RUN)", self.cleaner_robrun_var, self.cleaner_robrun_status_var),
            (GROUP_SANDBOX, "Sandbox test data", self.cleaner_sandbox_var, self.cleaner_sandbox_status_var),
        )
        for index, (_group, label, variable, status_var) in enumerate(option_defs):
            options.grid_columnconfigure(index, weight=1, uniform="cleaner-options")
            column = tk.Frame(options, bg=T.CARD)
            column.grid(row=0, column=index, sticky="nsew", padx=(0 if index == 0 else S(14), 0))
            check = tk.Checkbutton(
                column,
                text=label,
                variable=variable,
                command=self._on_cleaner_group_toggle,
                font=font(10, "bold"),
                bg=T.CARD,
                fg=T.TEXT,
                activebackground=T.CARD,
                activeforeground=T.TEXT,
                selectcolor=T.AMBER_BG,
                anchor="w",
                justify="left",
                bd=0,
                highlightthickness=0,
                padx=0,
                cursor="hand2",
            )
            check.pack(anchor="w")
            self.cleaner_group_checks.append((check, variable))
            tk.Label(
                column,
                textvariable=status_var,
                font=font(8),
                bg=T.CARD,
                fg=T.MUTED,
                anchor="w",
                justify="left",
                wraplength=S(265),
            ).pack(fill="x", pady=(S(2), 0))

        progress_row = tk.Frame(oi, bg=T.CARD)
        progress_row.pack(fill="x", pady=(S(8), 0))
        tk.Label(
            progress_row,
            textvariable=self.cleaner_status_var,
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
        ).pack(side="left", fill="x", expand=True)
        self.cleaner_progress = ttk.Progressbar(
            progress_row,
            mode="determinate",
            length=S(180),
            maximum=100,
            value=0,
            style="Hwis.Horizontal.TProgressbar",
        )
        self.cleaner_progress.pack(side="right", padx=(S(10), 0))
        self.cleaner_cancel_btn = self._button(
            progress_row, "Cancel", self._on_cleaner_cancel, "secondary"
        )
        self.cleaner_cancel_btn.pack(side="right", padx=(S(8), 0))

        # ---- preview
        preview_card, pi = self._card(body, T.TEAL)
        preview_card.grid(row=1, column=0, sticky="nsew", pady=(S(8), 0))
        self.cleaner_preview_card = preview_card
        head = tk.Frame(pi, bg=T.CARD)
        head.pack(fill="x")
        tk.Label(head, text="CLEANUP PREVIEW", font=font(8, "bold"), bg=T.CARD, fg=T.TEAL).pack(side="left")
        tk.Label(
            head,
            textvariable=self.cleaner_total_var,
            font=font(9, "bold"),
            bg=T.CARD,
            fg=T.TEXT,
        ).pack(side="right")
        self.cleaner_tree_frame, self.cleaner_tree = self._tree(
            pi,
            [
                ("item", "Cleanup item", 190, True),
                ("group", "Option", 120, False),
                ("category", "Type", 100, False),
                ("files", "Files", 52, False),
                ("size", "Size", 78, False),
                ("location", "Location", 250, True),
            ],
            height=5,
        )
        self.cleaner_tree_frame.pack(fill="both", expand=True, pady=(S(6), S(5)))
        self.cleaner_tree.bind("<<TreeviewSelect>>", self._on_cleaner_select)
        detail_frame, self.cleaner_detail_text = self._text_area(pi, height=3)
        detail_frame.pack(fill="x")

        # ---- result + backup
        result_card, ri = self._card(body, T.BLUE)
        result_card.grid(row=2, column=0, sticky="ew", pady=(S(8), 0))
        self.cleaner_result_card = result_card
        row = tk.Frame(ri, bg=T.CARD)
        row.pack(fill="x")
        left = tk.Frame(row, bg=T.CARD)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text="STATUS AND BACKUP", font=font(8, "bold"), bg=T.CARD, fg=T.BLUE).pack(anchor="w")
        tk.Label(
            left,
            textvariable=self.cleaner_result_var,
            font=font(9),
            bg=T.CARD,
            fg=T.TEXT,
            anchor="w",
            justify="left",
            wraplength=S(670),
        ).pack(fill="x", pady=(S(3), 0))
        tk.Label(
            left,
            textvariable=self.cleaner_backup_var,
            font=font(8),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(670),
        ).pack(fill="x", pady=(S(3), 0))
        backup_actions = tk.Frame(row, bg=T.CARD)
        backup_actions.pack(side="right", anchor="center", padx=(S(12), 0))
        self.cleaner_restore_btn = self._button(
            backup_actions, "Restore last backup", self._on_cleaner_restore, "secondary"
        )
        self.cleaner_restore_btn.pack(fill="x")
        backup_sub = tk.Frame(backup_actions, bg=T.CARD)
        backup_sub.pack(fill="x", pady=(S(6), 0))
        self.cleaner_backups_btn = self._button(
            backup_sub, "Backups...", self._open_cleaner_backups, "secondary"
        )
        self.cleaner_backups_btn.pack(side="left", padx=(0, S(6)))
        self.cleaner_folders_btn = self._button(
            backup_sub, "Folders...", self._open_custom_paths, "secondary"
        )
        self.cleaner_folders_btn.pack(side="left")

    def _cleaner_selected_groups(self) -> list[str]:
        groups: list[str] = []
        if self.cleaner_rust_var.get():
            groups.append(GROUP_RUST)
        if self.cleaner_robrun_var.get():
            groups.append(GROUP_ROBRUN)
        if self.cleaner_sandbox_var.get():
            groups.append(GROUP_SANDBOX)
        return groups

    def _on_cleaner_group_toggle(self) -> None:
        if self._rendering:
            return
        self._render_cleaner()

    def _refresh_cleaner_backups(self) -> None:
        """Refresh the backup summary on the UI thread, but never while a cleaner job holds the lock."""
        if self._cleaner_busy:
            return
        try:
            self._cleaner_backups = self.cleaner.list_backups()
        except Exception:
            self.logger.exception("Could not list cleaner backups.")

    def _render_cleaner(self) -> None:
        plan = self._cleaner_plan
        busy = self._cleaner_busy
        for check, _var in getattr(self, "cleaner_group_checks", []):
            check.configure(state=tk.DISABLED if busy else tk.NORMAL)
        try:
            self.cleaner_passphrase_entry.configure(state=tk.DISABLED if busy else tk.NORMAL)
        except (AttributeError, tk.TclError):
            pass
        selected_groups = self._cleaner_selected_groups()
        selected_candidates = plan.candidates_for(selected_groups) if plan is not None else []

        # detected status per option
        installations = {item.group: item for item in plan.installations} if plan is not None else {}
        for group, var in (
            (GROUP_RUST, self.cleaner_rust_status_var),
            (GROUP_ROBRUN, self.cleaner_robrun_status_var),
        ):
            if plan is None:
                var.set("Scanning..." if busy else "Not scanned yet.")
                continue
            installation = installations.get(group)
            leftovers = [c for c in plan.candidates if c.group == group and c.kind == "files"]
            leftover_files = sum(c.file_count for c in leftovers)
            if installation is not None and installation.detected:
                paths = installation.install_paths or installation.data_paths
                basis = ", ".join(installation.detected_by) or "known folder"
                text = f"Detected at {paths[0]}"
                if len(paths) > 1:
                    text += f" (+{len(paths) - 1} more)"
                text += f" ({basis})."
                if leftover_files:
                    text += f" {leftover_files} leftover file(s) available."
                var.set(text)
            else:
                text = "Not detected on this computer."
                text += f" {leftover_files} leftover file(s) available." if leftover_files else " No supported leftovers found."
                var.set(text)
        if plan is None:
            self.cleaner_sandbox_status_var.set("Scanning..." if busy else "Not scanned yet.")
        else:
            sandbox_candidates = [c for c in plan.candidates if c.group == GROUP_SANDBOX]
            temp_count = sum(c.file_count for c in sandbox_candidates if c.kind == "sandbox_session")
            leftovers = sum(c.file_count for c in sandbox_candidates if c.kind == "files")
            _files, leftover_bytes = plan.totals([c for c in sandbox_candidates if c.kind == "files"])
            if temp_count or leftovers:
                self.cleaner_sandbox_status_var.set(
                    f"Temporary profiles: {temp_count} · leftovers: {leftovers} file(s) ({format_bytes(leftover_bytes)})."
                )
            else:
                self.cleaner_sandbox_status_var.set("No temporary profiles or leftovers found.")

        # preview rows
        tree = self.cleaner_tree
        tree.delete(*tree.get_children())
        selected_id = self._cleaner_selected_id
        if plan is None:
            if busy:
                tree.insert("", "end", iid="_placeholder", values=("Scanning...", "", "", "", "", ""), tags=("muted",))
        elif not selected_candidates:
            tree.insert(
                "",
                "end",
                iid="_placeholder",
                values=("No supported files found.", "", "", "", "", ""),
                tags=("muted",),
            )
        else:
            for candidate in selected_candidates:
                tree.insert(
                    "",
                    "end",
                    iid=candidate.candidate_id,
                    values=(
                        candidate.title,
                        GROUP_LABELS.get(candidate.group, candidate.group),
                        candidate.category_label,
                        candidate.file_count,
                        format_bytes(candidate.size_bytes),
                        str(candidate.root),
                    ),
                )
            ids = [candidate.candidate_id for candidate in selected_candidates]
            if selected_id not in ids:
                selected_id = None
            if selected_id is not None:
                tree.selection_set(selected_id)
                tree.focus(selected_id)
        self._cleaner_selected_id = selected_id
        files, size = ScanResult.totals(selected_candidates)
        self.cleaner_total_var.set(f"{files} files · {format_bytes(size)} recoverable" if plan is not None else "")
        self._update_cleaner_detail()

        if plan is None:
            if not busy:
                self.cleaner_status_var.set("Ready. Scans only approved temp, cache, log and crash-dump folders.")
        elif not busy:
            status = f"Scan finished in {plan.duration_ms:.0f} ms · {len(plan.candidates)} cleanup item(s)"
            if plan.truncated:
                status += " · scan limit reached; rescan after cleaning"
            if plan.warnings:
                status += f" · {len(plan.warnings)} warning(s)"
            self.cleaner_status_var.set(status)

        self._enable_button(self.cleaner_scan_btn, not busy, "secondary")
        can_clean = bool(plan is not None and not busy and selected_candidates)
        self._enable_button(self.cleaner_clean_btn, can_clean, "primary")
        backups = self._cleaner_backups
        if backups:
            latest = backups[0]
            self.cleaner_backup_var.set(
                f"{len(backups)} backup(s) available · latest contains {latest.file_count} file(s) "
                f"({format_bytes(latest.size_bytes)}). Existing files are never overwritten on restore."
            )
        else:
            self.cleaner_backup_var.set("No backups yet. Every cleaned file is stored in a backup that you can restore.")
        self._enable_button(self.cleaner_restore_btn, not busy and bool(backups), "secondary")
        self._enable_button(self.cleaner_backups_btn, not busy and bool(backups), "secondary")
        self._enable_button(self.cleaner_folders_btn, not busy, "secondary")
        self._enable_button(self.cleaner_cancel_btn, busy and self._cleaner_cancellable, "secondary")
        self._render_cleaner_backup_window()
        self._render_custom_paths()

    def _cleaner_candidate_by_id(self, candidate_id: str | None) -> CleanupCandidate | None:
        if candidate_id is None or self._cleaner_plan is None:
            return None
        return next((c for c in self._cleaner_plan.candidates if c.candidate_id == candidate_id), None)

    def _update_cleaner_detail(self) -> None:
        candidate = self._cleaner_candidate_by_id(self._cleaner_selected_id)
        text = self.cleaner_detail_text
        text.configure(state=tk.NORMAL)
        text.delete("1.0", "end")
        if candidate is None:
            text.insert("1.0", "Select a cleanup item to see the files it contains. Saved profiles are never listed.")
        elif candidate.kind == "sandbox_session":
            text.insert(
                "1.0",
                f"Temporary sandbox profiles: {candidate.file_count} · {format_bytes(candidate.size_bytes)}. "
                "These expire when cleaned. Saved profiles and backups are kept.",
            )
        else:
            lines = [
                f"{candidate.title} · {candidate.group_label} · {candidate.file_count} file(s) · "
                f"{format_bytes(candidate.size_bytes)}",
                f"Location: {candidate.root}",
            ]
            shown = candidate.files[:120]
            lines.extend(f"  {relative}" for relative in shown)
            if len(candidate.files) > len(shown):
                lines.append(f"  ... and {len(candidate.files) - len(shown)} more file(s).")
            text.insert("1.0", "\n".join(lines))
        text.configure(state=tk.DISABLED)

    def _on_cleaner_select(self, _event=None) -> None:
        if self._rendering:
            return
        selection = self.cleaner_tree.selection()
        selected = selection[0] if selection else None
        self._cleaner_selected_id = None if selected == "_placeholder" else selected
        self._update_cleaner_detail()

    def _cleaner_progress_start(self) -> None:
        try:
            self.cleaner_progress.stop()
            self.cleaner_progress.configure(mode="indeterminate", maximum=100, value=0)
            self.cleaner_progress.start(12)
        except tk.TclError:
            pass

    def _cleaner_progress_stop(self) -> None:
        try:
            self.cleaner_progress.stop()
            self.cleaner_progress.configure(mode="determinate", maximum=100, value=0)
        except tk.TclError:
            pass

    def _start_cleaner_job(self, name: str, worker, on_done, on_progress=None) -> None:
        """Run a cleaner job off the UI thread and deliver results on the UI thread.

        Worker threads only use a thread-safe queue; they never call Tk directly.
        """
        messages: queue.Queue = queue.Queue()

        def emit(done: int, total: int) -> None:
            messages.put(("progress", done, total))

        def run() -> None:
            try:
                result = worker(emit)
            except Exception as exc:
                self.logger.exception("Cleaner worker failed.")
                messages.put(("done", None, exc))
            else:
                messages.put(("done", result, None))

        threading.Thread(target=run, daemon=True, name=name).start()

        def poll() -> None:
            if self._closing:
                return
            try:
                while True:
                    message = messages.get_nowait()
                    if message[0] == "progress":
                        if on_progress is not None:
                            try:
                                on_progress(message[1], message[2])
                            except Exception:
                                self.logger.exception("Cleaner progress handler failed.")
                    else:
                        try:
                            on_done(message[1], message[2])
                        except Exception:
                            # Never leave the page locked in a busy state because
                            # a cosmetic update failed after the job finished.
                            self.logger.exception("Cleaner completion handler failed.")
                            self._cleaner_busy = False
                            self._cleaner_progress_stop()
                        return
            except queue.Empty:
                pass
            try:
                self.after(50, poll)
            except tk.TclError:
                pass

        try:
            self.after(50, poll)
        except tk.TclError:
            pass

    def _on_cleaner_scan(self, auto: bool = False) -> None:
        if self._cleaner_busy or self._closing:
            return
        self._cleaner_busy = True
        self._cleaner_scanning = True
        self._cleaner_cancellable = True
        self._cleaner_job_label = "scan"
        self._cleaner_cancel_event = threading.Event()
        self.cleaner_status_var.set("Scanning approved locations...")
        cancel_event = self._cleaner_cancel_event
        self._start_cleaner_job(
            "hwis-cleaner-scan",
            lambda _emit: self.cleaner.scan(cancel_event=cancel_event),
            lambda plan, error: self._cleaner_scan_done(plan, error, bool(auto)),
        )
        self._cleaner_progress_start()
        self._render_cleaner()

    def _on_cleaner_cancel(self) -> None:
        event = self._cleaner_cancel_event
        if event is not None and self._cleaner_cancellable and not self._closing:
            event.set()
            label = self._cleaner_job_label or "operation"
            if label == "cleanup":
                self.cleaner_status_var.set("Cancelling cleanup safely; moved files are restored...")
            elif label == "restore":
                self.cleaner_status_var.set("Cancelling restore after the current file...")
            else:
                self.cleaner_status_var.set(f"Cancelling {label}...")
            self._enable_button(self.cleaner_cancel_btn, False, "secondary")

    def _cleaner_scan_done(self, plan: ScanResult | None, error: Exception | None, auto: bool = False) -> None:
        self._cleaner_busy = False
        self._cleaner_scanning = False
        self._cleaner_cancellable = False
        self._cleaner_job_label = ""
        self._cleaner_cancel_event = None
        self._cleaner_progress_stop()
        if self._closing:
            return
        self._refresh_cleaner_backups()
        if isinstance(error, CleanerCancelled):
            self.cleaner_status_var.set("Scan cancelled. No files were changed.")
            self.cleaner_result_var.set("Scan cancelled. No files were changed. Scan again when you are ready.")
            self._render_cleaner()
            self._render_cleaner_backup_window()
            return
        if error is not None or plan is None:
            self.cleaner_status_var.set("Scan failed.")
            self._render_cleaner()
            messagebox.showerror(
                APP_NAME,
                f"Cleaner scan failed.\n\n{error}\n\nNo files were changed. Check Diagnostics, then scan again.",
                parent=self,
            )
            return
        self._cleaner_plan = plan
        self._cleaner_selected_id = None
        if not auto:
            self.cleaner_result_var.set(self._cleaner_scan_summary(plan))
        self._render_cleaner()
        self._render_diagnostics()

    def _cleaner_plan_locations(self, groups: list[str]) -> list[str]:
        if self._cleaner_plan is None:
            return []
        locations: list[str] = []
        for candidate in self._cleaner_plan.candidates_for(groups):
            if candidate.kind != "files":
                continue
            root = str(candidate.root)
            if root not in locations:
                locations.append(root)
        return locations

    def _cleaner_scan_summary(self, plan: ScanResult) -> str:
        files, size = ScanResult.totals(list(plan.candidates))
        parts = [f"Scan found {files} file(s) ({format_bytes(size)}) in {len(plan.candidates)} location(s)."]
        if plan.recovered:
            parts.append("Recovered: " + " ".join(plan.recovered))
        if plan.truncated:
            parts.append("A scan limit was reached. Clean, then scan again.")
        if plan.warnings:
            parts.append(f"{len(plan.warnings)} warning(s) logged; see Diagnostics.")
        return " ".join(parts)

    def _on_cleaner_clean(self) -> None:
        if self._cleaner_busy or self._closing or self._cleaner_plan is None:
            return
        groups = self._cleaner_selected_groups()
        if not groups:
            return
        candidates = self._cleaner_plan.candidates_for(groups)
        if not candidates and GROUP_SANDBOX not in groups:
            return
        isolated = bool(getattr(self.cleaner, "isolated", False))
        if not isolated:
            files, size = ScanResult.totals(candidates)
            locations = self._cleaner_plan_locations(groups)
            shown = "\n".join(f"- {location}" for location in locations[:8])
            if len(locations) > 8:
                shown += f"\n- ... and {len(locations) - 8} more folder(s)"
            message = (
                f"Clean {files} file(s) ({format_bytes(size)}) from real game or sandbox locations?\n\n"
                f"{shown or '- Sandbox temporary profiles only'}\n\n"
                "Every removed file is moved into a backup first. Saved data and protected folders are excluded.\n\n"
                "Continue?"
            )
            if not messagebox.askyesno(
                "Clean real files?", message, parent=self, icon="warning"
            ):
                return
        passphrase = self.cleaner_passphrase_var.get()
        if passphrase:
            if not passphrase_encryption_available():
                messagebox.showerror(
                    APP_NAME,
                    "Passphrase backup encryption is not available on this system "
                    "(the cryptography package is missing). Clear the passphrase, then clean again.\n\nNo files were changed.",
                    parent=self,
                )
                return
            if len(passphrase) < 8:
                messagebox.showerror(
                    APP_NAME,
                    "The backup passphrase needs at least 8 characters. "
                    "Enter a longer passphrase or clear it, then clean again.\n\nNo files were changed.",
                    parent=self,
                )
                return
        self._cleaner_busy = True
        self._cleaner_scanning = False
        self._cleaner_cancellable = True
        self._cleaner_job_label = "cleanup"
        self._cleaner_cancel_event = threading.Event()
        cancel_event = self._cleaner_cancel_event
        self.cleaner_status_var.set("Cleaning selected items...")
        plan = self._cleaner_plan
        confirm_real = not isolated

        def work(emit):
            state = {"last": -1}

            def progress(stage: str, done: int, total: int) -> None:
                if stage != "cleaning":
                    return
                if done in (0, total) or done - state["last"] >= 25:
                    state["last"] = done
                    emit(done, total)

            return self.cleaner.clean(
                plan,
                groups,
                progress=progress,
                confirm_real_host=confirm_real,
                cancel_event=cancel_event,
                passphrase=passphrase or None,
            )

        self._start_cleaner_job(
            "hwis-cleaner-clean",
            work,
            self._cleaner_clean_done,
            on_progress=self._cleaner_progress_tick,
        )
        self._cleaner_progress_start()
        self._render_cleaner()

    def _cleaner_progress_tick(self, done: int, total: int) -> None:
        if not self._cleaner_busy or self._closing:
            return
        try:
            self.cleaner_progress.stop()
            self.cleaner_progress.configure(mode="determinate", maximum=max(1, total), value=done)
            if total:
                self.cleaner_status_var.set(f"Cleaning selected items... {done}/{total} file(s)")
        except tk.TclError:
            pass

    def _cleaner_clean_done(self, result, error: Exception | None) -> None:
        self._cleaner_busy = False
        self._cleaner_cancellable = False
        self._cleaner_job_label = ""
        self._cleaner_cancel_event = None
        self._cleaner_progress_stop()
        if self._closing:
            return
        self._refresh_cleaner_backups()
        if isinstance(error, CleanerCancelled):
            self.cleaner_status_var.set("Cleanup cancelled.")
            self.cleaner_result_var.set(str(error))
            self._render_cleaner()
            return
        if error is not None or result is None:
            self.cleaner_status_var.set("Cleanup failed.")
            self.cleaner_result_var.set(f"Cleanup stopped: {error}")
            self._render_cleaner()
            messagebox.showerror(APP_NAME, f"Cleaner failed.\n\n{error}", parent=self)
            return
        # Do not keep the passphrase in the entry after a finished cleanup.
        self.cleaner_passphrase_var.set("")
        self.cleaner_result_var.set(self._cleaner_clean_summary(result))
        self.cleaner_status_var.set("Cleanup complete. Refreshing preview...")
        self._cleaner_plan = None
        self._cleaner_selected_id = None
        self._render_cleaner()
        self._render_diagnostics()
        self._on_cleaner_scan(auto=True)

    def _cleaner_clean_summary(self, result) -> str:
        parts: list[str] = []
        if result.file_count:
            parts.append(f"Removed {result.file_count} file(s) ({format_bytes(result.removed_bytes)}).")
        if result.sandbox_temp_removed:
            parts.append(f"Expired {result.sandbox_temp_removed} temporary sandbox profile(s).")
        if not parts:
            parts.append("Nothing needed cleaning.")
        if result.backup_id:
            parts.append("Backup created. Use Restore last backup to undo.")
        if result.errors:
            parts.append(f"{len(result.errors)} item(s) could not be cleaned; see Diagnostics for details.")
        if result.skipped:
            parts.append(f"{len(result.skipped)} item(s) were already gone or skipped.")
        parts.append(f"Finished in {result.duration_ms:.0f} ms.")
        return " ".join(parts)

    def _ask_backup_passphrase(self, action: str, parent=None) -> tuple[bool, str | None]:
        """Ask for a backup passphrase. Returns (proceed, passphrase)."""
        phrase = simpledialog.askstring(
            APP_NAME,
            f"Enter the backup passphrase to {action} this passphrase-protected backup:",
            show="*",
            parent=parent or self,
        )
        if phrase is None:
            return False, None
        return True, phrase or None

    def _on_cleaner_restore(self, backup_id: str | None = None, passphrase: str | None = None) -> None:
        if self._cleaner_busy or self._closing:
            return
        if not self._cleaner_backups:
            return
        record = None
        if backup_id is None:
            record = self._cleaner_backups[0]
        else:
            record = next((item for item in self._cleaner_backups if item.backup_id == backup_id), None)
        if record is not None and record.encryption == "passphrase" and passphrase is None:
            proceed, passphrase = self._ask_backup_passphrase(
                "restore", parent=self._cleaner_backup_window or self
            )
            if not proceed:
                self.cleaner_status_var.set("Restore cancelled. No files were changed.")
                return
        self._cb_status_sticky = None
        self._cleaner_busy = True
        self._cleaner_scanning = False
        self._cleaner_cancellable = True
        self._cleaner_job_label = "restore"
        self._cleaner_cancel_event = threading.Event()
        cancel_event = self._cleaner_cancel_event
        label = "the latest backup" if backup_id is None else "the selected backup"
        self.cleaner_status_var.set(f"Restoring {label}...")
        self._start_cleaner_job(
            "hwis-cleaner-restore",
            lambda _emit: self.cleaner.restore_backup(
                backup_id, cancel_event=cancel_event, passphrase=passphrase
            ),
            self._cleaner_restore_done,
        )
        self._cleaner_progress_start()
        self._render_cleaner()
        self._render_cleaner_backup_window()

    def _cleaner_restore_done(self, result, error: Exception | None) -> None:
        self._cleaner_busy = False
        self._cleaner_cancellable = False
        self._cleaner_job_label = ""
        self._cleaner_cancel_event = None
        self._cleaner_progress_stop()
        if self._closing:
            return
        self._refresh_cleaner_backups()
        if error is not None or result is None:
            self.cleaner_status_var.set("Restore failed.")
            self.cleaner_result_var.set(f"Restore failed: {error}")
            self._render_cleaner()
            self._render_cleaner_backup_window()
            messagebox.showerror(
                APP_NAME,
                f"Cleaner restore failed.\n\n{error}\n\nThe backup was kept. Check Diagnostics, then try again.",
                parent=self._cleaner_backup_window or self,
            )
            return
        self.cleaner_result_var.set(result.message)
        self.cleaner_status_var.set("Restore finished. Refreshing preview...")
        self._cleaner_plan = None
        self._cleaner_selected_id = None
        self._render_cleaner()
        self._render_cleaner_backup_window()
        self._render_diagnostics()
        self._cb_status_sticky = (
            f"Restore problem: {result.message}" if result.errors or result.conflicts else None
        )
        self._render_cleaner_backup_window()
        self._on_cleaner_scan(auto=True)

    # ------------------------------------------------------------------ cleaner backups dialog
    def _open_cleaner_backups(self) -> None:
        if self._cleaner_busy or self._closing:
            return
        window = self._cleaner_backup_window
        if window is not None:
            try:
                if window.winfo_exists():
                    window.deiconify()
                    window.lift()
                    window.focus_set()
                    self._render_cleaner_backup_window()
                    return
            except tk.TclError:
                pass
        window = tk.Toplevel(self)
        window.title(f"{APP_NAME} - Cleaner backups")
        window.configure(bg=T.BG)
        window.geometry(f"{S(980)}x{S(690)}")
        window.minsize(S(820), S(600))
        window.transient(self)
        window.protocol("WM_DELETE_WINDOW", self._close_cleaner_backups)
        self._cleaner_backup_window = window

        header = tk.Frame(window, bg=T.BG)
        header.pack(fill="x", padx=S(20), pady=(S(18), S(10)))
        tk.Label(
            header,
            text="Cleaner backups",
            font=font(15, "bold"),
            bg=T.BG,
            fg=T.TEXT,
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Restore, verify or delete an individual cleanup backup. Restore checks SHA-256 integrity first "
            "and never overwrites existing files.",
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(900),
        ).pack(anchor="w", pady=(S(3), 0))

        table = tk.Frame(window, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        table.pack(fill="both", expand=True, padx=S(20))
        frame, tree = self._tree(
            table,
            [
                ("created", "Created", 145, True),
                ("groups", "Game / option", 290, False),
                ("files", "Files", 55, False),
                ("size", "Content", 85, False),
                ("stored", "Stored", 85, False),
                ("integrity", "Integrity", 122, False),
                ("encrypted", "Encrypted", 82, False),
            ],
            height=7,
        )
        frame.pack(fill="both", expand=True, padx=S(8), pady=S(8))
        tree.bind("<<TreeviewSelect>>", self._on_cb_select)
        self._cb_tree = tree

        detail_frame, self._cb_detail = self._text_area(window, height=6)
        detail_frame.pack(fill="x", padx=S(20), pady=(S(8), 0))

        actions = tk.Frame(window, bg=T.BG)
        actions.pack(fill="x", padx=S(20), pady=(S(12), S(6)))
        self._cb_buttons = {}
        for key, text, command, kind in (
            ("restore", "Restore selected", self._on_cb_restore, "primary"),
            ("delete", "Delete selected", self._on_cb_delete, "danger"),
            ("verify", "Verify all", self._on_cb_verify, "secondary"),
        ):
            button = self._button(actions, text, command, kind)
            button.pack(side="left", padx=(0, S(8)))
            self._cb_buttons[key] = button
        close_btn = self._button(actions, "Close", self._close_cleaner_backups, "secondary")
        close_btn.pack(side="right")
        tk.Label(
            window,
            textvariable=self._cb_status_var,
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(920),
        ).pack(fill="x", padx=S(20), pady=(0, S(14)))
        self._render_cleaner_backup_window()

    def _close_cleaner_backups(self) -> None:
        window = self._cleaner_backup_window
        self._cleaner_backup_window = None
        self._cb_status_sticky = None
        self._cb_tree = None
        self._cb_detail = None
        self._cb_buttons = {}
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass

    def _render_cleaner_backup_window(self) -> None:
        window = self._cleaner_backup_window
        tree = self._cb_tree
        if window is None or tree is None:
            return
        try:
            if not window.winfo_exists() or not tree.winfo_exists():
                return
        except tk.TclError:
            return
        selected = tree.selection()
        selected_id = selected[0] if selected else None
        # Never call into the cleaner while a worker holds its lock: this render
        # runs whenever a job starts. Use the UI-thread cache while busy; job
        # completion handlers refresh it before the next render.
        if not self._cleaner_busy:
            try:
                self._cleaner_backups = self.cleaner.list_backups()
            except Exception as exc:
                self._cb_status_var.set(f"Could not read cleaner backups: {exc}")
                return
        backups = self._cleaner_backups
        tree.delete(*tree.get_children())
        ids: list[str] = []
        for record in backups:
            ids.append(record.backup_id)
            groups = ", ".join(GROUP_LABELS.get(group, group) for group in record.groups)
            tree.insert(
                "",
                "end",
                iid=record.backup_id,
                values=(
                    _format_local(record.created_at),
                    groups,
                    record.file_count,
                    format_bytes(record.size_bytes),
                    format_bytes(record.stored_bytes or record.size_bytes),
                    "SHA-256 recorded" if record.verified else "Legacy (size)",
                    "Passphrase"
                    if record.encryption == "passphrase"
                    else "DPAPI"
                    if record.encryption == "dpapi" or record.encrypted
                    else "Off",
                ),
            )
        if selected_id in ids:
            tree.selection_set(selected_id)
            tree.focus(selected_id)
        stored_total = sum(record.stored_bytes or record.size_bytes for record in backups)
        content_total = sum(record.size_bytes for record in backups)
        self._cb_status_var.set(
            self._cb_status_sticky
            or (
                f"{len(backups)} backup(s) · {format_bytes(stored_total)} stored · "
                f"{format_bytes(content_total)} original content. Existing files are never overwritten on restore."
            )
        )
        self._on_cb_select()

    def _cb_selected_id(self) -> str | None:
        tree = self._cb_tree
        if tree is None:
            return None
        try:
            selection = tree.selection()
        except tk.TclError:
            return None
        return selection[0] if selection else None

    def _on_cb_select(self, _event=None) -> None:
        tree = self._cb_tree
        detail = self._cb_detail
        if tree is None or detail is None:
            return
        try:
            if not tree.winfo_exists() or not detail.winfo_exists():
                return
        except tk.TclError:
            return
        selected = self._cb_selected_id()
        record = next((item for item in self._cleaner_backups if item.backup_id == selected), None)
        detail.configure(state=tk.NORMAL)
        detail.delete("1.0", "end")
        if record is None:
            detail.insert("1.0", "Select a backup to see its creation date, original locations, integrity status and storage use.")
        else:
            groups = ", ".join(GROUP_LABELS.get(group, group) for group in record.groups)
            lines = [
                f"Created: {_format_local(record.created_at)}",
                f"Games: {groups} · Files: {record.file_count}",
                f"Original content: {format_bytes(record.size_bytes)} · Backup storage: "
                f"{format_bytes(record.stored_bytes or record.size_bytes)}",
                "Integrity: SHA-256 checksums recorded at backup time. Use Verify all to read and check every backup file now."
                if record.verified
                else "Integrity: legacy backup without checksums. Size is checked on restore.",
                "Encryption: passphrase (portable AES-256-GCM; the passphrase is not stored)."
                if record.encryption == "passphrase"
                else "Encryption: Windows DPAPI (same Windows user and this computer only)."
                if record.encryption == "dpapi" or record.encrypted
                else "Encryption: off (backup files are stored unencrypted).",
                "Original locations:",
            ]
            shown = record.locations[:8]
            lines.extend(f"  {location}" for location in shown)
            if len(record.locations) > len(shown):
                lines.append(f"  ... and {len(record.locations) - len(shown)} more folder(s).")
            detail.insert("1.0", "\n".join(lines))
        detail.configure(state=tk.DISABLED)
        has_selection = record is not None and not self._cleaner_busy
        self._enable_button(self._cb_buttons.get("restore"), has_selection, "primary")
        self._enable_button(self._cb_buttons.get("delete"), has_selection, "danger")
        self._enable_button(self._cb_buttons.get("verify"), not self._cleaner_busy, "secondary")

    def _on_cb_restore(self) -> None:
        if self._cleaner_busy or self._closing:
            return
        self._cb_status_sticky = None
        backup_id = self._cb_selected_id()
        if backup_id is None:
            return
        record = next((item for item in self._cleaner_backups if item.backup_id == backup_id), None)
        if record is None:
            self._render_cleaner_backup_window()
            return
        message = (
            f"Restore {record.file_count} file(s) ({format_bytes(record.size_bytes)}) from the backup created "
            f"{_format_local(record.created_at)}?\n\n"
            "SHA-256 integrity is checked first. Existing files are never overwritten; only missing files are restored."
        )
        if not messagebox.askyesno(
            "Restore selected cleaner backup?", message, parent=self._cleaner_backup_window, icon="question"
        ):
            return
        passphrase: str | None = None
        if record.encryption == "passphrase":
            proceed, passphrase = self._ask_backup_passphrase(
                "restore", parent=self._cleaner_backup_window
            )
            if not proceed:
                self._cb_status_sticky = "Restore cancelled. No files were changed."
                self._render_cleaner_backup_window()
                return
        self._on_cleaner_restore(backup_id, passphrase=passphrase)

    def _on_cb_delete(self) -> None:
        if self._cleaner_busy or self._closing:
            return
        self._cb_status_sticky = None
        backup_id = self._cb_selected_id()
        if backup_id is None:
            return
        record = next((item for item in self._cleaner_backups if item.backup_id == backup_id), None)
        if record is None:
            self._render_cleaner_backup_window()
            return
        if not messagebox.askyesno(
            "Delete selected cleaner backup?",
            f"Delete the backup from {_format_local(record.created_at)} permanently?\n\n"
            f"It contains {record.file_count} file(s) ({format_bytes(record.size_bytes)}). "
            "Deleted files in this backup can no longer be restored. This cannot be undone.",
            parent=self._cleaner_backup_window,
            icon="warning",
        ):
            return
        self._cleaner_busy = True
        self._cleaner_scanning = False
        self._cleaner_cancellable = False
        self._cleaner_job_label = "delete"
        self.cleaner_status_var.set("Deleting selected cleaner backup...")
        self._cb_status_var.set("Deleting selected backup...")
        self._start_cleaner_job(
            "hwis-cleaner-delete",
            lambda _emit: self.cleaner.delete_backup(backup_id),
            self._cleaner_delete_done,
        )
        self._cleaner_progress_start()
        self._render_cleaner()

    def _cleaner_delete_done(self, deleted, error: Exception | None) -> None:
        self._cleaner_busy = False
        self._cleaner_job_label = ""
        self._cleaner_progress_stop()
        if self._closing:
            return
        self._refresh_cleaner_backups()
        self._render_cleaner()
        self._render_cleaner_backup_window()
        if error is not None:
            self._cb_status_var.set(f"Could not delete the backup: {error}. The backup was kept.")
            messagebox.showerror(
                APP_NAME,
                f"Could not delete the cleaner backup.\n\n{error}\n\nThe backup was kept. Close files that use it and try again.",
                parent=self._cleaner_backup_window or self,
            )
            return
        if not deleted:
            self._cb_status_var.set("The selected backup was not found.")
            return
        self._cb_status_var.set("Deleted selected backup.")
        self._toast("Deleted selected cleaner backup.")
        self._render_diagnostics()

    def _on_cb_verify(self) -> None:
        if self._cleaner_busy or self._closing:
            return
        self._cb_status_sticky = None
        passphrase: str | None = None
        if any(record.encryption == "passphrase" for record in self._cleaner_backups):
            proceed, passphrase = self._ask_backup_passphrase(
                "verify", parent=self._cleaner_backup_window or self
            )
            if not proceed:
                self._cb_status_var.set("Verification cancelled. No files were changed.")
                return
        self._cleaner_busy = True
        self._cleaner_scanning = False
        self._cleaner_cancellable = True
        self._cleaner_job_label = "verification"
        self._cleaner_cancel_event = threading.Event()
        cancel_event = self._cleaner_cancel_event
        self._cb_status_var.set("Checking backup files and SHA-256 checksums...")
        self._start_cleaner_job(
            "hwis-cleaner-verify",
            lambda _emit: self.cleaner.verify_backups(cancel_event=cancel_event, passphrase=passphrase),
            self._cleaner_verify_done,
        )
        self._cleaner_progress_start()
        self._render_cleaner()

    def _cleaner_verify_done(self, report, error: Exception | None) -> None:
        self._cleaner_busy = False
        self._cleaner_cancellable = False
        self._cleaner_job_label = ""
        self._cleaner_cancel_event = None
        self._cleaner_progress_stop()
        if self._closing:
            return
        self._render_cleaner()
        self._render_cleaner_backup_window()
        if isinstance(error, CleanerCancelled):
            self._cb_status_var.set(str(error))
            return
        if error is not None or report is None:
            self._cb_status_var.set(f"Integrity check failed: {error}")
            messagebox.showerror(
                APP_NAME,
                f"Could not verify the cleaner backups.\n\n{error}\n\nCheck that the backup folder is readable, then try again.",
                parent=self._cleaner_backup_window or self,
            )
            return
        text = (
            f"Integrity check: {report.verified} verified, {report.legacy} legacy, "
            f"{report.locked} locked, {report.failed} failed · {report.total_files} file(s) · "
            f"{format_bytes(report.total_bytes)}."
        )
        if report.locked:
            text += " Locked backups need their passphrase to verify. Run Verify all again and enter it."
        if report.issues:
            text += f" First problem: {report.issues[0]}"
        self._cb_status_var.set(text)
        self._toast(
            f"Cleaner backup integrity: {report.verified} verified, {report.failed} failed.",
            kind="error" if report.failed else "ok",
        )

    # ------------------------------------------------------------------ custom folder dialog
    def _open_custom_paths(self) -> None:
        if self._cleaner_busy or self._closing:
            return
        window = self._folder_window
        if window is not None:
            try:
                if window.winfo_exists():
                    window.deiconify()
                    window.lift()
                    window.focus_set()
                    self._render_custom_paths()
                    return
            except tk.TclError:
                pass
        window = tk.Toplevel(self)
        window.title(f"{APP_NAME} - Custom installation folders")
        window.configure(bg=T.BG)
        window.geometry(f"{S(800)}x{S(540)}")
        window.minsize(S(680), S(460))
        window.transient(self)
        window.protocol("WM_DELETE_WINDOW", self._close_custom_paths)
        self._folder_window = window

        header = tk.Frame(window, bg=T.BG)
        header.pack(fill="x", padx=S(20), pady=(S(18), S(10)))
        tk.Label(
            header,
            text="Custom installation folders",
            font=font(15, "bold"),
            bg=T.BG,
            fg=T.TEXT,
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Add a game folder here instead of editing settings.json. Each folder is checked for game files "
            "before it is saved. Removing a folder never deletes its files.",
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(740),
        ).pack(anchor="w", pady=(S(3), 0))

        table = tk.Frame(window, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        table.pack(fill="both", expand=True, padx=S(20))
        frame, tree = self._tree(
            table,
            [
                ("game", "Game", 150, False),
                ("path", "Folder", 520, True),
            ],
            height=7,
        )
        frame.pack(fill="both", expand=True, padx=S(8), pady=S(8))
        tree.bind("<<TreeviewSelect>>", self._on_folder_select)
        self._folder_tree = tree
        tk.Label(
            window,
            text="Rust folders need RustClient.exe or RustClient_Data. Robrun folders need Robrun.exe "
            "(or another ROB RUN name) or Robrun_Data.",
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(740),
        ).pack(fill="x", padx=S(20), pady=(S(8), 0))

        actions = tk.Frame(window, bg=T.BG)
        actions.pack(fill="x", padx=S(20), pady=(S(12), S(6)))
        self._folder_buttons = {}
        for key, text, command in (
            ("rust", "Add Rust folder...", lambda: self._on_folder_add(GROUP_RUST)),
            ("robrun", "Add Robrun folder...", lambda: self._on_folder_add(GROUP_ROBRUN)),
            ("remove", "Remove selected", self._on_folder_remove),
        ):
            button = self._button(actions, text, command, "secondary")
            button.pack(side="left", padx=(0, S(8)))
            self._folder_buttons[key] = button
        close_btn = self._button(actions, "Close", self._close_custom_paths, "secondary")
        close_btn.pack(side="right")
        tk.Label(
            window,
            textvariable=self._folder_status_var,
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(750),
        ).pack(fill="x", padx=S(20), pady=(0, S(14)))
        self._render_custom_paths()

    def _close_custom_paths(self) -> None:
        window = self._folder_window
        self._folder_window = None
        self._folder_tree = None
        self._folder_rows = []
        self._folder_buttons = {}
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass
        self._refresh_game_status_after_folders()

    def _render_custom_paths(self) -> None:
        window = self._folder_window
        tree = self._folder_tree
        if window is None or tree is None:
            return
        try:
            if not window.winfo_exists() or not tree.winfo_exists():
                return
        except tk.TclError:
            return
        selected = tree.selection()
        selected_index = selected[0] if selected else None
        try:
            paths = self.cleaner.custom_paths()
        except Exception as exc:
            self._folder_status_var.set(f"Could not read custom folders: {exc}")
            return
        rows: list[tuple[str, Path]] = []
        for group, key in ((GROUP_RUST, "rust"), (GROUP_ROBRUN, "robrun")):
            for path in paths.get(key, ()):
                rows.append((group, path))
        self._folder_rows = rows
        tree.delete(*tree.get_children())
        for index, (group, path) in enumerate(rows):
            tree.insert("", "end", iid=str(index), values=(GROUP_LABELS.get(group, group), str(path)))
        if selected_index is not None and selected_index in {str(i) for i in range(len(rows))}:
            tree.selection_set(selected_index)
            tree.focus(selected_index)
        total = len(rows)
        self._folder_status_var.set(
            f"{total} custom folder(s) saved. Changes are saved immediately and a rescan starts automatically."
            if total
            else "No custom folders saved. Use the buttons above to add one."
        )
        busy = self._cleaner_busy
        has_selection = bool(tree.selection()) and not busy
        for key in ("rust", "robrun"):
            self._enable_button(self._folder_buttons.get(key), not busy, "secondary")
        self._enable_button(self._folder_buttons.get("remove"), has_selection, "secondary")

    def _on_folder_select(self, _event=None) -> None:
        tree = self._folder_tree
        if tree is None:
            return
        try:
            has_selection = bool(tree.selection()) and not self._cleaner_busy
        except tk.TclError:
            return
        self._enable_button(self._folder_buttons.get("remove"), has_selection, "secondary")

    def _selected_custom_folder(self) -> tuple[str, Path] | None:
        tree = self._folder_tree
        if tree is None:
            return None
        try:
            selection = tree.selection()
        except tk.TclError:
            return None
        if not selection:
            return None
        try:
            return self._folder_rows[int(selection[0])]
        except (ValueError, IndexError):
            return None

    def _on_folder_add(self, group: str) -> None:
        if self._cleaner_busy or self._closing:
            return
        folder = filedialog.askdirectory(
            parent=self._folder_window or self,
            title="Choose Rust installation folder" if group == GROUP_RUST else "Choose Robrun installation folder",
            mustexist=True,
        )
        if not folder:
            return
        try:
            self.cleaner.add_custom_path(group, folder)
        except (CleanerError, SandboxError) as exc:
            self._folder_status_var.set(f"Folder not added: {exc}")
            messagebox.showerror(
                APP_NAME, f"The folder was not added.\n\n{exc}", parent=self._folder_window or self
            )
            return
        self._folder_status_var.set(f"Added {GROUP_LABELS.get(group, group)} folder. The setting was saved.")
        self._render_custom_paths()
        self._toast(f"Added custom {GROUP_LABELS.get(group, group)} folder.")
        if not self._cleaner_busy:
            self._on_cleaner_scan(auto=True)
        self._refresh_game_status_after_folders()

    def _on_folder_remove(self) -> None:
        if self._cleaner_busy or self._closing:
            return
        selected = self._selected_custom_folder()
        if selected is None:
            return
        group, path = selected
        try:
            self.cleaner.remove_custom_path(group, path)
        except (CleanerError, SandboxError) as exc:
            self._folder_status_var.set(f"Folder not removed: {exc}")
            messagebox.showerror(
                APP_NAME, f"The folder was not removed.\n\n{exc}", parent=self._folder_window or self
            )
            return
        self._folder_status_var.set("Removed the custom folder. No files on disk were deleted.")
        self._render_custom_paths()
        self._toast("Removed custom installation folder.")
        if not self._cleaner_busy:
            self._on_cleaner_scan(auto=True)

    # ------------------------------------------------------------------ saved page
    def _build_saved_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["saved"] = page
        self._page_header(
            page,
            "Saved profiles",
            "Saved profiles are durable and stay across app session restarts. Temporary simulated profiles never appear here.",
        )

        body = tk.Frame(page, bg=T.BG)
        body.pack(fill="both", expand=True, padx=S(28))
        body.grid_rowconfigure(0, weight=1)
        body.grid_columnconfigure(0, weight=3, uniform="saved")
        body.grid_columnconfigure(1, weight=2, uniform="saved")

        list_card, list_inner = self._card(body, T.TEAL)
        list_card.grid(row=0, column=0, sticky="nsew", padx=(0, S(8)))
        tk.Label(list_inner, text="PROFILE LIBRARY", font=font(8, "bold"), bg=T.CARD, fg=T.TEAL, anchor="w").pack(
            fill="x"
        )
        tk.Label(
            list_inner,
            text="Select a profile to see its details. Double-click to load it into the workspace.",
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(440),
        ).pack(fill="x", pady=(S(4), S(8)))

        self.saved_tree_frame, self.saved_tree = self._tree(
            list_inner,
            [
                ("name", "Name", 160, True),
                ("updated", "Updated", 128, False),
                ("tpm", "vTPM", 54, False),
                ("short_id", "Profile", 78, False),
            ],
            height=11,
        )
        self.saved_tree_frame.pack(fill="both", expand=True)
        self.saved_tree.bind("<<TreeviewSelect>>", self._on_saved_select)
        self.saved_tree.bind("<Double-1>", self._on_saved_double_click)

        detail_card, detail_inner = self._card(body, T.AMBER_BRIGHT)
        detail_card.grid(row=0, column=1, sticky="nsew", padx=(S(8), 0))
        tk.Label(detail_inner, text="SELECTED PROFILE", font=font(8, "bold"), bg=T.CARD, fg=T.AMBER, anchor="w").pack(
            fill="x"
        )
        saved_detail_frame, self.saved_detail_text = self._text_area(detail_inner, height=13)
        saved_detail_frame.pack(fill="both", expand=True, pady=(S(8), 0))

        actions = tk.Frame(page, bg=T.BG)
        actions.pack(fill="x", padx=S(28), pady=(S(14), S(14)))
        self.load_saved_btn = self._button(actions, "Load into workspace", self._on_load_saved, "primary")
        self.load_saved_btn.pack(side="left", padx=(0, S(8)))
        self.export_saved_btn = self._button(actions, "Export VM bundle...", self._on_export_saved, "secondary")
        self.export_saved_btn.pack(side="left", padx=(0, S(8)))
        self.saved_restore_btn = self._button(
            actions, "Restore last backup", self._on_restore_saved_backup, "secondary"
        )
        self.saved_restore_btn.pack(side="left", padx=(0, S(8)))
        self.saved_backups_btn = self._button(actions, "Backups...", self._open_backup_manager, "secondary")
        self.saved_backups_btn.pack(side="left", padx=(0, S(8)))
        self.delete_saved_btn = self._button(actions, "Delete", self._on_delete_saved, "danger")
        self.delete_saved_btn.pack(side="left")
        tk.Label(
            actions,
            textvariable=self.saved_count_var,
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="e",
        ).pack(side="right")

    # ------------------------------------------------------------------ compatibility page
    def _build_compatibility_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["compatibility"] = page
        _, header_actions = self._page_header(
            page,
            "Compatibility",
            "Read-only checks for this host and the selected simulated profile. Checks explain what works now and what needs setup.",
        )
        self.compat_refresh_btn = self._button(header_actions, "Run checks", self._on_run_checks, "secondary")
        self.compat_refresh_btn.pack(side="right")

        summary = tk.Frame(page, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        summary.pack(fill="x", padx=S(28))
        self.compat_overall_label = tk.Label(
            summary,
            textvariable=self.compat_overall_var,
            font=font(11, "bold"),
            bg=T.CARD,
            fg=T.TEXT,
            anchor="w",
            padx=S(16),
            pady=S(11),
        )
        self.compat_overall_label.pack(side="left")
        tk.Label(
            summary,
            textvariable=self.compat_counts_var,
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            anchor="e",
            padx=S(16),
        ).pack(side="right")

        callout = tk.Frame(page, bg=T.SUBTLE_BG, highlightthickness=1, highlightbackground=T.BORDER)
        callout.pack(fill="x", padx=S(28), pady=(S(10), 0))
        callout_text = tk.Frame(callout, bg=T.SUBTLE_BG)
        callout_text.pack(side="left", fill="x", expand=True, padx=S(16), pady=S(11))
        tk.Label(
            callout_text,
            textvariable=self.compat_tpm_title_var,
            font=font(9, "bold"),
            bg=T.SUBTLE_BG,
            fg=T.TEXT,
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            callout_text,
            textvariable=self.compat_tpm_detail_var,
            font=font(9),
            bg=T.SUBTLE_BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(650),
        ).pack(fill="x", pady=(S(3), 0))
        self.compat_tpm_badge = tk.Label(
            callout,
            textvariable=self.compat_tpm_badge_var,
            font=font(7, "bold"),
            bg=T.DISABLED_BG,
            fg=T.MUTED,
            padx=S(9),
            pady=S(5),
        )
        self.compat_tpm_badge.pack(side="right", anchor="n", padx=S(14), pady=S(12))

        table_card = tk.Frame(page, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        table_card.pack(fill="both", expand=True, padx=S(28), pady=(S(10), 0))
        _, self.compat_tree = self._tree(
            table_card,
            [
                ("status", "Status", 58, False),
                ("area", "Area", 84, False),
                ("check", "Check", 190, False),
                ("detail", "Detail", 520, True),
            ],
            height=9,
        )
        self.compat_tree.master.pack(fill="both", expand=True, padx=S(8), pady=S(8))
        self.compat_tree.bind("<<TreeviewSelect>>", self._on_compat_select)

        tk.Label(
            page,
            textvariable=self.compat_detail_var,
            font=font(8),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(900),
        ).pack(fill="x", padx=S(28), pady=(S(8), S(14)))

    # ------------------------------------------------------------------ diagnostics page
    def _build_diagnostics_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["diagnostics"] = page
        _, header_actions = self._page_header(
            page,
            "Diagnostics",
            "Diagnostic report, recent activity and log location. Reports never include raw physical identifiers.",
        )
        self.diag_refresh_btn = self._button(header_actions, "Refresh", self._on_refresh_diagnostics, "secondary")
        self.diag_refresh_btn.pack(side="right", padx=(S(8), 0))
        self.save_report_btn = self._button(header_actions, "Save report...", self._on_save_report, "primary")
        self.save_report_btn.pack(side="right")

        body = tk.Frame(page, bg=T.BG)
        body.pack(fill="both", expand=True, padx=S(28), pady=(0, S(16)))
        body.grid_columnconfigure(0, weight=1)
        body.grid_rowconfigure(0, weight=3)
        body.grid_rowconfigure(1, weight=2)

        report_card, report_inner = self._card(body, T.TEAL)
        report_card.grid(row=0, column=0, sticky="nsew", pady=(0, S(7)))
        tk.Label(
            report_inner,
            text="DIAGNOSTIC REPORT",
            font=font(8, "bold"),
            bg=T.CARD,
            fg=T.TEAL,
            anchor="w",
        ).pack(fill="x", pady=(0, S(7)))
        diag_report_frame, self.diag_report_text = self._text_area(report_inner, height=10)
        diag_report_frame.pack(fill="both", expand=True)

        log_card, log_inner = self._card(body, T.AMBER_BRIGHT)
        log_card.grid(row=1, column=0, sticky="nsew", pady=(S(7), 0))
        tk.Label(
            log_inner,
            text="RECENT ACTIVITY",
            font=font(8, "bold"),
            bg=T.CARD,
            fg=T.AMBER,
            anchor="w",
        ).pack(fill="x", pady=(0, S(7)))
        diag_log_frame, self.diag_log_text = self._text_area(log_inner, height=8)
        diag_log_frame.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ navigation
    def _show_page(self, key: str) -> None:
        if key == "manage":
            key = "profiles"
        if key not in self.pages:
            key = "home"
        self.current_page = key
        self.pages[key].tkraise()
        if key in getattr(self, "_mgmt_pages", set()) or key == "manage":
            if not self._sidebar_shown:
                self.sidebar.pack(side="left", fill="y", before=self.content)
                self._sidebar_shown = True
        else:
            if self._sidebar_shown:
                self.sidebar.pack_forget()
                self._sidebar_shown = False
        if key in ("home", "game", "identity", "progress", "result"):
            nav_key = "home"
        elif key in ("profiles", "manage"):
            nav_key = "profiles"
        elif key == "backups":
            nav_key = "backups"
        else:
            nav_key = "settings"
        self._set_nav_active(nav_key)
        if key == "home":
            self._render_home()
        elif key == "game":
            self._render_game()
        elif key == "identity":
            self._render_identity()
        elif key == "profiles":
            self._render_profiles()
        elif key == "backups":
            self._render_backups()
        elif key == "settings":
            self._render_settings()
        elif key == "cleaner":
            self._render_cleaner()
            if self._cleaner_plan is None and not self._cleaner_busy:
                self._on_cleaner_scan()
        elif key == "saved":
            self._render_saved()
        elif key == "compatibility":
            self._render_compatibility()
        elif key == "diagnostics":
            self._render_diagnostics()
        self._update_footer()

    # ------------------------------------------------------------------ rendering
    def refresh_all(self) -> None:
        self._rendering = True
        try:
            self._render_env_status()
            self._render_workspace()
            self._render_saved()
            self._render_compatibility()
            self._refresh_cleaner_backups()
            self._render_cleaner()
            # Build the diagnostic report only while the Diagnostics page is
            # visible. The report runs the encryption self-test, which loads
            # the cryptography package (about 35 MB and 300 ms at startup).
            if self.current_page == "diagnostics":
                self._render_diagnostics()
            self._refresh_flow_views()
        finally:
            self._rendering = False

    def _render_env_status(self) -> None:
        service = self.service
        active = service.environment_active
        self.env_status_var.set("SIMULATION ACTIVE" if active else "SIMULATION ENDED")
        self.env_dot.configure(fg=T.GREEN_BRIGHT if active else "#F87171")
        self.env_session_var.set(
            f"Session {shorten_session_id(service.session_id)}" if active and service.session_id else "No active session"
        )
        self.env_hint_var.set(
            "Temporary profiles expire on restart or shutdown."
            if active
            else "Generate and save are paused until the app session starts."
        )
        for button in (self.env_start_btn, self.env_restart_btn, self.env_shutdown_btn):
            button.pack_forget()
        if active:
            self.env_restart_btn.pack(side="left", padx=(0, S(6)))
            self.env_shutdown_btn.pack(side="left")
        else:
            self.env_start_btn.pack(side="left", fill="x", expand=True)

    def _render_workspace(self) -> None:
        service = self.service
        active = service.environment_active
        profile = service.current_profile
        snapshot = service.inventory

        # ---- physical side
        tree = self.physical_tree
        current_selection = self._physical_selected_key
        if current_selection is None:
            selected = tree.selection()
            current_selection = selected[0] if selected else None
        tree.delete(*tree.get_children())
        if snapshot is None:
            self._physical_selected_key = None
            self.physical_subtitle_var.set("Read from firmware and Windows. Values are never edited.")
            self.physical_source_var.set("No rows to show yet.")
            self.physical_footer_var.set(
                "Reading physical identifiers with read-only CIM queries..."
                if self._system_worker_running
                else "Physical identifiers have not been read yet."
            )
        else:
            for row in snapshot.rows:
                display = row.value if row.available else "Not available"
                tree.insert("", "end", iid=row.key, values=(row.label, display), tags=() if row.available else ("muted",))
            keys = [row.key for row in snapshot.rows]
            if current_selection not in keys:
                current_selection = keys[0] if keys else None
            if current_selection is not None:
                tree.selection_set(current_selection)
                tree.focus(current_selection)
            self._physical_selected_key = current_selection
            if snapshot.mock:
                self.physical_subtitle_var.set(
                    "Mock data for development and UI testing. Values are shown read-only and are never edited."
                )
            elif snapshot.health == "error":
                self.physical_subtitle_var.set(
                    "Physical identifiers could not be read. See the source note and Diagnostics for details."
                )
            else:
                self.physical_subtitle_var.set(
                    "Read from firmware and Windows. Values are shown read-only and are never edited."
                )
            health = {
                "ok": "all rows available",
                "partial": "some rows unavailable",
                "error": "inventory unavailable",
            }.get(snapshot.health, snapshot.health)
            parts = [f"Refreshed {_format_local(snapshot.collected_at)}", health]
            if snapshot.mock:
                parts.append("mock data")
            if snapshot.errors:
                parts.append(f"{len(snapshot.errors)} provider error(s)")
            if self._system_worker_running:
                parts.append("refreshing...")
            self.physical_footer_var.set(" | ".join(parts))
        self._update_physical_source()

        # ---- simulated side
        tree = self.sim_tree
        tree.delete(*tree.get_children())
        self._rendering = True
        try:
            if profile is None:
                self.sim_title_var.set("No profile selected")
                self.name_var.set("")
                self.tpm_var.set(False)
                self.tpm_detail_var.set(
                    "Generate a profile to configure its virtual TPM plan."
                    if active
                    else "Start the app session to generate a simulated profile."
                )
                self.lifetime_var.set("")
                self.empty_title_var.set("App session ended" if not active else "No simulated profile")
                self.empty_body_var.set(
                    "Temporary simulated profiles expired when the session ended. Start it from the sidebar to begin again."
                    if not active
                    else "Select Generate profile to create a temporary simulated profile for this app session."
                )
                self.empty_frame.place(relx=0.5, rely=0.5, anchor="center")
            else:
                self.empty_frame.place_forget()
                self.sim_title_var.set(profile.name)
                self.name_var.set(profile.name)
                self.tpm_var.set(profile.tpm.enabled)
                if profile.tpm.enabled:
                    self.tpm_detail_var.set(
                        "TPM 2.0 plan | Hyper-V backend | certificate key protector. Applied only by the exported VM script."
                    )
                else:
                    self.tpm_detail_var.set(
                        "Virtual TPM disabled for this profile. The exported VM script will not configure a vTPM."
                    )
                if profile.lifetime is Lifetime.TEMPORARY:
                    self.lifetime_var.set("Temporary profile | expires on restart or shutdown")
                elif service.current_dirty:
                    self.lifetime_var.set("Saved profile | unsaved changes")
                else:
                    self.lifetime_var.set("Saved profile | persists across restarts")
                for index, (label, value) in enumerate(simulated_values(profile)):
                    tree.insert("", "end", iid=f"sim_{index}", values=(label, value))
        finally:
            self._rendering = False

        # ---- controls
        has_profile = profile is not None
        self._enable_button(self.generate_btn, active, "primary")
        can_save = active and has_profile and (profile.lifetime is Lifetime.TEMPORARY or service.current_dirty)
        self._enable_button(self.save_btn, can_save, "secondary")
        self.save_btn.configure(text="Save changes" if (has_profile and profile.lifetime is Lifetime.SAVED and service.current_dirty) else "Save profile")
        self._enable_button(self.reset_btn, active and has_profile, "secondary")
        self._enable_button(self.export_btn, has_profile, "secondary")
        self.name_entry.configure(state=tk.NORMAL if (active and has_profile) else tk.DISABLED)
        self.tpm_check.configure(state=tk.NORMAL if (active and has_profile) else tk.DISABLED)

    def _update_physical_source(self) -> None:
        snapshot = self.service.inventory
        key = self._physical_selected_key
        if snapshot is None or key is None:
            if snapshot is not None:
                self.physical_source_var.set("Select a row to see its source.")
            return
        row = snapshot.by_key(key)
        if row is None:
            self.physical_source_var.set("Select a row to see its source.")
            return
        suffix = "" if row.available else " | value missing or placeholder"
        self.physical_source_var.set(f"Source: {row.source}{suffix}")

    def _on_physical_select(self, _event=None) -> None:
        if self._rendering:
            return
        selection = self.physical_tree.selection()
        if selection:
            self._physical_selected_key = selection[0]
            self._update_physical_source()

    def _render_saved(self) -> None:
        service = self.service
        tree = self.saved_tree
        tree.delete(*tree.get_children())
        profiles = list(service.saved_profiles)
        try:
            self._saved_backups = service.list_profile_backups()
        except SandboxError:
            self._saved_backups = []
        backup_count = len(self._saved_backups)
        backup_text = f" · {backup_count} backup{'s' if backup_count != 1 else ''}" if backup_count else ""
        self.saved_count_var.set(f"{len(profiles)} saved profile{'s' if len(profiles) != 1 else ''}{backup_text}")
        valid_ids = {p.profile_id for p in profiles}
        if self._saved_selected_id not in valid_ids:
            self._saved_selected_id = None
        for profile in profiles:
            tree.insert(
                "",
                "end",
                iid=profile.profile_id,
                values=(
                    profile.name,
                    _format_local(profile.updated_at),
                    "On" if profile.tpm.enabled else "Off",
                    profile.profile_id[:8].upper(),
                ),
            )
        if self._saved_selected_id is not None:
            tree.selection_set(self._saved_selected_id)
            tree.focus(self._saved_selected_id)
        selected = next((p for p in profiles if p.profile_id == self._saved_selected_id), None)
        self._render_saved_details(selected)
        self._render_saved_actions(selected)

    def _render_saved_details(self, profile) -> None:
        if profile is None:
            text = (
                "No saved profile selected.\n\n"
                "Generate a profile in the Workspace and select Save profile to keep a durable copy here.\n\n"
                "Saved profiles persist across app session restarts. Temporary simulated profiles expire."
            )
        else:
            lines = [
                profile.name,
                "",
                f"Profile ID : {profile.profile_id}",
                f"Created    : {_format_local(profile.created_at)}",
                f"Updated    : {_format_local(profile.updated_at)}",
                "Lifetime   : Saved (durable)",
                f"vTPM plan  : {'On' if profile.tpm.enabled else 'Off'} | Hyper-V Gen 2 | TPM {profile.tpm.version} | {profile.tpm.key_protector} key protector",
                "",
                "SIMULATED VALUES",
            ]
            width = max(len(label) for label, _ in simulated_values(profile))
            for label, value in simulated_values(profile):
                lines.append(f"{label.ljust(width)} : {value}")
            text = "\n".join(lines)
        self.saved_detail_text.configure(state=tk.NORMAL)
        self.saved_detail_text.delete("1.0", "end")
        self.saved_detail_text.insert("1.0", text)
        self.saved_detail_text.configure(state=tk.DISABLED)

    def _render_saved_actions(self, profile) -> None:
        has_selection = profile is not None
        self._enable_button(self.load_saved_btn, has_selection and self.service.environment_active, "primary")
        self._enable_button(self.export_saved_btn, has_selection, "secondary")
        self._enable_button(self.saved_restore_btn, bool(self._saved_backups), "secondary")
        self._enable_button(self.saved_backups_btn, True, "secondary")
        self._enable_button(self.delete_saved_btn, has_selection, "danger")

    def _on_saved_select(self, _event=None) -> None:
        if self._rendering:
            return
        selection = self.saved_tree.selection()
        self._saved_selected_id = selection[0] if selection else None
        profile = next((p for p in self.service.saved_profiles if p.profile_id == self._saved_selected_id), None)
        self._render_saved_details(profile)
        self._render_saved_actions(profile)

    def _on_saved_double_click(self, _event=None) -> None:
        if self._saved_selected_id and self.service.environment_active:
            self._on_load_saved()

    def _render_compatibility(self) -> None:
        checks: list[CheckResult] = self.service.compatibility_checks()
        counts = summarize_checks(checks)
        status, label = overall_status(checks)
        colors = {
            PASS: (T.GREEN_BG, T.GREEN),
            WARN: (T.AMBER_BG, T.AMBER),
            FAIL: (T.RED_BG, T.RED),
            INFO: (T.BLUE_BG, T.BLUE),
        }
        bg, fg = colors[status]
        self.compat_overall_var.set(label)
        self.compat_overall_label.configure(bg=bg, fg=fg)
        self.compat_counts_var.set(
            f"PASS {counts.get(PASS, 0)}   WARN {counts.get(WARN, 0)}   FAIL {counts.get(FAIL, 0)}   INFO {counts.get(INFO, 0)}"
        )
        self._render_tpm_callout()

        tree = self.compat_tree
        tree.delete(*tree.get_children())
        ids = [check.check_id for check in checks]
        if self._compat_selected_id not in ids:
            self._compat_selected_id = None
        for check in checks:
            tree.insert(
                "",
                "end",
                iid=check.check_id,
                values=(check.status, check.area, check.title, check.detail),
                tags=(check.status,),
            )
        if self._compat_selected_id is not None:
            tree.selection_set(self._compat_selected_id)
            tree.focus(self._compat_selected_id)
        self._update_compat_detail()
        running = self._system_worker_running
        self.compat_refresh_btn.configure(text="Checking..." if running else "Run checks")
        self._enable_button(self.compat_refresh_btn, not running, "secondary")
        self._enable_button(self.diag_refresh_btn, not running, "secondary")

    def _vtpm_not_ready_reason(self, host: HostCapabilities) -> str:
        return vtpm_readiness_reason(host)

    def _render_tpm_callout(self) -> None:
        profile = self.service.current_profile
        host = self.service.capabilities
        if profile is None:
            self.compat_tpm_badge_var.set("NO PROFILE")
            self.compat_tpm_badge.configure(bg=T.DISABLED_BG, fg=T.MUTED)
            self.compat_tpm_detail_var.set(
                "Generate or load a simulated profile to configure its virtual TPM plan. No host TPM setting is changed by this app."
            )
            return
        if not profile.tpm.enabled:
            self.compat_tpm_badge_var.set("vTPM OFF")
            self.compat_tpm_badge.configure(bg=T.DISABLED_BG, fg=T.MUTED)
            self.compat_tpm_detail_var.set(
                "Virtual TPM is disabled for this profile. The exported VM script will not configure a vTPM."
            )
            return
        if host is None:
            self.compat_tpm_badge_var.set("CHECKING")
            self.compat_tpm_badge.configure(bg=T.BLUE_BG, fg=T.BLUE)
            self.compat_tpm_detail_var.set("Host virtual TPM readiness is being checked with read-only queries.")
            return
        if host.vtpm_host_ready:
            self.compat_tpm_badge_var.set("HYPER-V READY")
            self.compat_tpm_badge.configure(bg=T.GREEN_BG, fg=T.GREEN)
            self.compat_tpm_detail_var.set(
                "Hyper-V Gen 2 | virtual TPM 2.0 | certificate key protector. Exported as provision-hyperv.ps1. "
                "The app itself never enables vTPM on this host."
            )
        else:
            self.compat_tpm_badge_var.set("HYPER-V NOT READY")
            self.compat_tpm_badge.configure(bg=T.AMBER_BG, fg=T.AMBER)
            self.compat_tpm_detail_var.set(self._vtpm_not_ready_reason(host))

    def _update_compat_detail(self) -> None:
        if self._compat_selected_id is None:
            self.compat_detail_var.set("Select a check to read its full detail.")
            return
        for check in self.service.compatibility_checks():
            if check.check_id == self._compat_selected_id:
                self.compat_detail_var.set(f"{check.status} | {check.area} | {check.title}: {check.detail}")
                return
        self.compat_detail_var.set("Select a check to read its full detail.")

    def _on_compat_select(self, _event=None) -> None:
        if self._rendering:
            return
        selection = self.compat_tree.selection()
        self._compat_selected_id = selection[0] if selection else None
        self._update_compat_detail()

    def _render_diagnostics(self) -> None:
        report = self.service.diagnostics_report()
        self.diag_report_text.configure(state=tk.NORMAL)
        self.diag_report_text.delete("1.0", "end")
        self.diag_report_text.insert("1.0", report)
        self.diag_report_text.configure(state=tk.DISABLED)
        self.diag_report_text.yview_moveto(0.0)
        log_lines = self.service.memory_log.lines()
        log_text = "\n".join(log_lines) if log_lines else "No activity has been logged yet."
        self.diag_log_text.configure(state=tk.NORMAL)
        self.diag_log_text.delete("1.0", "end")
        self.diag_log_text.insert("1.0", log_text)
        self.diag_log_text.configure(state=tk.DISABLED)
        self.diag_log_text.see("end")

    # ------------------------------------------------------------------ background checks
    def _system_refresh_async(self, notify: bool) -> None:
        if self._system_worker_running or self._closing:
            return
        self._system_worker_running = True
        self._pending_refresh_notify = notify
        self.refresh_all()

        def worker() -> None:
            try:
                self.service.refresh_inventory()
                self.service.refresh_capabilities()
            except Exception:
                self.logger.exception("Unexpected failure in background system checks.")
            try:
                self.after(0, self._system_refresh_done)
            except Exception:
                pass  # Window closed while the worker was running.

        threading.Thread(target=worker, daemon=True, name="hwis-system-refresh").start()

    def _system_refresh_done(self) -> None:
        self._system_worker_running = False
        if self._closing:
            return
        self.refresh_all()
        if getattr(self, "_pending_refresh_notify", False):
            self._toast("Compatibility checks updated.")

    def _on_run_checks(self) -> None:
        self._system_refresh_async(True)

    def _on_refresh_diagnostics(self) -> None:
        self._system_refresh_async(False)

    # ------------------------------------------------------------------ user actions
    def _run_action(self, action, success=None):
        try:
            result = action()
        except SandboxError as exc:
            self.logger.warning("Action failed: %s", exc)
            messagebox.showerror(APP_NAME, str(exc), parent=self)
            self.refresh_all()
            return None
        except Exception as exc:
            self.logger.exception("Unexpected error during a user action.")
            messagebox.showerror(
                APP_NAME,
                f"An unexpected error occurred.\n\n{exc}\n\nOpen Diagnostics for details.",
                parent=self,
            )
            self.refresh_all()
            return None
        if success is not None:
            self._toast(success(result) if callable(success) else str(success))
        self.refresh_all()
        return result

    def _toast(self, text: str, kind: str = "ok") -> None:
        self._toast_seq += 1
        sequence = self._toast_seq
        self.toast_var.set(text)
        self.toast_label.configure(fg=T.RED if kind == "error" else T.GREEN)
        self._footer_toast = (text, kind)
        self._update_footer()
        self.after(7000, lambda: self._clear_toast(sequence))

    def _clear_toast(self, sequence: int) -> None:
        if self._closing:
            return
        if sequence == self._toast_seq:
            self.toast_var.set("")
            self._footer_toast = None
            self._update_footer()

    def _confirm_discard_current(self, title: str, action_text: str) -> bool:
        service = self.service
        current = service.current_profile
        lines: list[str] = []
        if current is not None and current.lifetime is Lifetime.TEMPORARY:
            lines.append("The current temporary profile will be discarded.")
        if service.has_unsaved_changes and current is not None:
            lines.append(f"Unsaved changes to saved profile '{current.name}' will be lost.")
        if not lines:
            return True
        lines.append("Saved profiles in the library are not changed.")
        return messagebox.askyesno(title, action_text + "\n\n" + "\n".join(lines), parent=self, icon="warning")

    def _confirm_env_change(self, title: str, action_text: str) -> bool:
        service = self.service
        lines: list[str] = []
        if service.temporary_count:
            lines.append(
                "The current temporary profile will expire."
                if service.temporary_count == 1
                else f"All {service.temporary_count} temporary profiles will expire."
            )
        if service.has_unsaved_changes and service.current_profile is not None:
            lines.append(f"Unsaved changes to saved profile '{service.current_profile.name}' will be lost.")
        if not lines:
            return True
        lines.append("Saved profiles stay in the library.")
        return messagebox.askyesno(title, action_text + "\n\n" + "\n".join(lines), parent=self, icon="warning")

    def _on_generate(self) -> None:
        if not self.service.environment_active:
            return
        if self.service.has_unsaved_changes and not self._confirm_discard_current(
            "Discard unsaved changes?",
            "Generating a new temporary profile replaces the current workspace profile.",
        ):
            return
        self._run_action(
            self.service.generate_profile,
            lambda profile: f"Generated temporary profile '{profile.name}'. It expires on restart or shutdown.",
        )

    def _on_save(self) -> None:
        if not self.service.environment_active:
            return
        if not self._commit_name():
            return
        was_temporary = self.service.current_profile is not None and self.service.current_profile.lifetime is Lifetime.TEMPORARY
        if was_temporary:
            # Saving a temporary profile turns it into a persistent profile.
            # This path must also pass the persistent profile risk warning.
            self._show_persistent_warning(self._save_current_after_consent)
            return
        self._save_current_after_consent()

    def _save_current_after_consent(self) -> None:
        was_temporary = self.service.current_profile is not None and self.service.current_profile.lifetime is Lifetime.TEMPORARY
        saved = self._run_action(
            self.service.save_current,
            lambda profile: f"Saved '{profile.name}' to the profile library."
            if was_temporary
            else f"Saved changes to '{profile.name}'. The previous version is in profile backups.",
        )
        if saved is not None:
            self._saved_selected_id = saved.profile_id
            self._render_saved()

    def _on_reset(self) -> None:
        service = self.service
        current = service.current_profile
        if not service.environment_active or current is None:
            return
        if current.lifetime is Lifetime.TEMPORARY:
            message = (
                f"Discard temporary profile '{current.name}'?\n\n"
                "It will be removed from the app session now. This cannot be undone."
            )
        elif service.current_dirty:
            message = (
                f"Reset the workspace and discard unsaved changes to '{current.name}'?\n\n"
                "The last saved copy stays in the profile library."
            )
        else:
            message = (
                f"Remove '{current.name}' from the workspace?\n\n"
                "The saved copy stays in the profile library."
            )
        if not messagebox.askyesno("Reset workspace?", message, parent=self, icon="question"):
            return
        self._run_action(
            self.service.reset_current,
            lambda outcome: {
                "temporary_removed": "Workspace reset. Temporary profile discarded.",
                "saved_cleared": "Workspace reset. Saved profile remains in the library.",
                "empty": "Workspace is already empty.",
            }.get(outcome, "Workspace reset."),
        )

    def _on_tpm_toggle(self) -> None:
        if self._rendering:
            return
        service = self.service
        if not service.environment_active or service.current_profile is None:
            self.refresh_all()
            return
        desired = bool(self.tpm_var.get())
        self._run_action(
            lambda: service.set_tpm_enabled(desired),
            lambda profile: f"Virtual TPM plan {'enabled' if profile.tpm.enabled else 'disabled'} for '{profile.name}'.",
        )

    def _on_name_commit(self, _event=None) -> None:
        self._commit_name()

    def _on_name_return(self, _event=None) -> None:
        self._commit_name()
        self.sim_tree.focus_set()

    def _commit_name(self) -> bool:
        service = self.service
        if self._rendering or not service.environment_active or service.current_profile is None:
            return True
        raw = self.name_var.get()
        current = service.current_profile
        if clean_name(raw) == current.name and not any(ch in raw for ch in "\r\n\t"):
            return True
        try:
            service.rename_current(raw)
        except SandboxError as exc:
            self.logger.warning("Profile rename failed: %s", exc)
            messagebox.showerror(APP_NAME, str(exc), parent=self)
            self.refresh_all()
            return False
        self.refresh_all()
        return True

    def _choose_export_folder(self) -> str | None:
        return filedialog.askdirectory(
            parent=self,
            title="Choose a folder for the VM bundle",
            mustexist=False,
        )

    def _export(self, profile_id: str | None) -> None:
        folder = self._choose_export_folder()
        if not folder:
            return
        paths = self._run_action(
            lambda: self.service.export_bundle(folder, profile_id=profile_id),
            lambda written: f"Exported {len(written)} bundle files to '{Path(folder).name or folder}'.",
        )
        return paths

    def _on_export_current(self) -> None:
        if self.service.current_profile is None:
            return
        self._export(None)

    def _on_export_saved(self) -> None:
        if self._saved_selected_id:
            self._export(self._saved_selected_id)

    def _on_load_saved(self) -> None:
        if not self._saved_selected_id or not self.service.environment_active:
            return
        if not self._confirm_discard_current(
            "Discard current workspace profile?",
            "Loading a saved profile replaces the current workspace profile.",
        ):
            return
        # Loading a saved profile activates a persistent profile, so it needs
        # the same informed acknowledgement as the game-first flow.
        self._show_persistent_warning(self._load_saved_after_consent)

    def _load_saved_after_consent(self) -> None:
        if not self._saved_selected_id or not self.service.environment_active:
            return
        profile = self._run_action(
            lambda: self.service.load_saved(self._saved_selected_id),
            None,
        )
        if profile is not None:
            self._show_page("workspace")
            self._toast(f"Loaded '{profile.name}' into the workspace.")

    def _on_delete_saved(self) -> None:
        profile = next((p for p in self.service.saved_profiles if p.profile_id == self._saved_selected_id), None)
        if profile is None:
            return
        warning = (
            f"Delete saved profile '{profile.name}'?\n\n"
            "A backup is saved automatically before deletion. Use Restore last backup to undo."
        )
        if self.service.current_profile is not None and self.service.current_profile.profile_id == profile.profile_id:
            warning += "\n\nThis profile is open in the workspace and will be removed from it."
        if not messagebox.askyesno("Delete saved profile?", warning, parent=self, icon="warning"):
            return
        deleted = self._run_action(lambda: self.service.delete_saved(profile.profile_id))
        if deleted:
            self._saved_selected_id = None
            self.refresh_all()
            self._toast(f"Deleted saved profile '{profile.name}'. A backup is kept.")

    def _on_restore_saved_backup(self) -> None:
        if not self._saved_backups:
            self.refresh_all()
            return
        latest = self._saved_backups[0]
        current = self.service.current_profile
        if (
            self.service.has_unsaved_changes
            and current is not None
            and current.profile_id == latest.profile_id
        ):
            if not messagebox.askyesno(
                "Restore saved-profile backup?",
                f"Restore '{latest.profile_name}' from its latest backup?\n\n"
                "The profile is open with unsaved edits. Restoring replaces those edits in the workspace.",
                parent=self,
                icon="warning",
            ):
                return

        def restore():
            profile = self.service.restore_profile_backup()
            self._saved_selected_id = profile.profile_id
            return profile

        def restore_with_consent():
            restored = self._run_action(
                restore,
                lambda profile: f"Restored saved profile '{profile.name}' from backup.",
            )
            if restored is None:
                self.refresh_all()

        self._show_persistent_warning(restore_with_consent)

    # ------------------------------------------------------------------ backup manager
    def _open_backup_manager(self) -> None:
        window = self._backup_window
        if window is not None:
            try:
                if window.winfo_exists():
                    window.deiconify()
                    window.lift()
                    window.focus_set()
                    self._render_backup_manager()
                    return
            except tk.TclError:
                pass
        window = tk.Toplevel(self)
        window.title(f"{APP_NAME} - Saved-profile backups")
        window.configure(bg=T.BG)
        window.geometry(f"{S(900)}x{S(660)}")
        window.minsize(S(760), S(590))
        window.transient(self)
        window.protocol("WM_DELETE_WINDOW", self._close_backup_manager)
        self._backup_window = window

        header = tk.Frame(window, bg=T.BG)
        header.pack(fill="x", padx=S(20), pady=(S(18), S(10)))
        tk.Label(
            header,
            text="Saved-profile backups",
            font=font(15, "bold"),
            bg=T.BG,
            fg=T.TEXT,
            anchor="w",
        ).pack(anchor="w")
        tk.Label(
            header,
            text="Restore, delete or verify individual backups, and set automatic retention limits. "
            "The newest backup is always kept.",
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(820),
        ).pack(anchor="w", pady=(S(3), 0))

        table = tk.Frame(window, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        table.pack(fill="both", expand=True, padx=S(20))
        frame, tree = self._tree(
            table,
            [
                ("profile", "Profile", 190, True),
                ("created", "Created", 150, False),
                ("reason", "Reason", 84, False),
                ("size", "Size", 78, False),
                ("integrity", "Integrity", 84, False),
            ],
            height=7,
        )
        frame.pack(fill="both", expand=True, padx=S(8), pady=S(8))
        tree.bind("<<TreeviewSelect>>", self._on_bm_select)
        self._bm_tree = tree

        actions = tk.Frame(window, bg=T.BG)
        actions.pack(fill="x", padx=S(20), pady=(S(10), S(6)))
        self._bm_restore_btn = self._button(actions, "Restore selected", self._on_bm_restore, "primary")
        self._bm_restore_btn.pack(side="left", padx=(0, S(8)))
        self._bm_delete_btn = self._button(actions, "Delete selected", self._on_bm_delete, "danger")
        self._bm_delete_btn.pack(side="left", padx=(0, S(8)))
        self._bm_verify_btn = self._button(actions, "Verify all", self._on_bm_verify, "secondary")
        self._bm_verify_btn.pack(side="left", padx=(0, S(8)))
        self._bm_close_btn = self._button(actions, "Close", self._close_backup_manager, "secondary")
        self._bm_close_btn.pack(side="right")

        policy_card = tk.Frame(window, bg=T.SUBTLE_BG, highlightthickness=1, highlightbackground=T.BORDER)
        policy_card.pack(fill="x", padx=S(20), pady=(S(4), S(8)))
        policy_inner = tk.Frame(policy_card, bg=T.SUBTLE_BG)
        policy_inner.pack(fill="x", padx=S(14), pady=S(11))
        tk.Label(
            policy_inner,
            text="RETENTION LIMITS  (0 = no limit)",
            font=font(8, "bold"),
            bg=T.SUBTLE_BG,
            fg=T.TEAL,
            anchor="w",
        ).pack(fill="x", pady=(0, S(6)))
        fields = tk.Frame(policy_inner, bg=T.SUBTLE_BG)
        fields.pack(fill="x")
        self._bm_policy_vars = {}
        for key, label, width in (
            ("age", "Max age (days)", 8),
            ("count", "Max count", 8),
            ("mb", "Max total (MB)", 9),
        ):
            cell = tk.Frame(fields, bg=T.SUBTLE_BG)
            cell.pack(side="left", padx=(0, S(16)))
            tk.Label(cell, text=label, font=font(8), bg=T.SUBTLE_BG, fg=T.MUTED, anchor="w").pack(anchor="w")
            var = tk.StringVar(value="")
            entry = tk.Entry(
                cell,
                textvariable=var,
                width=width,
                font=font(10),
                relief="flat",
                bg=T.CARD,
                fg=T.TEXT,
                highlightthickness=1,
                highlightbackground=T.BORDER,
                highlightcolor=T.AMBER_BRIGHT,
                insertbackground=T.TEXT,
            )
            entry.pack(anchor="w", pady=(S(3), 0), ipady=S(4))
            self._bm_policy_vars[key] = var
        encrypt_row = tk.Frame(policy_inner, bg=T.SUBTLE_BG)
        encrypt_row.pack(fill="x", pady=(S(8), 0))
        self._bm_encrypt_check = tk.Checkbutton(
            encrypt_row,
            text="Encrypt new backups with Windows DPAPI (same Windows user and computer only)",
            variable=self._bm_encrypt_var,
            font=font(9),
            bg=T.SUBTLE_BG,
            fg=T.TEXT,
            activebackground=T.SUBTLE_BG,
            activeforeground=T.TEXT,
            selectcolor=T.CARD,
            anchor="w",
            justify="left",
            bd=0,
            highlightthickness=0,
            padx=0,
            cursor="hand2",
        )
        self._bm_encrypt_check.pack(anchor="w")
        if not encryption_available():
            self._bm_encrypt_check.configure(state=tk.DISABLED)
            tk.Label(
                encrypt_row,
                text="Backup encryption is not available on this system (needs Windows DPAPI).",
                font=font(8),
                bg=T.SUBTLE_BG,
                fg=T.MUTED,
                anchor="w",
            ).pack(anchor="w", pady=(S(2), 0))
        policy_buttons = tk.Frame(policy_inner, bg=T.SUBTLE_BG)
        policy_buttons.pack(fill="x", pady=(S(9), 0))
        self._bm_save_policy_btn = self._button(policy_buttons, "Save limits", self._on_bm_save_policy, "secondary")
        self._bm_save_policy_btn.pack(side="left", padx=(0, S(8)))
        self._bm_prune_btn = self._button(policy_buttons, "Remove expired now", self._on_bm_prune, "secondary")
        self._bm_prune_btn.pack(side="left")

        self._bm_status_var = tk.StringVar(value="")
        tk.Label(
            window,
            textvariable=self._bm_status_var,
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(840),
        ).pack(fill="x", padx=S(20), pady=(0, S(14)))
        self._load_bm_policy_vars()
        self._render_backup_manager()

    def _load_bm_policy_vars(self) -> None:
        policy = self.service.backup_policy
        if "age" not in self._bm_policy_vars:
            return
        self._bm_policy_vars["age"].set(f"{policy.max_age_days:g}")
        self._bm_policy_vars["count"].set(str(policy.max_backups))
        self._bm_policy_vars["mb"].set(f"{policy.max_total_mb:g}")
        self._bm_encrypt_var.set(bool(self.service.backup_encryption_enabled))

    def _close_backup_manager(self) -> None:
        window = self._backup_window
        self._backup_window = None
        self._bm_tree = None
        if window is not None:
            try:
                window.destroy()
            except tk.TclError:
                pass

    def _render_backup_manager(self) -> None:
        window = self._backup_window
        tree = self._bm_tree
        if window is None or tree is None:
            return
        try:
            if not window.winfo_exists() or not tree.winfo_exists():
                return
        except tk.TclError:
            return
        try:
            backups = self.service.list_profile_backups()
        except SandboxError as exc:
            self._bm_status_var.set(f"Could not read backups: {exc}")
            return
        selected = tree.selection()
        selected_id = selected[0] if selected else None
        tree.delete(*tree.get_children())
        ids: list[str] = []
        for record in backups:
            ids.append(record.backup_id)
            tree.insert(
                "",
                "end",
                iid=record.backup_id,
                values=(
                    record.profile_name,
                    _format_local(record.created_at),
                    record.reason.capitalize(),
                    format_bytes(record.size_bytes),
                    "Verified" if record.verified else "Legacy",
                ),
            )
        if selected_id in ids:
            tree.selection_set(selected_id)
            tree.focus(selected_id)
        policy = self.service.backup_policy
        total_bytes = sum(record.size_bytes for record in backups)
        self._bm_status_var.set(
            f"{len(backups)} backup(s), {format_bytes(total_bytes)}. "
            f"Limits: age {policy.max_age_days:g} day(s), count {policy.max_backups}, "
            f"total {policy.max_total_mb:g} MB."
        )
        self._on_bm_select()

    def _on_bm_select(self, _event=None) -> None:
        tree = self._bm_tree
        if tree is None:
            return
        try:
            if not tree.winfo_exists():
                return
            has_selection = bool(tree.selection())
        except tk.TclError:
            return
        self._enable_button(self._bm_restore_btn, has_selection, "primary")
        self._enable_button(self._bm_delete_btn, has_selection, "danger")

    def _bm_selected_id(self) -> str | None:
        tree = self._bm_tree
        if tree is None:
            return None
        try:
            selection = tree.selection()
        except tk.TclError:
            return None
        return selection[0] if selection else None

    def _on_bm_restore(self) -> None:
        backup_id = self._bm_selected_id()
        if backup_id is None:
            return
        record = next((item for item in self.service.list_profile_backups() if item.backup_id == backup_id), None)
        if record is None:
            self._render_backup_manager()
            return
        current = self.service.current_profile
        message = (
            f"Restore backup of '{record.profile_name}' from {_format_local(record.created_at)}?\n\n"
            "If this profile exists now, its current version is backed up first."
        )
        if (
            self.service.has_unsaved_changes
            and current is not None
            and current.profile_id == record.profile_id
        ):
            message += "\n\nThe profile is open with unsaved edits. Restoring replaces those edits in the workspace."
        if not messagebox.askyesno("Restore selected backup?", message, parent=self._backup_window, icon="question"):
            return

        def restore():
            profile = self.service.restore_profile_backup(backup_id)
            self._saved_selected_id = profile.profile_id
            return profile

        def restore_with_consent():
            restored = self._run_action(
                restore,
                lambda profile: f"Restored saved profile '{profile.name}' from backup.",
            )
            if restored is not None:
                self._render_backup_manager()
            else:
                self.refresh_all()
                self._render_backup_manager()

        self._show_persistent_warning(restore_with_consent)

    def _on_bm_delete(self) -> None:
        backup_id = self._bm_selected_id()
        if backup_id is None:
            return
        record = next((item for item in self.service.list_profile_backups() if item.backup_id == backup_id), None)
        if record is None:
            self._render_backup_manager()
            return
        if not messagebox.askyesno(
            "Delete selected backup?",
            f"Delete the backup of '{record.profile_name}' from {_format_local(record.created_at)} permanently?\n\n"
            "This cannot be undone.",
            parent=self._backup_window,
            icon="warning",
        ):
            return

        def remove():
            if not self.service.delete_profile_backup(backup_id):
                raise SandboxError("The selected backup was not found.")
            return True

        removed = self._run_action(remove, "Deleted selected backup.")
        self._render_backup_manager()
        if removed is None:
            self.refresh_all()

    def _on_bm_verify(self) -> None:
        try:
            report = self.service.verify_profile_backups()
        except SandboxError as exc:
            self._bm_status_var.set(f"Integrity check failed: {exc}")
            return
        text = (
            f"Integrity check: {report.verified} verified, {report.legacy} legacy, "
            f"{report.failed} failed ({format_bytes(report.total_bytes)})."
        )
        if report.issues:
            text += f" First problem: {report.issues[0]}"
        self._bm_status_var.set(text)
        self._toast(
            f"Backup integrity: {report.verified} verified, {report.failed} failed.",
            kind="error" if report.failed else "ok",
        )

    def _on_bm_save_policy(self) -> None:
        try:
            age = float(self._bm_policy_vars["age"].get().strip().replace(",", "."))
            count_text = self._bm_policy_vars["count"].get().strip()
            count = int(count_text)
            if str(count) != count_text.lstrip("+"):
                raise ValueError("count")
            mb = float(self._bm_policy_vars["mb"].get().strip().replace(",", "."))
        except (KeyError, TypeError, ValueError):
            messagebox.showerror(
                APP_NAME,
                "Enter numbers for the backup limits. Use 0 for no limit, and a whole number for count.",
                parent=self._backup_window,
            )
            return
        desired_encryption = bool(self._bm_encrypt_var.get())
        if desired_encryption and not encryption_available():
            messagebox.showerror(
                APP_NAME,
                "Backup encryption needs Windows DPAPI and is not available on this system. "
                "Turn encryption off, then save again.",
                parent=self._backup_window,
            )
            return
        try:
            removed = self.service.update_backup_policy(
                max_age_days=age, max_backups=count, max_total_mb=mb
            )
            self.service.update_backup_encryption(desired_encryption)
        except SandboxError as exc:
            messagebox.showerror(
                APP_NAME, f"Backup settings were not saved.\n\n{exc}", parent=self._backup_window
            )
            return
        self._load_bm_policy_vars()
        self.refresh_all()
        self._render_backup_manager()
        encryption_text = "on" if desired_encryption else "off"
        self._bm_status_var.set(
            f"Backup limits saved. Removed {removed} expired backup(s). New backups encryption: {encryption_text}."
        )
        self._toast(
            f"Backup limits saved. Removed {removed} expired backup(s). New backups encryption: {encryption_text}."
        )

    def _on_bm_prune(self) -> None:
        try:
            removed = self.service.prune_profile_backups()
        except SandboxError as exc:
            messagebox.showerror(APP_NAME, str(exc), parent=self._backup_window)
            return
        self.refresh_all()
        self._render_backup_manager()
        self._bm_status_var.set(f"Removed {removed} expired backup(s).")
        self._toast(f"Removed {removed} expired backup(s).")

    def _on_start_env(self) -> None:
        self._run_action(
            self.service.start_environment,
            lambda result: "App session started (simulation only, session "
            + shorten_session_id(result.session.session_id)
            + ").",
        )

    def _on_restart_env(self) -> None:
        if not self._confirm_env_change(
            "Restart app session?",
            "Restarting starts a fresh app session and discards temporary simulated profiles.",
        ):
            return
        result = self._run_action(self.service.restart_environment)
        if result is not None:
            self._physical_selected_key = None
            self._saved_selected_id = self._saved_selected_id if any(
                p.profile_id == self._saved_selected_id for p in self.service.saved_profiles
            ) else None
            self.refresh_all()
            expired = result.discarded
            self._toast(
                f"App session restarted. {expired} temporary simulated profile{'s' if expired != 1 else ''} discarded."
                if expired
                else "App session restarted with a fresh session."
            )

    def _on_shutdown_env(self) -> None:
        if not self._confirm_env_change(
            "End app session?",
            "Ending the app session discards temporary simulated profiles and closes the profile workspace.",
        ):
            return
        discarded = self._run_action(self.service.shutdown_environment)
        if discarded is not None:
            self.refresh_all()
            self._toast(
                f"App session ended. {discarded} temporary simulated profile{'s' if discarded != 1 else ''} discarded."
                if discarded
                else "App session ended. Saved profiles are unchanged."
            )

    def _on_save_report(self) -> None:
        path = filedialog.asksaveasfilename(
            parent=self,
            title="Save diagnostic report",
            defaultextension=".txt",
            initialfile="hwis-diagnostics.txt",
            filetypes=[("Text files", "*.txt"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            target = self.service.save_diagnostics_report(path)
        except SandboxError as exc:
            self.logger.warning("Saving the diagnostic report failed: %s", exc)
            messagebox.showerror(APP_NAME, str(exc), parent=self)
            return
        self.refresh_all()
        messagebox.showinfo(APP_NAME, f"Diagnostic report saved to:\n{target}", parent=self)

    # ------------------------------------------------------------------ errors and close
    def _handle_callback_exception(self, exc_type, exc_value, exc_tb) -> None:
        self.service.logger.error("Unhandled UI error: %s", exc_value, exc_info=(exc_type, exc_value, exc_tb))
        try:
            messagebox.showerror(
                APP_NAME,
                f"An unexpected error occurred.\n\n{exc_value}\n\nOpen Diagnostics for details.",
                parent=self,
            )
        except Exception:
            pass

    def _on_close(self) -> None:
        service = self.service
        try:
            if (self._cleaner_busy or getattr(self, "_flow_busy", False)) and not messagebox.askyesno(
                "Close while an operation is working?",
                "An operation is still running.\n\nIf cleanup is interrupted, the next launch restores files from the backup automatically.",
                parent=self,
                icon="warning",
            ):
                return
            if service.environment_active and (service.temporary_count or service.has_unsaved_changes):
                lines = ["Closing the app ends the app session and discards temporary simulated profiles."]
                if service.temporary_count:
                    lines.append("Temporary profiles will expire.")
                if service.has_unsaved_changes and service.current_profile is not None:
                    lines.append(f"Unsaved changes to saved profile '{service.current_profile.name}' will be lost.")
                lines.append("Saved profiles stay in the library.")
                if not messagebox.askyesno(
                    "Close Hardware Identity Sandbox?",
                    "\n".join(lines),
                    parent=self,
                    icon="warning",
                ):
                    return
        except tk.TclError:
            pass
        self._closing = True
        try:
            self._cleaner_progress_stop()
        except Exception:
            pass
        try:
            service.close()
        except Exception:
            self.logger.exception("Error while closing the service.")
        try:
            self.destroy()
        except tk.TclError:
            pass


def run_gui(data_dir: Path | str, *, mock_inventory: bool = False, mock_cleaner: bool = False) -> int:
    """Create the service and run the Tk main loop. Returns a process exit code."""
    enable_dpi_awareness()
    service: SandboxService | None = None
    cleaner = None
    try:
        service = SandboxService(
            data_dir,
            inventory_provider=MockInventoryProvider() if mock_inventory else None,
            capability_provider=MockCapabilityProvider() if mock_inventory else None,
        )
        service.start()
        if mock_cleaner:
            from ..cleaner import create_mock_cleaner

            cleaner = create_mock_cleaner(service.data_dir, sandbox_service=service, logger=service.logger)
    except Exception as exc:
        try:
            messagebox.showerror(APP_NAME, f"The application could not start.\n\n{exc}")
        except Exception:
            pass
        if service is not None:
            service.close()
        return 2

    try:
        app = SandboxApp(service, mock_mode=mock_inventory, cleaner=cleaner)
    except Exception as exc:
        service.logger.exception("Could not create the main window.")
        try:
            messagebox.showerror(APP_NAME, f"The main window could not be created.\n\n{exc}")
        except Exception:
            pass
        service.close()
        return 2

    try:
        app.mainloop()
    finally:
        service.close()
    return 0
