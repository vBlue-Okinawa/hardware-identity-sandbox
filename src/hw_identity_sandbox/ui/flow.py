"""Game-first interface for Hardware Identity Sandbox.

Flow: game selection -> game functions -> identity profile choice -> progress
-> result. Profiles and backups live in compact management pages with a
minimal sidebar. Cleaner and Identity Sandbox stay independent.

All progress, stages, profiles, backups and results come from real backend
state. Identity profiles are simulation-only app data: no VM or OS isolation
exists, and no physical hardware or Windows identity is changed.
"""

from __future__ import annotations

import queue
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from ..cleaner import (
    GROUP_LABELS,
    GROUP_ROBRUN,
    GROUP_RUST,
    CleanerCancelled,
    format_bytes,
)
from ..models import Lifetime, parse_utc
from . import theme as T
from .icons import draw_icon, icon_widget
from .widgets import RoundedCard

GAMES = (
    {
        "id": "robrun",
        "group": GROUP_ROBRUN,
        "name": "ROB RUN",
        "title": "ROB RUN",
        "subtitle": "ROB RUN",
        "categories": "ROB RUN player logs in LocalLow\\Kefir\\ROB RUN, Robrun cache files, temp files and crash dumps.",
    },
    {
        "id": "rust",
        "group": GROUP_RUST,
        "name": "Rust",
        "title": "RUST",
        "subtitle": "Rust",
        "categories": "Rust logs (output_log*.txt), downloaded temp media, Rust temp/cache files and Rust crash dumps.",
    },
)

_GAMES_BY_ID = {game["id"]: game for game in GAMES}
_GROUP_NAMES = {GROUP_ROBRUN: "ROB RUN", GROUP_RUST: "Rust", "sandbox": "Sandbox"}
_GROUP_GAME_IDS = {GROUP_ROBRUN: "robrun", GROUP_RUST: "rust"}
_ART_SCALES = ((1.0, "1x"), (1.25, "1.25x"), (1.5, "1.5x"), (1.75, "1.75x"), (2.0, "2x"))
_ART_KINDS = ("card", "banner", "logo")

_ACK_TEXT = "I understand the risks and limitations associated with persistent identity profiles."

_WARNING_INTRO = (
    "You are about to create a persistent identity profile. This saves a simulated identity record "
    "in this app's library that remains across supported restarts until you restore, reset or remove it. "
    "It is app data only: no virtual machine starts and physical hardware is not changed."
)

_RISKS = (
    (
        "layers",
        "Compatibility",
        "Simulated values are app data only. No VM or OS isolation exists, so compatibility with games or other software is not provided or tested.",
    ),
    (
        "shield_check",
        "Licensing",
        "Nothing is written to Windows or firmware, so activation is unaffected. A separately exported VM may be treated as a new device and need re-activation.",
    ),
    (
        "fingerprint",
        "Authentication",
        "Games, anti-cheat and sign-in services do not see these values. A separate VM may be challenged as an unfamiliar device.",
    ),
    (
        "gear",
        "System and environment",
        "A separate VM needs Hyper-V, a vTPM, extra disk space, memory and administrator rights. Windows Home cannot run it. This app does not require a restart.",
    ),
    (
        "database",
        "Data loss",
        "Profiles can be removed or replaced by a restore. App backups cover simulated profiles and Cleaner files only; they do not protect a guest OS, game installs or game saves.",
    ),
    (
        "restore",
        "Backup and restoration",
        "Backups stay local and can expire under retention limits. Restoring can replace current profile data. Hyper-V export is export-only and unverified.",
    ),
    (
        "warning",
        "Third-party terms",
        "Using modified or virtualised environments may conflict with third-party terms of service. You are responsible for how you use exported data.",
    ),
)

_CLEANER_STAGES = (
    "Scanning approved locations",
    "Checking free space for backup",
    "Backing up and removing files",
)

_TEMP_STAGES = (
    "Generating simulated identifiers",
    "Preparing temporary profile result",
)

_PERSISTENT_STAGES = (
    "Generating simulated identifiers",
    "Saving profile to library",
)


def _local_time(iso_timestamp: str) -> str:
    try:
        return parse_utc(iso_timestamp).astimezone().strftime("%d %b %Y, %H:%M")
    except (TypeError, ValueError):
        return iso_timestamp or "unknown"


def _identifier_count(profile) -> int:
    """Count the simulated identifiers stored in a profile."""
    return 4 + len(profile.storage_serials) + len(profile.mac_addresses)


class FlowMixin:
    """Game-first and management pages added to SandboxApp."""

    # ------------------------------------------------------------------ setup
    def _init_flow_state(self) -> None:
        self._selected_game: str | None = None
        self._game_status: dict[str, dict] | None = None
        self._game_status_thread: threading.Thread | None = None
        self._game_status_result: dict[str, dict] | None = None
        self._art_cache: dict[tuple[str, str, str], tk.PhotoImage] = {}
        self._flow_busy = False
        self._flow_queue: queue.Queue | None = None
        self._flow_cancel_event: threading.Event | None = None
        self._flow_done_callback = None
        self._flow_cancellable = False
        self._flow_result: dict | None = None
        self._persistent_warning_window: tk.Toplevel | None = None
        self._persistent_ack_var = tk.BooleanVar(value=False)
        self._persistent_continue_btn: tk.Button | None = None
        self._persistent_cancel_btn: tk.Button | None = None
        self._persistent_on_continue = None
        self._flow_progress_title_var = tk.StringVar(value="Working")
        self._flow_progress_header_var = tk.StringVar(value="")
        self._flow_progress_stage_var = tk.StringVar(value="Starting...")
        self._flow_progress_detail_var = tk.StringVar(value="")
        self._flow_progress_warning_var = tk.StringVar(value="")
        self._flow_percent_var = tk.StringVar(value="")
        self._flow_stage_history: list[str] = []
        self._flow_progress_warnings: list[str] = []
        self._flow_stage_plan: list[str] = []
        self._flow_stage_index = 0
        self._flow_stage_failed = False
        self._flow_ring_angle = 0.0
        self._flow_ring_determinate: float | None = None
        self._flow_anim_id: str | None = None
        self._profiles_body: tk.Frame | None = None
        self._profiles_status_var = tk.StringVar(value="")
        self._backups_body: tk.Frame | None = None
        self._backups_status_var = tk.StringVar(value="")
        self._backups_status_label: tk.Label | None = None
        self._backup_rows: list[dict] = []
        self._profile_rows: list[dict] = []
        self.game_cards: dict[str, dict] = {}
        self._flow_cleaner_card_btn = None
        self._flow_identity_card_btn = None
        self._identity_temp_btn = None
        self._identity_persistent_btn = None
        self._flow_progress_bar = None
        self._flow_cancel_btn = None
        self._result_return_btn = None

    @staticmethod
    def _art_scale_tag(scale: float) -> str:
        """Choose the nearest bundled artwork variant (ties prefer sharper)."""
        return min(_ART_SCALES, key=lambda item: (abs(item[0] - scale), -item[0]))[1]

    def _art_image(self, game_id: str, kind: str = "card", *, scale: float | None = None) -> tk.PhotoImage | None:
        """Load a bundled local artwork variant sized for the current DPI scale."""
        if kind not in _ART_KINDS or game_id not in _GAMES_BY_ID:
            return None
        tag = self._art_scale_tag(self._scale if scale is None else scale)
        key = (game_id, kind, tag)
        cached = self._art_cache.get(key)
        if cached is not None:
            return cached
        base = Path(getattr(sys, "_MEIPASS", "")) / "hw_identity_sandbox" / "ui" / "assets"
        local = Path(__file__).resolve().parent / "assets"
        names = (f"{kind}@{tag}.png", f"{kind}@1x.png") if tag != "1x" else (f"{kind}@1x.png",)
        for root in (base, local):
            for name in names:
                path = root / game_id / name
                if path.is_file():
                    try:
                        image = tk.PhotoImage(file=str(path))
                    except tk.TclError:
                        return None
                    self._art_cache[key] = image
                    return image
        return None

    def _logo_widget(self, parent: tk.Misc, game_id: str, bg: str) -> tk.Frame:
        """Return the game's compact wordmark in a fixed-size slot."""
        from .app import S

        holder = tk.Frame(parent, bg=bg, width=S(92), height=S(22), bd=0, highlightthickness=0)
        holder.pack_propagate(False)
        logo = self._art_image(game_id, "logo")
        if logo is not None:
            label = tk.Label(holder, image=logo, bg=bg, bd=0, highlightthickness=0)
            label.image = logo  # type: ignore[attr-defined]
            label.pack(side="left", expand=True)
        else:
            name = _GAMES_BY_ID.get(game_id, {}).get("name", game_id.upper())
            self._lbl(holder, name, 9, "bold", fg=T.PURPLE_SOFT, bg=bg, anchor="w").pack(side="left", expand=True)
        return holder

    @staticmethod
    def _pointer_inside(widget: tk.Misc) -> bool:
        try:
            x, y = widget.winfo_pointerxy()
            return (
                widget.winfo_rootx() <= x < widget.winfo_rootx() + widget.winfo_width()
                and widget.winfo_rooty() <= y < widget.winfo_rooty() + widget.winfo_height()
            )
        except tk.TclError:
            return False

    def _bind_hover_region(self, root: tk.Misc, widgets, on_enter, on_leave, *, delay: int = 12) -> None:
        """Stable hover for cards built from several child widgets.

        Moving between children must not reset the border. A short pointer
        containment check decides whether the pointer really left the card.
        """
        state = {"inside": False}

        def enter(_event=None):
            if not state["inside"]:
                state["inside"] = True
                on_enter()

        def check():
            try:
                if not root.winfo_exists():
                    return
                if self._pointer_inside(root):
                    return
                if state["inside"]:
                    state["inside"] = False
                    on_leave()
            except tk.TclError:
                pass

        def leave(_event=None):
            try:
                self.after(delay, check)
            except tk.TclError:
                pass

        seen: set[str] = set()
        for widget in widgets:
            key = str(widget)
            if key in seen:
                continue
            seen.add(key)
            widget.bind("<Enter>", enter, add="+")
            widget.bind("<Leave>", leave, add="+")

    # ------------------------------------------------------------------ small UI helpers
    def _lbl(self, parent, text="", size=9, weight="normal", fg=None, bg=None, **kw):
        from .app import font

        return tk.Label(
            parent, text=text, font=font(size, weight), bg=bg or T.CARD, fg=fg or T.TEXT, **kw
        )

    def _flat_btn(self, parent, text, command, *, fg=None, bg=None, size=9, weight="normal", padx=8, pady=4, cursor="hand2"):
        from .app import S, font

        return tk.Button(
            parent,
            text=text,
            command=command,
            font=font(size, weight),
            bg=bg or T.CARD,
            fg=fg or T.TEXT,
            activebackground=T.CARD_HOVER,
            activeforeground=fg or T.TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor=cursor,
            padx=S(padx),
            pady=S(pady),
            takefocus=1,
        )

    def _pill(self, parent, text, fg, bg, *, size=7):
        from .app import S, font

        return tk.Label(
            parent,
            text=text,
            font=font(size, "bold"),
            bg=bg,
            fg=fg,
            padx=S(7),
            pady=S(2),
        )

    def _back_btn(self, parent, command):
        btn = self._flat_btn(parent, "‹", command, fg=T.PURPLE_SOFT, size=17, padx=4, pady=0)
        btn.configure(font=("Segoe UI", 17))
        return btn

    def _build_flow_pages(self) -> None:
        self._build_home_page()
        self._build_game_page()
        self._build_identity_page()
        self._build_profiles_page()
        self._build_backups_page()
        self._build_settings_page()
        self._build_progress_page()
        self._build_result_page()

    # ------------------------------------------------------------------ game selection
    def _build_home_page(self) -> None:
        from .app import S

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["home"] = page
        self._home_container = tk.Frame(page, bg=T.BG)
        self._home_container.pack(fill="both", expand=True, padx=S(24))
        self._home_top = tk.Frame(self._home_container, bg=T.BG)
        self._home_top.pack(fill="x", pady=(S(18), 0))
        self._home_cards = tk.Frame(self._home_container, bg=T.BG)
        self._home_cards.pack(fill="x", pady=(S(78), 0))
        self._render_home_static()

    def _render_home_static(self) -> None:
        from .app import S

        for child in self._home_top.winfo_children():
            child.destroy()
        shield = tk.Canvas(self._home_top, width=S(68), height=S(68), bg=T.BG, highlightthickness=0, bd=0)
        draw_icon(shield, "shield_check", S(34), S(34), S(54), T.PURPLE_BRIGHT, width=max(2.0, S(2)))
        shield.pack(pady=(S(6), S(2)))
        self._lbl(self._home_top, "Ready to use", 19, "bold", bg=T.BG, anchor="center").pack()
        self._lbl(
            self._home_top, "Select a game to manage.", 10, fg=T.MUTED, bg=T.BG, anchor="center"
        ).pack(pady=(S(4), 0))

    def _render_home(self) -> None:
        if self._game_status is None and getattr(self, "_game_status_result", None) is None and (
            self._game_status_thread is None or not self._game_status_thread.is_alive()
        ):
            self._request_game_status()
        for child in self._home_cards.winfo_children():
            child.destroy()
        self.game_cards = {}
        statuses = self._game_status or {}
        highlight = self._selected_game or next(
            (g["id"] for g in GAMES if statuses.get(g["id"], {}).get("installed")), GAMES[0]["id"]
        )
        self._home_highlight = highlight
        for game in GAMES:
            self._build_home_card(self._home_cards, game)
        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    def _build_home_card(self, parent: tk.Frame, game: dict) -> None:
        from .app import S

        status = self._game_status.get(game["id"], {}) if self._game_status else {}
        checking = self._game_status is None
        installed = bool(status.get("installed"))
        if checking:
            status_text, status_color = "Checking...", T.MUTED
        elif status.get("error"):
            status_text, status_color = "Detection needs attention", T.AMBER_BRIGHT
        elif installed:
            status_text, status_color = "Installed · Ready", T.GREEN_BRIGHT
        else:
            status_text, status_color = "Not installed", T.FAINT

        selected = getattr(self, "_home_highlight", self._selected_game) == game["id"]
        border = T.PURPLE_BRIGHT if selected else T.BORDER
        card = RoundedCard(
            parent, fill=T.CARD, border=border, outer_bg=T.BG, radius=S(10), padx=S(12), pady=S(10),
            min_height=S(94),
        )
        card.pack(fill="x", pady=S(6))

        body = tk.Frame(card.body, bg=T.CARD, cursor="hand2")
        body.pack(fill="both", expand=True)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        art = self._art_image(game["id"], "card")
        if art is not None:
            art_label = tk.Label(body, image=art, bg=T.CARD, cursor="hand2", bd=0, highlightthickness=0)
            art_label.image = art  # type: ignore[attr-defined]
            art_label.grid(row=0, column=0, sticky="w", padx=(0, S(16)), pady=0)
        else:
            art_label = tk.Label(
                body, text=game["name"], font=("Segoe UI", 13, "bold"),
                bg=T.CARD, fg=T.PURPLE_SOFT, width=24, height=2, cursor="hand2",
            )
            art_label.grid(row=0, column=0, sticky="w", padx=(0, S(16)), pady=0)

        info = tk.Frame(body, bg=T.CARD, cursor="hand2")
        info.grid(row=0, column=1, sticky="w")
        title = self._lbl(info, game["name"], 12, "bold", bg=T.CARD, anchor="w", cursor="hand2")
        title.pack(anchor="w")
        status_row = tk.Frame(info, bg=T.CARD, cursor="hand2")
        status_row.pack(anchor="w", pady=(S(4), 0))
        dot = tk.Label(status_row, text="●", font=("Segoe UI", 8), bg=T.CARD, fg=status_color, cursor="hand2")
        dot.pack(side="left", padx=(0, S(5)))
        badge = self._lbl(status_row, status_text, 9, "bold", fg=status_color, bg=T.CARD, cursor="hand2")
        badge.pack(side="left")
        if not checking and status.get("error"):
            self._lbl(
                info, "Read-only detection failed. Open the card for details.", 8, fg=T.MUTED, bg=T.CARD, cursor="hand2"
            ).pack(anchor="w", pady=(S(2), 0))

        arrow_btn = tk.Button(
            body,
            text="›",
            command=lambda gid=game["id"]: self._open_game(gid),
            font=("Segoe UI", 17),
            bg=T.CARD,
            fg=T.TEXT,
            activebackground=T.CARD,
            activeforeground=T.PURPLE_BRIGHT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            cursor="hand2",
            padx=S(14),
            pady=0,
            takefocus=1,
        )
        arrow_btn.grid(row=0, column=2, sticky="e", padx=(0, S(8)))

        def open_card(_event=None, gid=game["id"]):
            self._open_game(gid)

        def hover(on=True, _gid=game["id"]):
            if getattr(self, "_home_highlight", self._selected_game) == _gid:
                card.set_border(T.PURPLE_BRIGHT)
            else:
                card.set_border(T.PURPLE if on else T.BORDER)
            arrow_btn.configure(fg=T.PURPLE_BRIGHT if on else T.TEXT)

        interactive = [card.canvas, body, art_label, info, title, status_row, dot, badge]
        for widget in interactive:
            widget.bind("<Button-1>", open_card)
        self._bind_hover_region(card, interactive + [arrow_btn], lambda: hover(True), lambda: hover(False))

        self.game_cards[game["id"]] = {
            "frame": card,
            "badge": badge,
            "button": arrow_btn,
            "title": title,
            "status": status_text,
        }

    def _refresh_game_status_after_folders(self) -> None:
        self._game_status = None
        self._game_status_result = None
        self._game_status_thread = None
        if getattr(self, "current_page", None) in ("home", "game"):
            self._request_game_status()

    def _request_game_status(self) -> None:
        if self._game_status_thread is not None and self._game_status_thread.is_alive():
            return
        self._game_status = None
        self._game_status_result = None

        def work() -> None:
            status: dict[str, dict] = {}
            try:
                installations = self.cleaner.detect_installations()
                for game in GAMES:
                    match = next((item for item in installations if item.group == game["group"]), None)
                    status[game["id"]] = {
                        "installed": bool(match is not None and match.detected),
                        "paths": [str(path) for path in (match.install_paths if match else ())],
                        "error": None,
                    }
            except Exception as exc:  # detection must never crash the app
                for game in GAMES:
                    status[game["id"]] = {"installed": False, "paths": [], "error": str(exc)}
            self._game_status_result = status

        self._game_status_thread = threading.Thread(target=work, daemon=True, name="hwis-game-status")
        self._game_status_thread.start()
        self.after(25, self._poll_game_status)

    def _poll_game_status(self) -> None:
        if self._closing:
            return
        result = getattr(self, "_game_status_result", None)
        thread = self._game_status_thread
        if result is None:
            if thread is not None and thread.is_alive():
                self.after(25, self._poll_game_status)
                return
            result = {game["id"]: {"installed": False, "paths": [], "error": None} for game in GAMES}
        self._game_status_result = None
        self._game_status = result
        try:
            if self.current_page == "home":
                self._render_home()
            elif self.current_page == "game":
                self._render_game()
            elif self.current_page == "identity":
                self._render_identity()
        except tk.TclError:
            pass

    def _open_game(self, game_id: str) -> None:
        if game_id not in _GAMES_BY_ID:
            return
        if self._flow_busy:
            self._toast("An operation is still running. Wait for it to finish.")
            return
        self._selected_game = game_id
        self._show_page("game")

    # ------------------------------------------------------------------ game functions
    def _build_game_page(self) -> None:
        from .app import S

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["game"] = page
        self._game_header = tk.Frame(page, bg=T.BG)
        self._game_header.pack(fill="x", padx=S(24), pady=(S(10), S(6)))
        self._game_body = tk.Frame(page, bg=T.BG)
        self._game_body.pack(fill="both", expand=True, padx=S(24), pady=(0, S(8)))

    def _render_game(self) -> None:
        from .app import S

        if self._selected_game is None:
            return
        game = _GAMES_BY_ID[self._selected_game]
        for child in self._game_header.winfo_children():
            child.destroy()
        for child in self._game_body.winfo_children():
            child.destroy()
        self._flow_cleaner_card_btn = None
        self._flow_identity_card_btn = None
        self._banner_canvas = None

        self._back_btn(self._game_header, lambda: self._show_page("home")).pack(side="left", padx=(0, S(4)))
        icon_widget(self._game_header, "slashes", S(16), T.PURPLE_BRIGHT, T.BG, pad=0).pack(side="left", padx=(0, S(8)))
        self._lbl(self._game_header, game["title"], 12, "bold", bg=T.BG, anchor="w").pack(side="left")

        banner = self._art_image(game["id"], "banner")
        if banner is not None:
            # At the minimum window width the outer scenery clips evenly while
            # the wordmark stays centered and fully visible.
            banner_frame = tk.Frame(self._game_body, bg=T.BG, highlightthickness=1, highlightbackground=T.BORDER, bd=0)
            banner_frame.pack(fill="x", pady=(0, S(10)))
            banner_canvas = tk.Canvas(
                banner_frame, height=banner.height(), bg=T.SUBTLE_BG, highlightthickness=0, bd=0,
            )
            banner_canvas.pack(fill="x")
            self._banner_canvas = banner_canvas
            banner_item = banner_canvas.create_image(0, 0, anchor="nw", image=banner)
            banner_canvas.image = banner  # type: ignore[attr-defined]

            def center_banner(event, canvas=banner_canvas, item=banner_item, image=banner):
                canvas.coords(item, (event.width - image.width()) // 2, (event.height - image.height()) // 2)

            banner_canvas.bind("<Configure>", center_banner)
        else:
            ph = tk.Frame(self._game_body, bg=T.SUBTLE_BG, height=S(150), highlightthickness=1, highlightbackground=T.BORDER)
            ph.pack(fill="x", pady=(0, S(10)))
            self._lbl(ph, game["name"], 20, "bold", bg=T.SUBTLE_BG, fg=T.PURPLE_SOFT).pack(expand=True)

        checking = self._game_status is None
        status = self._game_status.get(game["id"], {}) if self._game_status else {}
        installed = bool(status.get("installed"))
        problem = status.get("error")
        availability = (
            "Checking installation..."
            if checking
            else ("Installation detection needs attention" if problem else ("Installed · Ready" if installed else "Not installed"))
        )
        availability_color = (
            T.MUTED if checking else (T.AMBER_BRIGHT if problem else (T.GREEN_BRIGHT if installed else T.FAINT))
        )

        cards_row = tk.Frame(self._game_body, bg=T.BG)
        cards_row.pack(fill="x", pady=(0, S(10)))
        cards_row.grid_columnconfigure(0, weight=1, uniform="fn")
        cards_row.grid_columnconfigure(1, weight=1, uniform="fn")

        # ---- Cleaner card
        cleaner_border = T.PURPLE if not checking and installed else T.BORDER
        cleaner_card = RoundedCard(
            cards_row, fill=T.CARD, border=cleaner_border, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(12),
            min_height=S(196),
        )
        cleaner_card.grid(row=0, column=0, sticky="nsew", padx=(0, S(6)))
        c_body = cleaner_card.body
        c_icon_canvas = tk.Canvas(c_body, width=S(58), height=S(58), bg=T.CARD, highlightthickness=0, bd=0)
        draw_icon(c_icon_canvas, "broom", S(29), S(29), S(44), T.PURPLE_BRIGHT, width=max(2.0, S(2.0)))
        c_icon_canvas.pack(pady=(S(6), S(4)))
        self._lbl(c_body, "Cleaner", 13, "bold", bg=T.CARD, anchor="center").pack()
        self._lbl(
            c_body,
            f"Removes approved logs, caches and temporary files for {game['name']}.",
            9, fg=T.MUTED, bg=T.CARD, anchor="center", justify="center", wraplength=S(360),
        ).pack(pady=(S(4), S(3)))
        self._lbl(
            c_body,
            f"{availability} · Verified backup before removal · No restart",
            8, fg=availability_color if not checking else T.MUTED, bg=T.CARD, anchor="center", justify="center", wraplength=S(380),
        ).pack()
        arrow_c = tk.Button(
            c_body, text="›", command=lambda gid=game["id"]: self._run_cleaner_flow(gid),
            font=("Segoe UI", 16), bg=T.CARD, fg=T.MUTED, activebackground=T.CARD, activeforeground=T.PURPLE_BRIGHT,
            relief="flat", bd=0, highlightthickness=0, cursor="hand2", padx=S(6), pady=0,
        )
        arrow_c.place(relx=0.975, rely=0.5, anchor="e")
        self._flow_cleaner_card_btn = arrow_c
        cleaner_card.canvas.configure(cursor="hand2")
        c_body.configure(cursor="hand2")
        cleaner_widgets = [cleaner_card.canvas, c_body, c_icon_canvas] + [w for w in c_body.winfo_children() if w is not arrow_c]
        for widget in cleaner_widgets:
            widget.bind("<Button-1>", lambda _e, gid=game["id"]: self._run_cleaner_flow(gid))
            widget.configure(cursor="hand2")
        self._bind_hover_region(
            cleaner_card, cleaner_widgets + [arrow_c],
            lambda: (cleaner_card.set_border(T.PURPLE_BRIGHT), arrow_c.configure(fg=T.PURPLE_BRIGHT)),
            lambda: (cleaner_card.set_border(cleaner_border), arrow_c.configure(fg=T.MUTED)),
        )

        # ---- Identity card
        identity_card = RoundedCard(
            cards_row, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(12),
            min_height=S(196),
        )
        identity_card.grid(row=0, column=1, sticky="nsew", padx=(S(6), 0))
        i_body = identity_card.body
        i_icon_canvas = tk.Canvas(i_body, width=S(58), height=S(58), bg=T.CARD, highlightthickness=0, bd=0)
        draw_icon(i_icon_canvas, "fingerprint", S(29), S(29), S(44), T.PURPLE_BRIGHT, width=max(2.0, S(2.0)))
        i_icon_canvas.pack(pady=(S(6), S(4)))
        self._lbl(i_body, "Identity Sandbox", 13, "bold", bg=T.CARD, anchor="center").pack()
        self._lbl(
            i_body,
            f"Manage a simulated hardware identity for {game['name']}.",
            9, fg=T.MUTED, bg=T.CARD, anchor="center", justify="center", wraplength=S(360),
        ).pack(pady=(S(4), S(3)))
        self._lbl(
            i_body,
            "SIMULATION ONLY — app data; no VM, OS isolation or hardware change",
            8, fg=T.AMBER_BRIGHT, bg=T.CARD, anchor="center", justify="center", wraplength=S(380),
        ).pack()
        arrow_i = tk.Button(
            i_body, text="›", command=self._open_identity_screen,
            font=("Segoe UI", 16), bg=T.CARD, fg=T.MUTED, activebackground=T.CARD, activeforeground=T.PURPLE_BRIGHT,
            relief="flat", bd=0, highlightthickness=0, cursor="hand2", padx=S(6), pady=0,
        )
        arrow_i.place(relx=0.975, rely=0.5, anchor="e")
        self._flow_identity_card_btn = arrow_i
        i_body.configure(cursor="hand2")
        identity_widgets = [identity_card.canvas, i_body, i_icon_canvas] + [w for w in i_body.winfo_children() if w is not arrow_i]
        for widget in identity_widgets:
            widget.bind("<Button-1>", lambda _e: self._open_identity_screen())
            widget.configure(cursor="hand2")
        self._bind_hover_region(
            identity_card, identity_widgets + [arrow_i],
            lambda: (identity_card.set_border(T.PURPLE_BRIGHT), arrow_i.configure(fg=T.PURPLE_BRIGHT)),
            lambda: (identity_card.set_border(T.BORDER), arrow_i.configure(fg=T.MUTED)),
        )

        # ---- info strip
        info_card = RoundedCard(
            self._game_body, fill=T.SUBTLE_BG, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(10),
        )
        info_card.pack(fill="x")
        strip = info_card.body
        strip.grid_columnconfigure(1, weight=1)
        strip.grid_columnconfigure(3, weight=1)
        icon_holder = tk.Frame(strip, bg=T.SUBTLE_BG)
        icon_holder.grid(row=0, column=0, rowspan=2, padx=(0, S(12)))
        ic = tk.Canvas(icon_holder, width=S(30), height=S(30), bg=T.SUBTLE_BG, highlightthickness=0, bd=0)
        draw_icon(ic, "info", S(15), S(15), S(23), T.PURPLE_BRIGHT)
        ic.pack()
        self._lbl(strip, "Cleaner", 9, "bold", bg=T.SUBTLE_BG, anchor="w").grid(row=0, column=1, sticky="w")
        self._lbl(
            strip, "Frees space and removes approved temporary files and logs.", 8, fg=T.MUTED, bg=T.SUBTLE_BG, anchor="w", justify="left"
        ).grid(row=1, column=1, sticky="w", pady=(S(2), 0))
        tk.Frame(strip, bg=T.BORDER, width=1).grid(row=0, column=2, rowspan=2, sticky="ns", padx=S(14))
        self._lbl(strip, "Identity Sandbox", 9, "bold", bg=T.SUBTLE_BG, anchor="w").grid(row=0, column=3, sticky="w")
        self._lbl(
            strip, "Stores simulated identifiers in app data only. No isolated VM or OS.", 8, fg=T.MUTED, bg=T.SUBTLE_BG, anchor="w", justify="left"
        ).grid(row=1, column=3, sticky="w", pady=(S(2), 0))

        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    def _open_identity_screen(self) -> None:
        if self._flow_busy:
            self._toast("An operation is still running. Wait for it to finish.")
            return
        if self._selected_game is None:
            return
        self._show_page("identity")

    # ------------------------------------------------------------------ identity profile choice
    def _build_identity_page(self) -> None:
        from .app import S

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["identity"] = page
        self._identity_header = tk.Frame(page, bg=T.BG)
        self._identity_header.pack(fill="x", padx=S(24), pady=(S(10), S(6)))
        self._identity_body = tk.Frame(page, bg=T.BG)
        self._identity_body.pack(fill="both", expand=True, padx=S(24), pady=(0, S(8)))

    def _render_identity(self) -> None:
        from .app import S

        if self._selected_game is None:
            return
        game = _GAMES_BY_ID[self._selected_game]
        for child in self._identity_header.winfo_children():
            child.destroy()
        for child in self._identity_body.winfo_children():
            child.destroy()
        self._identity_temp_btn = None
        self._identity_persistent_btn = None

        self._back_btn(self._identity_header, lambda: self._show_page("game")).pack(side="left", padx=(0, S(4)))
        self._logo_widget(self._identity_header, game["id"], T.BG).pack(side="left", padx=(0, S(8)))
        self._lbl(self._identity_header, "Identity Sandbox", 12, "bold", bg=T.BG).pack(side="left")

        wrap = tk.Frame(self._identity_body, bg=T.BG)
        wrap.pack(fill="x", padx=S(8), pady=(S(50), 0))

        def choice_card(icon_name, title, badge, desc, note, on_click, border, is_temp):
            card = RoundedCard(
                wrap, fill=T.CARD, border=border, outer_bg=T.BG, radius=S(10), padx=S(16), pady=S(16),
                min_height=S(130),
            )
            card.pack(fill="x", pady=S(7))
            inner = tk.Frame(card.body, bg=T.CARD, cursor="hand2")
            inner.pack(fill="both", expand=True)
            inner.grid_columnconfigure(1, weight=1)
            holder = tk.Frame(inner, bg=T.PURPLE_BG, width=S(50), height=S(50), highlightthickness=1, highlightbackground=T.PURPLE)
            holder.grid(row=0, column=0, rowspan=2, padx=(0, S(16)), sticky="w")
            holder.grid_propagate(False)
            ic = tk.Canvas(holder, width=S(46), height=S(46), bg=T.PURPLE_BG, highlightthickness=0, bd=0)
            draw_icon(ic, icon_name, S(23), S(23), S(30), T.PURPLE_BRIGHT, width=max(1.8, S(1.8)))
            ic.pack(expand=True)
            text_col = tk.Frame(inner, bg=T.CARD, cursor="hand2")
            text_col.grid(row=0, column=1, sticky="w")
            top = tk.Frame(text_col, bg=T.CARD, cursor="hand2")
            top.pack(anchor="w")
            self._lbl(top, title, 11, "bold", bg=T.CARD, cursor="hand2").pack(side="left")
            if badge:
                self._pill(top, badge, T.PURPLE_SOFT, T.PURPLE_BG, size=7).pack(side="left", padx=(S(8), 0))
            self._lbl(
                text_col, desc, 9, fg=T.MUTED, bg=T.CARD, anchor="w", justify="left", wraplength=S(720), cursor="hand2"
            ).pack(anchor="w", pady=(S(4), 0))
            self._lbl(
                text_col, note, 8, fg=T.AMBER_BRIGHT if not is_temp else T.FAINT, bg=T.CARD, anchor="w", justify="left",
                wraplength=S(720), cursor="hand2",
            ).pack(anchor="w", pady=(S(3), 0))
            arrow = tk.Button(
                inner, text="›", command=on_click, font=("Segoe UI", 16), bg=T.CARD, fg=T.TEXT,
                activebackground=T.CARD, activeforeground=T.PURPLE_BRIGHT, relief="flat", bd=0,
                highlightthickness=0, cursor="hand2", padx=S(8), pady=0,
            )
            arrow.grid(row=0, column=2, rowspan=2, sticky="e")
            widgets = [card.canvas, inner, holder, ic, text_col, top] + list(text_col.winfo_children()) + list(top.winfo_children())
            clickable = []
            for w in widgets:
                if w is arrow:
                    continue
                try:
                    w.bind("<Button-1>", lambda _e, cb=on_click: cb())
                    w.configure(cursor="hand2")
                    clickable.append(w)
                except tk.TclError:
                    pass
            self._bind_hover_region(
                card, clickable + [arrow],
                lambda c=card, a=arrow: (c.set_border(T.PURPLE_BRIGHT), a.configure(fg=T.PURPLE_BRIGHT)),
                lambda c=card, b=border, a=arrow: (c.set_border(b), a.configure(fg=T.TEXT)),
            )
            return arrow

        self._identity_temp_btn = choice_card(
            "clock",
            "Temporary Identity Profile",
            "Recommended",
            "Session-based simulated identity. It stays active only for this app session and is discarded when the session ends, the app closes or Windows restarts.",
            "Simulation only. No VM, OS isolation or hardware change. No risk acknowledgement needed.",
            self._start_temporary_profile,
            T.PURPLE,
            True,
        )
        self._identity_persistent_btn = choice_card(
            "layers",
            "Persistent Identity Profile",
            "",
            "Simulated identity saved in this app's library. It stays available across supported restarts until you restore, reset or remove it.",
            "Simulation only. Requires risk acknowledgement. Not visible to games, anti-cheat or Windows.",
            lambda: self._show_persistent_warning(self._start_persistent_profile),
            T.BORDER,
            False,
        )

        info_card = RoundedCard(
            wrap, fill=T.SUBTLE_BG, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(10),
        )
        info_card.pack(fill="x", pady=(S(12), 0))
        strip = info_card.body
        strip.grid_columnconfigure(1, weight=1)
        ic = tk.Canvas(strip, width=S(28), height=S(28), bg=T.SUBTLE_BG, highlightthickness=0, bd=0)
        draw_icon(ic, "info", S(14), S(14), S(22), T.PURPLE_BRIGHT)
        ic.grid(row=0, column=0, rowspan=3, padx=(0, S(12)))
        self._lbl(strip, "Temporary = Session only. Discarded when the session ends.", 8, "bold", bg=T.SUBTLE_BG, anchor="w").grid(row=0, column=1, sticky="w")
        self._lbl(strip, "Persistent = Saved in the app library until restored, reset or removed.", 8, "bold", bg=T.SUBTLE_BG, anchor="w").grid(row=1, column=1, sticky="w", pady=(S(2), 0))
        self._lbl(
            strip,
            "Both options store app data only. No virtual machine or isolated operating system exists, and games or Windows do not see these values.",
            8, fg=T.MUTED, bg=T.SUBTLE_BG, anchor="w", justify="left", wraplength=S(820),
        ).grid(row=2, column=1, sticky="w", pady=(S(3), 0))
        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    def _show_persistent_warning(self, on_continue) -> None:
        from .app import S, font

        if self._persistent_warning_window is not None and self._persistent_warning_window.winfo_exists():
            self._persistent_on_continue = on_continue
            self._persistent_ack_var.set(False)
            self._update_persistent_continue()
            self._persistent_warning_window.lift()
            return
        win = tk.Toplevel(self)
        self._persistent_warning_window = win
        win.title("Persistent identity profile — risk acknowledgement")
        win.configure(bg=T.BG)
        win.resizable(False, False)
        win.overrideredirect(True)
        try:
            win.transient(self)
            win.grab_set()
        except tk.TclError:
            pass
        width = S(630)
        height = min(S(600), max(S(500), self.winfo_screenheight() - S(80)))
        x = self.winfo_rootx() + max(0, (self.winfo_width() - width) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - height) // 2)
        win.geometry(f"{width}x{height}+{x}+{y}")
        self._persistent_ack_var.set(False)
        self._persistent_on_continue = on_continue

        outer = tk.Frame(win, bg=T.BG, highlightthickness=1, highlightbackground=T.BORDER_STRONG)
        outer.pack(fill="both", expand=True)
        panel = tk.Frame(outer, bg=T.CARD)
        panel.pack(fill="both", expand=True, padx=S(1), pady=S(1))

        # Title row with warning icon and close control.
        title_row = tk.Frame(panel, bg=T.CARD)
        title_row.pack(fill="x", padx=S(18), pady=(S(12), S(4)))
        draw_warn = tk.Canvas(title_row, width=S(28), height=S(28), bg=T.CARD, highlightthickness=0, bd=0)
        draw_icon(draw_warn, "warning", S(14), S(14), S(21), T.AMBER_BRIGHT, width=max(1.6, S(1.6)))
        draw_warn.pack(side="left", padx=(0, S(8)))
        self._lbl(title_row, "Persistent Identity Profile — Risk Acknowledgement", 12, "bold", bg=T.CARD).pack(side="left")
        close = self._flat_btn(title_row, "✕", self._cancel_persistent_warning, fg=T.MUTED, bg=T.CARD, size=11, padx=6, pady=0)
        close.pack(side="right")

        inner = tk.Frame(panel, bg=T.CARD)
        inner.pack(fill="both", expand=True, padx=S(18), pady=(S(4), S(12)))
        self._lbl(inner, "You are about to save a persistent simulated identity.", 11, "bold", bg=T.CARD, anchor="w").pack(fill="x")
        self._lbl(
            inner, _WARNING_INTRO, 9, fg=T.MUTED, bg=T.CARD, anchor="w", justify="left", wraplength=S(572)
        ).pack(fill="x", pady=(S(4), S(8)))

        risk_card = RoundedCard(
            inner, fill=T.SUBTLE_BG, border=T.BORDER, outer_bg=T.CARD, radius=S(10), padx=S(12), pady=S(8),
        )
        risk_card.pack(fill="both", expand=True)
        risk_inner = risk_card.body
        self._lbl(risk_inner, "Risks & Considerations", 9, "bold", fg=T.TEXT, bg=T.SUBTLE_BG, anchor="w").pack(fill="x", pady=(0, S(4)))
        for icon_name, label, body_text in _RISKS:
            row = tk.Frame(risk_inner, bg=T.SUBTLE_BG)
            row.pack(fill="x", pady=S(2))
            ic = tk.Canvas(row, width=S(20), height=S(20), bg=T.SUBTLE_BG, highlightthickness=0, bd=0)
            draw_icon(ic, icon_name, S(10), S(10), S(14), T.PURPLE_SOFT, width=max(1.3, S(1.3)))
            ic.pack(side="left", anchor="n", padx=(0, S(8)), pady=(S(1), 0))
            text_col = tk.Frame(row, bg=T.SUBTLE_BG)
            text_col.pack(side="left", fill="x", expand=True)
            line = tk.Frame(text_col, bg=T.SUBTLE_BG)
            line.pack(fill="x")
            self._lbl(line, label + " — ", 8, "bold", fg=T.TEXT, bg=T.SUBTLE_BG, anchor="w").pack(side="left")
            self._lbl(
                line, body_text, 8, fg=T.MUTED, bg=T.SUBTLE_BG, anchor="w", justify="left",
                wraplength=S(355),
            ).pack(side="left", fill="x", expand=True)

        ack_row = tk.Frame(inner, bg=T.CARD)
        ack_row.pack(fill="x", pady=(S(8), S(8)))
        ack = tk.Checkbutton(
            ack_row,
            text=_ACK_TEXT,
            variable=self._persistent_ack_var,
            command=self._update_persistent_continue,
            font=font(8),
            bg=T.CARD,
            fg=T.TEXT,
            activebackground=T.CARD,
            activeforeground=T.TEXT,
            selectcolor=T.SUBTLE_BG,
            highlightthickness=0,
            wraplength=S(520),
            justify="left",
            anchor="w",
            cursor="hand2",
        )
        ack.pack(fill="x")

        buttons = tk.Frame(inner, bg=T.CARD)
        buttons.pack(fill="x")
        buttons.grid_columnconfigure(0, weight=1, uniform="warnbtn")
        buttons.grid_columnconfigure(1, weight=1, uniform="warnbtn")
        self._persistent_cancel_btn = self._button(buttons, "Cancel", self._cancel_persistent_warning, "secondary")
        self._persistent_cancel_btn.configure(font=font(9, "bold"), pady=S(7))
        self._persistent_cancel_btn.grid(row=0, column=0, sticky="ew", padx=(0, S(5)))
        self._persistent_continue_btn = tk.Button(
            buttons,
            text="I Understand — Continue",
            command=self._confirm_persistent_warning,
            font=font(9, "bold"),
            relief="flat",
            bd=0,
            highlightthickness=1,
            bg=T.PURPLE,
            fg="#FFFFFF",
            activebackground=T.PURPLE_DARK,
            activeforeground="#FFFFFF",
            disabledforeground="#6F6A82",
            highlightbackground=T.PURPLE,
            cursor="hand2",
            padx=S(14),
            pady=S(7),
            takefocus=1,
        )
        self._persistent_continue_btn.grid(row=0, column=1, sticky="ew", padx=(S(5), 0))
        self._update_persistent_continue()
        win.protocol("WM_DELETE_WINDOW", self._cancel_persistent_warning)
        win.bind("<Escape>", lambda _event: self._cancel_persistent_warning())

        # Drag the dialog by its title row.
        drag = {"x": 0, "y": 0}

        def start_drag(event):
            drag["x"], drag["y"] = event.x_root - win.winfo_x(), event.y_root - win.winfo_y()

        def move_drag(event):
            win.geometry(f"+{event.x_root - drag['x']}+{event.y_root - drag['y']}")

        for widget in (title_row, draw_warn):
            widget.bind("<ButtonPress-1>", start_drag)
            widget.bind("<B1-Motion>", move_drag)
        win.focus_set()

    def _update_persistent_continue(self) -> None:
        button = self._persistent_continue_btn
        if button is None:
            return
        enabled = bool(self._persistent_ack_var.get())
        button.configure(
            state=tk.NORMAL if enabled else tk.DISABLED,
            bg=T.PURPLE if enabled else "#26203A",
            fg="#FFFFFF" if enabled else "#736D86",
            cursor="hand2" if enabled else "arrow",
        )

    def _cancel_persistent_warning(self) -> None:
        win = self._persistent_warning_window
        self._persistent_warning_window = None
        self._persistent_on_continue = None
        self._persistent_ack_var.set(False)
        if win is not None:
            try:
                win.grab_release()
            except tk.TclError:
                pass
            try:
                win.destroy()
            except tk.TclError:
                pass

    def _confirm_persistent_warning(self) -> None:
        if not self._persistent_ack_var.get():
            return
        callback = self._persistent_on_continue
        self._cancel_persistent_warning()
        if callback is not None:
            callback()

    # ------------------------------------------------------------------ profile operations
    def _ensure_environment(self) -> bool:
        if not self.service.environment_active:
            try:
                self.service.start_environment()
            except Exception as exc:
                messagebox.showerror("Hardware Identity Sandbox", f"The app session could not start.\n\n{exc}", parent=self)
                return False
        return True

    def _start_temporary_profile(self) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        if self._selected_game is None:
            return
        if not self._ensure_environment():
            return
        game = _GAMES_BY_ID[self._selected_game]

        def worker(_event: threading.Event, run_queue: queue.Queue):
            run_queue.put(("stage", _TEMP_STAGES[0]))
            profile = self.service.generate_profile()
            run_queue.put(("stage", _TEMP_STAGES[1]))
            return {"profile": profile, "mode": "temporary"}

        self._begin_progress(
            game["id"],
            "Identity Sandbox — Temporary simulation",
            _TEMP_STAGES[0],
            worker,
            self._identity_done,
            cancellable=False,
            header_title="Temporary Identity (simulation)",
            progress_title="Saving temporary simulated identity...",
            icon="fingerprint",
            stages=list(_TEMP_STAGES),
        )

    def _start_persistent_profile(self, profile_id: str | None = None) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        if self._selected_game is None:
            return
        if not self._ensure_environment():
            return
        game = _GAMES_BY_ID[self._selected_game]
        existing = profile_id is not None or bool(self.service.saved_profiles)
        if existing:
            stages = ["Loading persistent profile", "Preparing result"]
        else:
            stages = list(_PERSISTENT_STAGES)

        def worker(_event: threading.Event, run_queue: queue.Queue):
            if profile_id is not None:
                run_queue.put(("stage", stages[0]))
                profile = self.service.load_saved(profile_id)
            elif self.service.saved_profiles:
                run_queue.put(("stage", stages[0]))
                profile = self.service.load_saved(self.service.saved_profiles[0].profile_id)
            else:
                run_queue.put(("stage", _PERSISTENT_STAGES[0]))
                profile = self.service.generate_profile()
                run_queue.put(("stage", _PERSISTENT_STAGES[1]))
                profile = self.service.save_current()
            run_queue.put(("stage", "Preparing result"))
            return {"profile": profile, "mode": "persistent"}

        self._begin_progress(
            game["id"],
            "Identity Sandbox — Persistent simulation",
            stages[0],
            worker,
            self._identity_done,
            cancellable=False,
            header_title="Persistent Identity (simulation)",
            progress_title="Saving persistent simulated identity...",
            icon="fingerprint",
            stages=stages if "Preparing result" in stages else stages + ["Preparing result"],
        )

    def _identity_done(self, kind: str, payload) -> None:
        game = _GAMES_BY_ID.get(self._selected_game or "", GAMES[0])
        if kind != "done":
            message = str(payload)
            data = {
                "game_id": game["id"],
                "game_name": game["name"],
                "operation": "Identity Sandbox",
                "status": "Cancelled" if kind == "cancelled" else "Failed",
                "duration_ms": 0.0,
                "fields": [("Status", "Cancelled" if kind == "cancelled" else "Failed"), ("Error", message)],
                "warnings": [],
                "errors": [] if kind == "cancelled" else [message],
                "details": [message],
                "identity": True,
                "backup_id": None,
                "return_page": "game",
            }
            self._show_result(data)
            return
        profile = payload["profile"]
        persistent = profile.lifetime is Lifetime.SAVED or payload["mode"] == "persistent"
        kind_label = "Persistent" if persistent else "Temporary"
        status_line = (
            "Saved and active in this app session (simulation). It stays on disk across app restarts until you remove it."
            if persistent
            else "Active in this app session only (simulation). It is discarded when you end the session or close the app."
        )
        scope_line = "Simulation only — no VM or isolated OS is running. Games and Windows do not see these values."
        fields = [
            ("Profile", profile.name),
            ("Profile Type", f"{kind_label} simulated profile"),
            ("Status", status_line),
            ("Scope", scope_line),
            ("Changes Applied", "App data only — simulated identifiers stored. No hardware, VM, Windows or game changes."),
            (
                "Backup",
                "Not created — persistent profile is saved in the app library." if persistent else "Not applicable — session-only profile.",
            ),
            ("Restart Required", "No"),
            ("Created", _local_time(profile.created_at)),
        ]
        warnings = [
            "Simulation only: this app stores simulated identifiers. It does not start a VM, isolate software, or change your hardware or Windows identity.",
            "Hyper-V export is unverified and applies only static MAC addresses and vTPM to a new empty VM. Serial numbers, SMBIOS UUID, machine ID and computer name are not applied inside a guest OS.",
        ]
        if persistent:
            warnings.insert(1, "A persistent simulated profile stays on disk until you remove it.")
        details = [f"{label}: {value}" for label, value in fields]
        details.extend(
            [
                f"Profile ID: {profile.profile_id}",
                f"Virtual TPM plan: {'Enabled (plan only, not applied)' if profile.tpm.enabled else 'Disabled (not applied)'}",
                "",
                "This app does not create an isolated environment or modify your physical hardware or Windows identity.",
                "Open Workspace from Settings > Advanced tools to view or edit simulated values.",
                "Hyper-V export in Settings > Advanced tools is export-only and unverified.",
            ]
        )
        if self._flow_stage_history:
            details.extend(["", "Stages:"] + [f"- {item}" for item in self._flow_stage_history])
        data = {
            "game_id": game["id"],
            "game_name": game["name"],
            "operation": f"Identity Sandbox — {kind_label} profile (simulation)",
            "status": "Simulated only",
            "duration_ms": (time.perf_counter() - self._flow_started) * 1000.0 if hasattr(self, "_flow_started") else 0.0,
            "fields": fields,
            "warnings": warnings,
            "errors": [],
            "details": details,
            "identity": True,
            "backup_id": None,
            "return_page": "game",
            "persistent": persistent,
        }
        self._show_result(data)

    # ------------------------------------------------------------------ progress screen
    def _build_progress_page(self) -> None:
        from .app import S

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["progress"] = page
        self._flow_progress_header = tk.Frame(page, bg=T.BG)
        self._flow_progress_header.pack(fill="x", padx=S(24), pady=(S(10), S(2)))
        self._render_progress_header()

        body = tk.Frame(page, bg=T.BG)
        body.pack(fill="both", expand=True, padx=S(24), pady=(0, S(8)))
        center = tk.Frame(body, bg=T.BG)
        center.pack(expand=True, fill="x")

        ring_wrap = tk.Frame(center, bg=T.BG)
        ring_wrap.pack(pady=(S(2), S(2)))
        self._flow_ring_canvas = tk.Canvas(ring_wrap, width=S(124), height=S(124), bg=T.BG, highlightthickness=0, bd=0)
        self._flow_ring_canvas.pack()
        self._flow_ring_track = self._flow_ring_canvas.create_oval(
            S(10), S(10), S(114), S(114), outline="#2C2738", width=max(4, S(4))
        )
        self._flow_ring_arc = self._flow_ring_canvas.create_arc(
            S(10), S(10), S(114), S(114), start=90, extent=100, style=tk.ARC, outline=T.PURPLE_BRIGHT, width=max(4, S(4))
        )

        self._lbl(center, "", 15, "bold", bg=T.BG, anchor="center", textvariable=self._flow_progress_title_var).pack(pady=(S(2), 0))
        self._lbl(
            center, "", 9, bg=T.BG, fg=T.MUTED, anchor="center", justify="center", wraplength=S(640),
            textvariable=self._flow_progress_stage_var,
        ).pack(pady=(S(2), S(10)))

        bar_row = tk.Frame(center, bg=T.BG)
        bar_row.pack(fill="x", padx=S(58), pady=(0, S(10)))
        self._flow_progress_bar = ttk.Progressbar(
            bar_row, orient="horizontal", mode="indeterminate", style="Hwis.Horizontal.TProgressbar", maximum=100
        )
        self._flow_progress_bar.pack(side="left", fill="x", expand=True)
        self._lbl(bar_row, "", 9, "bold", bg=T.BG, fg=T.PURPLE_SOFT, width=5, anchor="e", textvariable=self._flow_percent_var).pack(side="left", padx=(S(10), 0))

        stage_card = RoundedCard(
            center, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(16), pady=S(10),
        )
        stage_card.pack(fill="x", padx=S(34))
        self._flow_stages_frame = stage_card.body
        self._flow_progress_detail_var.set("")
        self._lbl(
            stage_card.body, "", 8, bg=T.CARD, fg=T.MUTED, anchor="w", textvariable=self._flow_progress_detail_var,
        ).pack(fill="x", pady=(S(6), 0), side="bottom")
        self._flow_stage_rows = tk.Frame(stage_card.body, bg=T.CARD)
        self._flow_stage_rows.pack(fill="x")
        self._flow_progress_warning_var.set("")
        self._flow_progress_warning_label = self._lbl(
            stage_card.body, "", 8, "bold", bg=T.CARD, fg=T.AMBER_BRIGHT, anchor="w", justify="left", wraplength=S(760),
            textvariable=self._flow_progress_warning_var,
        )

        actions = tk.Frame(center, bg=T.BG)
        actions.pack(fill="x", padx=S(34), pady=(S(8), 0))
        self._flow_cancel_btn = self._button(actions, "Cancel safely", self._on_flow_cancel, "secondary")
        self._flow_cancel_btn.pack(side="right")
        self._enable_button(self._flow_cancel_btn, False, "secondary")

    def _render_progress_header(self) -> None:
        from .app import S

        header = getattr(self, "_flow_progress_header", None)
        if header is None:
            return
        for child in header.winfo_children():
            child.destroy()
        game_id = getattr(self, "_flow_game_id", None) or self._selected_game
        if game_id in _GAMES_BY_ID:
            self._logo_widget(header, game_id, T.BG).pack(side="left", padx=(0, S(8)))
        else:
            icon_widget(header, "slashes", S(16), T.PURPLE_BRIGHT, T.BG).pack(side="left", padx=(0, S(8)))
        self._lbl(header, "", 12, "bold", bg=T.BG, textvariable=self._flow_progress_header_var).pack(side="left")

    def _draw_progress_icon(self, name: str | None) -> None:
        canvas = getattr(self, "_flow_ring_canvas", None)
        if canvas is None:
            return
        from .app import S

        existing = getattr(self, "_flow_ring_icon_canvas", None)
        if existing is not None and existing.winfo_exists():
            existing.destroy()
        self._flow_ring_icon_canvas = None
        if not name:
            return
        inner = tk.Canvas(canvas, width=S(54), height=S(54), bg=T.BG, highlightthickness=0, bd=0)
        draw_icon(inner, name, S(27), S(27), S(42), T.PURPLE_BRIGHT, width=max(2.0, S(2.2)))
        canvas.create_window(S(62), S(62), window=inner)
        self._flow_ring_icon_canvas = inner

    def _render_progress_stages(self) -> None:
        from .app import S

        frame = getattr(self, "_flow_stage_rows", None)
        if frame is None:
            return
        for child in frame.winfo_children():
            child.destroy()
        plan = list(getattr(self, "_flow_stage_plan", []) or [])
        if not plan:
            return
        idx = self._flow_stage_index
        failed = self._flow_stage_failed
        for i, label in enumerate(plan):
            if i < idx:
                state = "done"
            elif i == idx:
                state = "failed" if failed else "current"
            else:
                state = "pending"
            row = tk.Frame(frame, bg=T.CARD)
            row.pack(fill="x", pady=S(2))
            ic = tk.Canvas(row, width=S(20), height=S(20), bg=T.CARD, highlightthickness=0, bd=0)
            if state == "done":
                draw_icon(ic, "check", S(10), S(10), S(14), T.GREEN_BRIGHT, width=max(1.8, S(1.8)))
                fg, weight = T.TEXT, "normal"
            elif state == "current":
                ic.create_oval(S(4), S(4), S(16), S(16), outline=T.PURPLE_BRIGHT, width=max(1.6, S(1.6)))
                fg, weight = T.TEXT, "bold"
            elif state == "failed":
                draw_icon(ic, "x_circle", S(10), S(10), S(15), T.RED_BRIGHT, width=max(1.6, S(1.6)))
                fg, weight = T.RED_BRIGHT, "normal"
            else:
                ic.create_oval(S(4), S(4), S(16), S(16), outline=T.FAINT, width=max(1.4, S(1.4)))
                fg, weight = T.MUTED, "normal"
            ic.pack(side="left", padx=(0, S(8)))
            self._lbl(row, label, 9, weight, fg=fg, bg=T.CARD, anchor="w").pack(side="left")

    def _begin_progress(
        self,
        game_id: str,
        operation: str,
        first_stage: str,
        worker,
        done_callback,
        *,
        cancellable: bool,
        header_title: str = "",
        progress_title: str = "",
        icon: str = "broom",
        stages: list[str] | None = None,
    ) -> None:
        self._flow_busy = True
        self._flow_cancellable = cancellable
        self._flow_done_callback = done_callback
        self._flow_started = time.perf_counter()
        self._flow_game_id = game_id
        self._flow_operation = operation
        self._flow_queue = queue.Queue()
        self._flow_cancel_event = threading.Event()
        self._flow_stage_plan = list(stages or [first_stage])
        if first_stage and first_stage not in self._flow_stage_plan:
            self._flow_stage_plan.insert(0, first_stage)
        self._flow_stage_index = self._find_stage_index(first_stage) if first_stage else 0
        self._flow_stage_failed = False
        self._flow_ring_determinate = None
        self._flow_ring_angle = 0.0
        self._flow_stage_history = []
        self._flow_progress_warnings = []
        self._flow_progress_warning_var.set("")
        self._flow_progress_header_var.set(header_title or operation)
        self._render_progress_header()
        self._flow_progress_title_var.set(progress_title or "Working...")
        self._flow_progress_stage_var.set(first_stage or "Starting...")
        self._flow_progress_detail_var.set(
            "No percentage is estimated during scanning. Progress is measured only while files are processed."
            if cancellable
            else "Simulation step runs in the background. No progress percentage is estimated."
        )
        self._flow_percent_var.set("")
        try:
            self._flow_progress_warning_label.pack_forget()
        except (AttributeError, tk.TclError):
            pass
        self._render_progress_stages()
        self._draw_progress_icon(icon)
        try:
            self._flow_progress_bar.stop()
            self._flow_progress_bar.configure(mode="indeterminate", value=0)
            self._flow_progress_bar.start(12)
        except tk.TclError:
            pass
        self._enable_button(self._flow_cancel_btn, cancellable, "secondary")
        self._flow_cancel_btn.configure(text="Cancel safely")
        self._show_page("progress")
        if self._flow_anim_id is None:
            self._animate_flow_progress()

        run_queue = self._flow_queue
        cancel_event = self._flow_cancel_event

        def run() -> None:
            try:
                result = worker(cancel_event, run_queue)
                run_queue.put(("done", result))
            except CleanerCancelled as exc:
                run_queue.put(("cancelled", exc))
            except Exception as exc:  # reported on the result screen
                run_queue.put(("error", exc))

        threading.Thread(target=run, daemon=True, name="hwis-flow-worker").start()
        self.after(40, self._poll_flow_queue)

    def _animate_flow_progress(self) -> None:
        self._flow_anim_id = None
        if self._closing or not self._flow_busy:
            return
        try:
            canvas = self._flow_ring_canvas
            if self.current_page == "progress" and canvas is not None and canvas.winfo_exists():
                if self._flow_ring_determinate is not None:
                    extent = -360.0 * max(0.0, min(1.0, self._flow_ring_determinate))
                    canvas.itemconfigure(self._flow_ring_arc, start=90, extent=extent)
                else:
                    self._flow_ring_angle = (self._flow_ring_angle - 12.0) % 360.0
                    canvas.itemconfigure(self._flow_ring_arc, start=self._flow_ring_angle, extent=140)
            self._flow_anim_id = self.after(65, self._animate_flow_progress)
        except tk.TclError:
            pass

    def _find_stage_index(self, stage: str) -> int:
        clean = (stage or "").strip()
        base = clean.split(" (")[0].strip()
        plan = getattr(self, "_flow_stage_plan", [])
        for i, item in enumerate(plan):
            if base == item or clean.startswith(item) or base.startswith(item):
                return i
        return getattr(self, "_flow_stage_index", 0)

    def _poll_flow_queue(self) -> None:
        if self._closing:
            return
        run_queue = self._flow_queue
        if run_queue is None or not self._flow_busy:
            return
        terminal: tuple[str, object] | None = None
        try:
            while True:
                kind, payload = run_queue.get_nowait()
                if kind == "progress":
                    stage, done, total, detail = payload
                    self._apply_flow_progress(stage, done, total, detail)
                elif kind in ("done", "cancelled", "error"):
                    terminal = (kind, payload)
                    break
                elif kind == "stage":
                    self._apply_flow_progress(str(payload), 0, 0, "")
                elif kind == "warning":
                    text = str(payload)
                    if text:
                        self._flow_progress_warnings.append(text)
                        try:
                            self._flow_progress_warning_var.set("Warning: " + " | ".join(self._flow_progress_warnings[:3]))
                            if not self._flow_progress_warning_label.winfo_ismapped():
                                self._flow_progress_warning_label.pack(fill="x", pady=(2, 0), side="bottom")
                        except tk.TclError:
                            pass
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if terminal is not None:
            if terminal[0] == "error":
                # Show the failed stage on the progress screen for a moment before
                # the result screen replaces it. This is presentation only; the
                # failure has already happened and no progress is fabricated.
                self._flow_stage_failed = True
                self._flow_cancellable = False
                self._render_progress_stages()
                try:
                    self._flow_progress_title_var.set("Operation failed")
                    self._flow_progress_stage_var.set("Operation failed")
                    self._flow_progress_detail_var.set(str(terminal[1]))
                    self._flow_progress_bar.stop()
                except tk.TclError:
                    pass
                if self._flow_anim_id is not None:
                    try:
                        self.after_cancel(self._flow_anim_id)
                    except tk.TclError:
                        pass
                    self._flow_anim_id = None
                self._enable_button(self._flow_cancel_btn, False, "secondary")
                try:
                    self.after(900, lambda payload=terminal[1]: self._finish_flow_terminal("error", payload))
                except tk.TclError:
                    self._finish_flow_terminal("error", terminal[1])
                return
            self._finish_flow_terminal(terminal[0], terminal[1])
            return
        try:
            self.after(40, self._poll_flow_queue)
        except tk.TclError:
            pass

    def _finish_flow_terminal(self, kind: str, payload) -> None:
        if self._closing:
            return
        self._flow_busy = False
        self._flow_cancellable = False
        try:
            self._flow_progress_bar.stop()
        except tk.TclError:
            pass
        if self._flow_anim_id is not None:
            try:
                self.after_cancel(self._flow_anim_id)
            except tk.TclError:
                pass
            self._flow_anim_id = None
        callback = self._flow_done_callback
        self._flow_done_callback = None
        self._flow_queue = None
        self._flow_cancel_event = None
        self._enable_button(self._flow_cancel_btn, False, "secondary")
        if callback is not None:
            callback(kind, payload)

    def _apply_flow_progress(self, stage: str, done: int, total: int, detail: str) -> None:
        try:
            stage_text = stage or ""
            self._flow_progress_stage_var.set(stage_text)
            if stage_text:
                history = getattr(self, "_flow_stage_history", [])
                if not history or history[-1] != stage_text:
                    history.append(stage_text)
                self._flow_stage_history = history
                idx = self._find_stage_index(stage_text)
                if idx >= self._flow_stage_index:
                    self._flow_stage_index = idx
            if total > 0:
                ratio = max(0.0, min(1.0, done / float(total)))
                self._flow_progress_bar.stop()
                self._flow_progress_bar.configure(mode="determinate", maximum=max(1, total))
                self._flow_progress_bar["value"] = min(done, total)
                self._flow_percent_var.set(f"{int(round(ratio * 100))}%")
                self._flow_ring_determinate = ratio
                self._flow_progress_detail_var.set(f"{done} of {total} file(s) processed — measured from real file progress.")
            elif detail:
                self._flow_progress_detail_var.set(detail)
            self._render_progress_stages()
        except tk.TclError:
            pass

    def _on_flow_cancel(self) -> None:
        if not self._flow_busy or not self._flow_cancellable or self._flow_cancel_event is None:
            return
        self._flow_cancel_event.set()
        try:
            self._flow_cancel_btn.configure(text="Stopping safely...")
            self._flow_progress_stage_var.set("Cancelling safely...")
            self._enable_button(self._flow_cancel_btn, False, "secondary")
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ cleaner job
    def _run_cleaner_flow(self, game_id: str) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        game = _GAMES_BY_ID[game_id]
        confirm_real_host = bool(self.cleaner.isolated is False)
        if not self.cleaner.isolated:
            proceed = messagebox.askyesno(
                "Run Cleaner?",
                f"Cleaner will scan approved {game['name']} locations, create a backup, then remove matching temporary files and logs.\n\n"
                "Saves, settings and game binaries stay untouched. You can restore the backup from Backups.\n\nContinue?",
                parent=self,
                icon="warning",
            )
            if not proceed:
                return

        def worker(cancel_event: threading.Event, run_queue: queue.Queue):
            run_queue.put(("stage", _CLEANER_STAGES[0]))
            plan = self.cleaner.scan(cancel_event=cancel_event)
            for warning in getattr(plan, "warnings", ()) or ():
                run_queue.put(("warning", warning))
            candidates = plan.candidates_for([game["group"]])
            file_total, file_bytes = plan.totals(candidates)
            if cancel_event.is_set():
                raise CleanerCancelled("Cleanup was cancelled before any file was changed. No files were moved.")
            if file_total == 0:
                return {"scan": plan, "result": None}
            run_queue.put(("stage", _CLEANER_STAGES[1]))
            # Check free space before any move. The backup stores at least the
            # scanned bytes; keep a safety margin for manifests and rollback.
            try:
                import shutil as _shutil

                data_dir = getattr(self.cleaner, "data_dir", None)
                if data_dir is not None:
                    free = _shutil.disk_usage(str(data_dir)).free
                    needed = int(file_bytes) * 2 + 16 * 1024 * 1024
                    if free < needed:
                        raise RuntimeError(
                            "Not enough free disk space to create a verified backup. "
                            f"Needed about {format_bytes(needed)}, free space is {format_bytes(free)}. No files were changed."
                        )
            except OSError:
                pass
            run_queue.put(("stage", _CLEANER_STAGES[2]))

            def on_progress(stage_name: str, done: int, total: int) -> None:
                if stage_name == "cleaning":
                    run_queue.put(("progress", (_CLEANER_STAGES[2], done, total, "")))

            result = self.cleaner.clean(
                plan,
                [game["group"]],
                progress=on_progress,
                confirm_real_host=confirm_real_host,
                cancel_event=cancel_event,
            )
            return {"scan": plan, "result": result}

        self._begin_progress(
            game["id"],
            "Cleaner",
            _CLEANER_STAGES[0],
            worker,
            self._cleaner_flow_done,
            cancellable=True,
            header_title="Cleaner",
            progress_title="Cleaning approved files...",
            icon="broom",
            stages=list(_CLEANER_STAGES),
        )

    def _cleaner_flow_done(self, kind: str, payload) -> None:
        game = _GAMES_BY_ID.get(self._flow_game_id, GAMES[0])
        elapsed_ms = (time.perf_counter() - self._flow_started) * 1000.0
        if kind != "done":
            message = str(payload)
            cancelled = kind == "cancelled"
            data = {
                "game_id": game["id"],
                "game_name": game["name"],
                "operation": "Cleaner",
                "status": "Cancelled" if cancelled else "Failed",
                "duration_ms": elapsed_ms,
                "fields": [("Status", "Cancelled" if cancelled else "Failed"), ("Errors", "0" if cancelled else "1"), ("Details", message)],
                "warnings": [],
                "errors": [] if cancelled else [message],
                "details": [message],
                "identity": False,
                "backup_id": None,
                "return_page": "game",
            }
            self._refresh_cleaner_backups()
            if getattr(self, "current_page", None) == "diagnostics":
                self._render_diagnostics()
            self._show_result(data)
            return
        scan = payload["scan"]
        result = payload["result"]
        warnings = list(getattr(scan, "warnings", ()) or ())
        errors = list(getattr(result, "errors", ()) or ()) if result is not None else []
        skipped = list(getattr(result, "skipped", ()) or ()) if result is not None else []
        files = int(result.file_count) if result is not None else 0
        removed_bytes = int(result.removed_bytes) if result is not None else 0
        duration_ms = float(result.duration_ms) if result is not None else float(getattr(scan, "duration_ms", elapsed_ms))
        backup_id = result.backup_id if result is not None else None
        if errors and files:
            status = "Completed with errors"
        elif errors:
            status = "Failed"
        elif files == 0:
            status = "Nothing to clean"
        elif warnings:
            status = "Completed with warnings"
        else:
            status = "Completed"
        if backup_id:
            backup_text = f"Created — SHA-256 checksums recorded. Restore from Backups. ID {backup_id}"
        elif files == 0:
            backup_text = "Not needed — no approved files matched."
        else:
            backup_text = "Not created — no file was removed."
        fields = [
            ("Status", status),
            ("Files processed", str(files)),
            ("Space recovered", format_bytes(removed_bytes)),
            ("Verified changes", f"{files} approved file(s) removed; backup checksums recorded") if files else "No approved files changed",
            ("Backup", backup_text),
            ("Skipped items", str(len(skipped))),
            ("Restart Required", "No"),
            ("Duration", f"{duration_ms:.0f} ms"),
        ]
        if errors:
            fields.insert(5, ("Errors", f"{len(errors)} — {errors[0]}"))
        details = [
            f"Game: {game['name']}",
            "Operation: Cleaner",
            f"Status: {status}",
            f"Duration: {duration_ms:.0f} ms",
            f"Files processed: {files}",
            f"Space recovered: {format_bytes(removed_bytes)}",
            f"Backup: {backup_text}",
            f"Skipped items: {len(skipped)}",
            "Restart required: No",
        ]
        if self._flow_stage_history:
            details.extend(["", "Stages:"] + [f"- {item}" for item in self._flow_stage_history])
        if warnings:
            details.extend(["", "Warnings:"] + [f"- {item}" for item in warnings])
        if errors:
            details.extend(["", "Errors:"] + [f"- {item}" for item in errors])
        if skipped:
            details.extend(["", "Skipped:"] + [f"- {item}" for item in skipped[:30]])
        data = {
            "game_id": game["id"],
            "game_name": game["name"],
            "operation": "Cleaner",
            "status": status,
            "duration_ms": elapsed_ms,
            "fields": fields,
            "warnings": warnings,
            "errors": errors,
            "skipped": skipped,
            "details": details,
            "identity": False,
            "backup_id": backup_id,
            "return_page": "game",
        }
        self._refresh_cleaner_backups()
        if getattr(self, "current_page", None) == "diagnostics":
            self._render_diagnostics()
        self._show_result(data)

    # ------------------------------------------------------------------ result screen
    def _build_result_page(self) -> None:
        from .app import S

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["result"] = page
        self._result_header = tk.Frame(page, bg=T.BG)
        self._result_header.pack(fill="x", padx=S(24), pady=(S(10), S(2)))
        self._result_body = tk.Frame(page, bg=T.BG)
        self._result_body.pack(fill="both", expand=True, padx=S(24), pady=(0, S(8)))

    def _show_result(self, data: dict) -> None:
        self._flow_result = data
        self._render_result()
        self._show_page("result")

    def _render_result(self) -> None:
        from .app import S

        data = self._flow_result
        if data is None:
            return
        for child in self._result_header.winfo_children():
            child.destroy()
        for child in self._result_body.winfo_children():
            child.destroy()
        game_id = str(data.get("game_id", ""))
        game = _GAMES_BY_ID.get(game_id, {"title": str(data.get("game_name", "")).upper()})
        short_op = str(data.get("operation", "Result"))
        if short_op.startswith("Identity Sandbox — "):
            if "Persistent" in short_op:
                short_op = "Persistent Identity (simulation)"
            elif "Temporary" in short_op:
                short_op = "Temporary Identity (simulation)"
            elif "Restore" in short_op:
                short_op = "Restore profile backup"
            else:
                short_op = short_op.replace("Identity Sandbox — ", "Identity — ")
        if game_id in _GAMES_BY_ID:
            self._logo_widget(self._result_header, game_id, T.BG).pack(side="left", padx=(0, S(8)))
            header_text = short_op
        else:
            icon_widget(self._result_header, "slashes", S(16), T.PURPLE_BRIGHT, T.BG).pack(side="left", padx=(0, S(8)))
            header_text = f"{game['title']} — {short_op}"
        self._lbl(self._result_header, header_text, 12, "bold", bg=T.BG, anchor="w").pack(side="left")

        status = str(data.get("status", "Completed"))
        succeeded = status == "Completed" or status == "Nothing to clean"
        errors = list(data.get("errors", []) or [])
        skipped = list(data.get("skipped", []) or [])
        operation_text = str(data.get("operation", ""))
        is_restore = "Restore" in operation_text

        if status == "Completed":
            if is_restore and data.get("identity"):
                title = "Profile backup restored"
                subtitle = "The simulated profile was restored to the app library. No hardware or VM changes were made."
            elif is_restore:
                title = "Backup restored"
                subtitle = "The backup was verified and its files were restored. No restart is required."
            else:
                title = "Cleanup completed"
                subtitle = "Approved temporary files were backed up and removed. No restart is required."
            icon_name, icon_color, ring_color = "check", T.GREEN_BRIGHT, T.GREEN_BRIGHT
        elif status == "Nothing to clean":
            title = "Nothing to clean"
            subtitle = "No approved temporary files matched. Nothing was changed."
            icon_name, icon_color, ring_color = "check", T.GREEN_BRIGHT, T.GREEN_BRIGHT
        elif status == "Completed with warnings":
            title = "Completed with warnings"
            subtitle = "The operation finished, but some items need review. Open View Details for the list."
            icon_name, icon_color, ring_color = "warning", T.AMBER_BRIGHT, T.AMBER_BRIGHT
        elif status == "Completed with errors":
            title = "Restore completed with errors" if is_restore else "Completed with errors"
            subtitle = "Some items need review. Existing files were not overwritten. Open View Details for the errors and skipped items."
            icon_name, icon_color, ring_color = "warning", T.AMBER_BRIGHT, T.AMBER_BRIGHT
        elif status == "Cancelled":
            title = "Operation cancelled"
            if is_restore:
                subtitle = "Restore stopped early: already restored files stay in place, and unrestored files stay in the backup. Open View Details for details."
            elif data.get("identity"):
                subtitle = "The simulation step did not finish. No profile changes were saved. Open View Details for the message."
            else:
                subtitle = "No partial changes were kept from this cancelled operation. Open View Details for the message."
            icon_name, icon_color, ring_color = "x", T.AMBER_BRIGHT, T.AMBER_BRIGHT
        elif status == "Simulated only":
            persistent = bool(data.get("persistent"))
            title = "Persistent simulated profile saved" if persistent else "Temporary simulated profile active"
            subtitle = (
                "A simulated identity record was saved in this app's library. It is not applied to hardware, Windows, games or a VM."
                if persistent
                else "A simulated identity record is active in this app session only. It is not applied to hardware, Windows, games or a VM."
            )
            icon_name, icon_color, ring_color = "fingerprint", T.PURPLE_BRIGHT, T.PURPLE_BRIGHT
        else:
            title = "Operation failed"
            subtitle = "The operation did not finish. Nothing was applied. Open View Details for the error."
            icon_name, icon_color, ring_color = "x", T.RED_BRIGHT, T.RED_BRIGHT

        inner = tk.Frame(self._result_body, bg=T.BG)
        inner.pack(fill="x", expand=True)

        icon_row = tk.Frame(inner, bg=T.BG)
        icon_row.pack(pady=(S(2), S(2)))
        badge_canvas = tk.Canvas(icon_row, width=S(64), height=S(64), bg=T.BG, highlightthickness=0, bd=0)
        badge_canvas.pack()
        badge_canvas.create_oval(S(2), S(2), S(62), S(62), outline=ring_color, width=max(2, S(2)))
        draw_icon(badge_canvas, icon_name, S(32), S(32), S(38), icon_color, width=max(2.0, S(2.2)))

        self._lbl(inner, title, 16, "bold", bg=T.BG, anchor="center").pack(pady=(S(4), 0))
        self._lbl(
            inner, subtitle, 9, fg=T.MUTED, bg=T.BG, anchor="center", justify="center", wraplength=S(720)
        ).pack(pady=(S(3), S(8)))

        table = RoundedCard(inner, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(7))
        table.pack(fill="x", padx=S(26))
        table_inner = table.body
        fields = list(data.get("fields", []) or [])
        if not fields:
            fields = [("Status", status)]
        for row_index, (label, value) in enumerate(fields):
            row = tk.Frame(table_inner, bg=T.CARD)
            row.pack(fill="x", pady=S(2))
            row.grid_columnconfigure(0, minsize=S(140))
            row.grid_columnconfigure(1, weight=1)
            self._lbl(row, str(label), 9, "bold", fg=T.MUTED, bg=T.CARD, anchor="w").grid(row=0, column=0, sticky="w")
            value_text = str(value)
            value_color = T.TEXT
            if label in ("Status", "Profile Type"):
                if status == "Simulated only":
                    value_color = T.PURPLE_SOFT
                elif succeeded and label == "Status":
                    value_color = T.GREEN_BRIGHT
                elif label == "Status" and status in ("Failed", "Completed with errors"):
                    value_color = T.RED_BRIGHT
                elif label == "Status" and status in ("Cancelled", "Completed with warnings"):
                    value_color = T.AMBER_BRIGHT
            self._lbl(row, value_text, 9, fg=value_color, bg=T.CARD, anchor="w", justify="left", wraplength=S(660)).grid(row=0, column=1, sticky="w")
            if row_index < len(fields) - 1:
                tk.Frame(table_inner, bg=T.BORDER, height=1).pack(fill="x", pady=S(2))

        # Make errors and skipped items visible without opening details.
        if errors or skipped:
            note = RoundedCard(inner, fill=T.SUBTLE_BG, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(10), pady=S(6))
            note.pack(fill="x", padx=S(26), pady=(S(6), 0))
            lines = []
            if errors:
                lines.append(f"Errors ({len(errors)}): " + " | ".join(str(item) for item in errors[:2]))
            if skipped:
                lines.append(f"Skipped ({len(skipped)}): " + " | ".join(str(item) for item in skipped[:2]))
            self._lbl(
                note.body, "\n".join(lines), 8, fg=T.AMBER_BRIGHT if not errors else T.RED_BRIGHT, bg=T.SUBTLE_BG,
                anchor="w", justify="left", wraplength=S(740),
            ).pack(fill="x")

        buttons = tk.Frame(inner, bg=T.BG)
        buttons.pack(fill="x", padx=S(26), pady=(S(10), 0))
        buttons.grid_columnconfigure(0, weight=1, uniform="resbtn")
        buttons.grid_columnconfigure(1, weight=1, uniform="resbtn")
        view_btn = self._button(buttons, "View Details", self._show_result_details, "secondary")
        view_btn.configure(pady=S(7))
        view_btn.grid(row=0, column=0, sticky="ew", padx=(0, S(5)))
        return_page = data.get("return_page", "game")
        if return_page == "backups":
            return_text = "Return to Backups"
            return_cmd = lambda: self._show_page("backups")
        else:
            return_text = "Return to Game"
            return_cmd = lambda gid=data["game_id"]: self._open_game(gid)
        primary = self._button(buttons, return_text, return_cmd, "primary")
        primary.configure(pady=S(7))
        primary.grid(row=0, column=1, sticky="ew", padx=(S(5), 0))
        self._result_return_btn = primary
        self._result_primary_btn = primary
        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    def _on_flow_close_environment(self) -> None:
        try:
            expired = self.service.shutdown_environment()
        except Exception as exc:
            messagebox.showerror("Hardware Identity Sandbox", f"The session could not be ended.\n\n{exc}", parent=self)
            return
        self._toast(f"Session ended. {expired} temporary profile(s) discarded.")
        self.refresh_all()
        if self.current_page == "profiles":
            self._render_profiles()
        if self.current_page == "result" and self._flow_result is not None:
            data = self._flow_result
            if data.get("identity"):
                closed_note = "Session ended — temporary simulated profiles were discarded; persistent profiles stay in the library."
                data["fields"] = [(label, closed_note if label == "Status" else value) for label, value in data.get("fields", [])]
                warning = "The profile session is closed. Activate a profile again to start a new session."
                if warning not in data.get("warnings", []):
                    data.setdefault("warnings", []).append(warning)
                    data.setdefault("details", []).extend(["", warning])
            self._render_result()
        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    def _show_result_details(self) -> None:
        from .app import S, font

        data = self._flow_result
        if data is None:
            return
        win = tk.Toplevel(self)
        win.title(f"Details — {data['operation']}")
        win.configure(bg=T.BG)
        win.geometry(f"{S(660)}x{S(500)}+{self.winfo_rootx() + S(120)}+{self.winfo_rooty() + S(80)}")
        frame = tk.Frame(win, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        frame.pack(fill="both", expand=True, padx=S(12), pady=S(12))
        text = tk.Text(
            frame, wrap="word", font=font(9, family=T.MONO), bg=T.SUBTLE_BG, fg=T.TEXT, relief="flat", bd=0,
            highlightthickness=0, padx=S(12), pady=S(10),
        )
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview, style="Hwis.Vertical.TScrollbar")
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.insert("1.0", "\n".join(data.get("details", [])) or "No further details.")
        text.configure(state=tk.DISABLED)
        self._button(win, "Close", win.destroy, "secondary").pack(pady=(0, S(12)))

    # ------------------------------------------------------------------ management pages
    def _scroll_body(self, parent: tk.Frame, page_key: str) -> tk.Frame:
        """Create a vertically scrollable body; return the inner frame."""
        from .app import S

        outer = tk.Frame(parent, bg=T.BG)
        outer.pack(fill="both", expand=True, padx=S(22), pady=(0, S(4)))
        outer.grid_rowconfigure(0, weight=1)
        outer.grid_columnconfigure(0, weight=1)
        canvas = tk.Canvas(outer, bg=T.BG, highlightthickness=0, bd=0)
        scroll = ttk.Scrollbar(outer, orient="vertical", command=canvas.yview, style="Hwis.Vertical.TScrollbar")
        canvas.configure(yscrollcommand=scroll.set)
        canvas.grid(row=0, column=0, sticky="nsew")
        scroll.grid(row=0, column=1, sticky="ns")
        scroll.grid_remove()
        inner = tk.Frame(canvas, bg=T.BG)
        window = canvas.create_window(0, 0, anchor="nw", window=inner)

        def update_scroll(_event=None):
            try:
                canvas.configure(scrollregion=canvas.bbox("all"))
                if inner.winfo_reqheight() > canvas.winfo_height() + 2:
                    scroll.grid()
                else:
                    scroll.grid_remove()
                    canvas.yview_moveto(0)
            except tk.TclError:
                pass

        inner.bind("<Configure>", update_scroll)

        def on_canvas_configure(event):
            canvas.itemconfigure(window, width=event.width)
            update_scroll()

        canvas.bind("<Configure>", on_canvas_configure)

        def on_wheel(event):
            if event.delta and scroll.winfo_ismapped():
                canvas.yview_scroll(int(-event.delta / 120), "units")

        canvas.bind("<Enter>", lambda _e: canvas.bind_all("<MouseWheel>", on_wheel))
        canvas.bind("<Leave>", lambda _e: canvas.unbind_all("<MouseWheel>"))
        setattr(self, f"_{page_key}_canvas", canvas)
        setattr(self, f"_{page_key}_scrollbar", scroll)
        return inner

    def _manage_header(self, page: tk.Frame, title: str, subtitle: str) -> tk.Frame:
        from .app import S

        head = tk.Frame(page, bg=T.BG)
        head.pack(fill="x", padx=S(22), pady=(S(16), S(8)))
        text_col = tk.Frame(head, bg=T.BG)
        text_col.pack(side="left", fill="x", expand=True)
        self._lbl(text_col, title, 15, "bold", bg=T.BG, anchor="w").pack(anchor="w")
        subtitle_label = self._lbl(
            text_col, subtitle, 9, fg=T.MUTED, bg=T.BG, anchor="w", justify="left", wraplength=S(700),
        )
        subtitle_label.pack(anchor="w", pady=(S(2), 0))
        actions = tk.Frame(head, bg=T.BG)
        actions.pack(side="right", anchor="n", padx=(S(12), 0))
        return actions

    def _build_profiles_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["profiles"] = page
        self._manage_header(
            page,
            "Identity Profiles",
            "Manage your simulated temporary and saved (persistent) identities. App data only — no VM or OS isolation.",
        )
        self._profiles_body = self._scroll_body(page, "profiles")

    def _render_profiles(self) -> None:
        from .app import S

        body = self._profiles_body
        if body is None:
            return
        for child in body.winfo_children():
            child.destroy()
        self._profile_rows = []
        service = self.service
        active = service.current_profile
        env_active = service.environment_active
        saved = list(service.saved_profiles)
        profile_backups = []
        try:
            profile_backups = service.list_profile_backups()
        except Exception:
            profile_backups = []

        # Session banner when a simulated profile is active.
        if env_active and active is not None:
            kind = "Temporary" if active.lifetime is Lifetime.TEMPORARY else "Persistent"
            banner = RoundedCard(
                body, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(12), pady=S(8),
            )
            banner.pack(fill="x", pady=(S(2), S(6)))
            row = tk.Frame(banner.body, bg=T.CARD)
            row.pack(fill="x")
            left = tk.Frame(row, bg=T.CARD)
            left.pack(side="left", fill="x", expand=True)
            self._lbl(left, f"Session active — {kind} simulated profile '{active.name}'", 9, "bold", bg=T.CARD, anchor="w").pack(anchor="w")
            self._lbl(
                left, "Simulation active in this app only. Games and Windows do not see these values.", 8, fg=T.MUTED, bg=T.CARD, anchor="w"
            ).pack(anchor="w", pady=(S(2), 0))
            end_btn = self._button(row, "End session", self._on_flow_close_environment, "secondary")
            end_btn.configure(font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(4))
            end_btn.pack(side="right")

        # Active temporary profile row (not in saved library).
        if env_active and active is not None and active.lifetime is Lifetime.TEMPORARY:
            self._profile_row(body, active, active=True, persistent=False, backups=profile_backups)

        for profile in saved:
            is_active = bool(env_active and active is not None and active.profile_id == profile.profile_id)
            self._profile_row(body, profile, active=is_active, persistent=True, backups=profile_backups)

        if not saved and not (env_active and active is not None and active.lifetime is Lifetime.TEMPORARY):
            empty = RoundedCard(
                body, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(16), pady=S(16),
            )
            empty.pack(fill="x", pady=S(6))
            ic = tk.Canvas(empty.body, width=S(40), height=S(40), bg=T.CARD, highlightthickness=0, bd=0)
            draw_icon(ic, "layers", S(20), S(20), S(30), T.PURPLE_BRIGHT)
            ic.pack(pady=(0, S(4)))
            self._lbl(empty.body, "No identity profiles yet", 11, "bold", bg=T.CARD, anchor="center").pack()
            self._lbl(
                empty.body,
                "Select a game, choose Identity Sandbox, then create a temporary or persistent simulated profile. No VM or OS isolation is created.",
                9, fg=T.MUTED, bg=T.CARD, anchor="center", justify="center", wraplength=S(560),
            ).pack(pady=(S(4), S(8)))
            self._button(empty.body, "Choose a game", lambda: self._show_page("home"), "primary").pack()
        self._profiles_status_var.set(
            f"{len(saved)} persistent profile(s) in the library. Profiles are simulated app data; no VM or OS isolation exists."
        )
        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    def _profile_row(self, parent: tk.Frame, profile, *, active: bool, persistent: bool, backups: list) -> None:
        from .app import S

        card = RoundedCard(
            parent, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(12), pady=S(9),
        )
        card.pack(fill="x", pady=S(4))
        row = tk.Frame(card.body, bg=T.CARD)
        row.pack(fill="x")
        row.grid_columnconfigure(1, weight=1)

        ic = tk.Canvas(row, width=S(26), height=S(26), bg=T.CARD, highlightthickness=0, bd=0)
        draw_icon(ic, "slashes", S(13), S(13), S(18), T.PURPLE_BRIGHT)
        ic.grid(row=0, column=0, rowspan=2, padx=(0, S(10)), sticky="w")

        type_suffix = "Persistent" if persistent else "Temporary"
        name_text = f"{profile.name} ({type_suffix})"
        self._lbl(row, name_text, 10, "bold", bg=T.CARD, anchor="w").grid(row=0, column=1, sticky="w")
        meta = (
            f"Created {_local_time(profile.created_at)} · {_identifier_count(profile)} identifiers · "
            f"{'Persistent simulated profile' if persistent else 'Temporary simulated profile'}"
        )
        self._lbl(row, meta, 8, fg=T.MUTED, bg=T.CARD, anchor="w").grid(row=1, column=1, sticky="w", pady=(S(2), 0))

        badge_fg = T.GREEN_BRIGHT if active else T.MUTED
        badge_bg = T.GREEN_BG if active else T.SUBTLE_BG
        badge = self._pill(row, "Active" if active else "Inactive", badge_fg, badge_bg, size=7)
        badge.configure(width=8)
        badge.grid(row=0, column=2, rowspan=2, padx=(S(10), S(10)), sticky="e")

        actions = tk.Frame(row, bg=T.CARD)
        actions.grid(row=0, column=3, rowspan=2, sticky="e")
        buttons: dict[str, tk.Button] = {}
        if persistent:
            latest_backup = next((item for item in backups if item.profile_id == profile.profile_id), None)
            specs = (
                (
                    "open",
                    "Active" if active else "Open",
                    lambda pid=profile.profile_id: self._activate_saved_profile(pid),
                    not active and not self._flow_busy,
                ),
                (
                    "restore",
                    "Restore",
                    lambda bid=(latest_backup.backup_id if latest_backup else None): self._restore_profile_backup(bid),
                    latest_backup is not None and not self._flow_busy,
                ),
                (
                    "remove",
                    "Remove",
                    lambda pid=profile.profile_id, name=profile.name: self._remove_saved_profile(pid, name),
                    not self._flow_busy,
                ),
            )
            for index, (key, text, command, enabled) in enumerate(specs):
                holder, btn = self._action_slot(actions, text, command)
                self._enable_button(btn, enabled, "secondary")
                holder.pack(side="left", padx=(0, S(4)) if index < len(specs) - 1 else 0)
                buttons[key] = btn
            actions.configure(width=S(212), height=max(h.winfo_reqheight() for h in actions.winfo_children()))
            actions.pack_propagate(False)
        else:
            holder, end_btn = self._action_slot(actions, "End session", self._on_flow_close_environment, width=96)
            holder.pack(side="right")
            actions.configure(width=S(212), height=holder.winfo_reqheight())
            actions.pack_propagate(False)
            buttons["end"] = end_btn
        self._profile_rows.append({"profile_id": profile.profile_id, "card": card, "buttons": buttons, "badge": badge, "active": active})

    def _action_btn(self, parent, text: str, command) -> tk.Button:
        from .app import S, font

        return tk.Button(
            parent,
            text=text,
            command=command,
            font=font(8, "bold"),
            bg=T.SUBTLE_BG,
            fg=T.TEXT,
            activebackground=T.PURPLE_BG,
            activeforeground="#FFFFFF",
            disabledforeground=T.DISABLED_FG,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            highlightcolor=T.PURPLE_BRIGHT,
            cursor="hand2",
            padx=S(8),
            pady=S(4),
            takefocus=1,
        )

    def _action_slot(self, parent, text: str, command, *, width: int = 68) -> tuple[tk.Frame, tk.Button]:
        """Action button in a fixed-size slot so controls align across rows."""
        from .app import S

        holder = tk.Frame(parent, bg=T.CARD, width=S(width))
        btn = self._action_btn(holder, text, command)
        btn.configure(padx=0, pady=S(4))
        holder.configure(height=max(S(26), btn.winfo_reqheight()))
        holder.pack_propagate(False)
        btn.pack(fill="both", expand=True)
        return holder, btn

    def _activate_saved_profile(self, profile_id: str) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        profile = next((item for item in self.service.saved_profiles if item.profile_id == profile_id), None)
        if profile is None:
            self._render_profiles()
            return
        if self._selected_game is None:
            installed = [g["id"] for g in GAMES if (self._game_status or {}).get(g["id"], {}).get("installed")]
            self._selected_game = installed[0] if installed else "rust"
        self._show_persistent_warning(lambda pid=profile_id: self._start_persistent_profile(pid))

    def _remove_saved_profile(self, profile_id: str, name: str) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        if not messagebox.askyesno(
            "Remove persistent profile?",
            f"Remove persistent profile '{name}'?\n\nA safety backup is saved first. The profile is removed from the library; backups stay available under Backups.",
            parent=self,
            icon="warning",
        ):
            return
        try:
            self.service.delete_saved(profile_id)
        except Exception as exc:
            messagebox.showerror("Hardware Identity Sandbox", f"The profile could not be removed.\n\n{exc}", parent=self)
            return
        self._toast(f"Removed persistent profile '{name}'. A safety backup was kept.")
        self.refresh_all()
        self._show_page("profiles")

    def _restore_profile_backup(self, backup_id: str | None) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        if not backup_id:
            self._toast("No backup exists for this profile yet.")
            return
        backup = next((item for item in self.service.list_profile_backups() if item.backup_id == backup_id), None)
        name = backup.profile_name if backup is not None else backup_id
        if not messagebox.askyesno(
            "Restore profile backup?",
            f"Restore the saved profile '{name}' from this backup?\n\nCurrent saved profile data for '{name}' is replaced. A backup of the current data is kept. This does not affect your physical hardware or start a VM.",
            parent=self,
            icon="warning",
        ):
            return
        game_id = self._selected_game or "rust"
        game = _GAMES_BY_ID.get(game_id, GAMES[0])

        def worker(_event: threading.Event, run_queue: queue.Queue):
            run_queue.put(("stage", "Restoring profile from backup"))
            profile = self.service.restore_profile_backup(backup_id)
            run_queue.put(("stage", "Preparing result"))
            return profile

        self._begin_progress(
            game["id"],
            "Identity Sandbox — Restore profile backup",
            "Restoring profile from backup",
            worker,
            self._profile_restore_done,
            cancellable=False,
            header_title="Restore profile backup",
            progress_title="Restoring simulated profile backup...",
            icon="restore",
            stages=["Restoring profile from backup", "Preparing result"],
        )

    def _profile_restore_done(self, kind: str, payload) -> None:
        game = _GAMES_BY_ID.get(self._flow_game_id, GAMES[0])
        if kind != "done":
            data = {
                "game_id": game["id"],
                "game_name": game["name"],
                "operation": "Restore profile backup",
                "status": "Failed",
                "fields": [("Status", "Failed"), ("Error", str(payload)), ("Backup", "Not restored; see Backups page for current state."), ("Restart Required", "No")],
                "warnings": [],
                "errors": [str(payload)],
                "details": ["Restore failed.", str(payload), "No hardware or VM changes were made."],
                "identity": True,
                "backup_id": None,
                "return_page": "backups",
            }
            self._show_result(data)
            return
        profile = payload
        fields = [
            ("Status", "Completed"),
            ("Restored profile", profile.name),
            ("Profile Type", "Persistent simulated profile"),
            ("Backup", "Restored; consumed backup removed. A safety backup of any replaced profile stays under Backups."),
            ("Scope", "App data only — no hardware, VM or Windows changes."),
            ("Restart Required", "No"),
        ]
        self.refresh_all()
        self._show_result({
            "game_id": game["id"],
            "game_name": game["name"],
            "operation": "Restore profile backup",
            "status": "Completed",
            "fields": fields,
            "warnings": [],
            "errors": [],
            "details": [f"{label}: {value}" for label, value in fields] + ["", "The restored profile is saved in the app library. The consumed backup was removed; a safety backup of any replaced profile stays under Backups. Simulation data only."],
            "identity": True,
            "backup_id": None,
            "return_page": "backups",
        })

    # ------------------------------------------------------------------ backups page
    def _build_backups_page(self) -> None:
        from .app import S

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["backups"] = page
        actions = self._manage_header(
            page,
            "Backups",
            "View, verify and restore backups created by Cleaner and profile safety copies.",
        )
        verify_btn = self._button(actions, "Verify integrity", self._verify_all_backups, "secondary")
        verify_btn.configure(font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(5))
        verify_btn.pack(side="right")
        self._backups_status_label = self._lbl(
            page, "", 8, bg=T.BG, fg=T.MUTED, anchor="w", justify="left", wraplength=S(820), textvariable=self._backups_status_var
        )
        self._backups_status_label.pack(fill="x", padx=S(22), pady=(0, S(6)))
        self._backups_body = self._scroll_body(page, "backups")

    def _collect_backups(self) -> list[dict]:
        items: list[dict] = []
        self._refresh_cleaner_backups()
        for record in getattr(self, "_cleaner_backups", []) or []:
            groups = list(getattr(record, "groups", ()) or ())
            game_label = " / ".join(_GROUP_NAMES.get(group, GROUP_LABELS.get(group, str(group))) for group in groups) or "Cleaner"
            mapped_games = {_GROUP_GAME_IDS[group] for group in groups if group in _GROUP_GAME_IDS}
            size = int(getattr(record, "stored_bytes", 0) or getattr(record, "size_bytes", 0) or 0)
            items.append({
                "kind": "cleaner",
                "id": record.backup_id,
                "game_id": next(iter(mapped_games)) if len(mapped_games) == 1 else None,
                "title": f"{game_label} — Before Cleaner",
                "meta": f"{_local_time(record.created_at)} · {format_bytes(size)} · {record.file_count} file(s)",
                "size": format_bytes(size),
                "created": record.created_at,
                "operation": "Cleaner",
                "groups": groups,
                "record": record,
                "encrypted": bool(getattr(record, "encrypted", False)),
                "encryption": getattr(record, "encryption", "none"),
            })
        try:
            profile_backups = self.service.list_profile_backups()
        except Exception:
            profile_backups = []
        for record in profile_backups:
            items.append({
                "kind": "profile",
                "id": record.backup_id,
                "game_id": None,
                "title": f"{record.profile_name} — Profile backup",
                "meta": f"{_local_time(record.created_at)} · {format_bytes(record.size_bytes)} · Before {record.reason}",
                "size": format_bytes(record.size_bytes),
                "created": record.created_at,
                "operation": "Identity Sandbox",
                "groups": [],
                "record": record,
                "encrypted": False,
                "encryption": "none",
            })
        items.sort(key=lambda item: str(item.get("created") or ""), reverse=True)
        return items

    def _render_backups(self) -> None:
        from .app import S

        body = self._backups_body
        if body is None:
            return
        for child in body.winfo_children():
            child.destroy()
        self._backup_rows = []
        try:
            items = self._collect_backups()
        except Exception as exc:
            self._backups_status_var.set(f"Could not read backups: {exc}")
            items = []
        self._backup_rows = items
        if not self._backups_status_var.get():
            self._backups_status_var.set(
                "Cleaner backups include SHA-256 checksums. Profile backups protect simulated profiles only. No demonstration data is shown."
            )
        if not items:
            empty = RoundedCard(
                body, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(16), pady=S(16),
            )
            empty.pack(fill="x", pady=S(6))
            ic = tk.Canvas(empty.body, width=S(40), height=S(40), bg=T.CARD, highlightthickness=0, bd=0)
            draw_icon(ic, "database", S(20), S(20), S(30), T.PURPLE_BRIGHT)
            ic.pack(pady=(0, S(4)))
            self._lbl(empty.body, "No backups yet", 11, "bold", bg=T.CARD, anchor="center").pack()
            self._lbl(
                empty.body,
                "Cleaner creates a verified backup before it removes any approved file. Profile safety backups are created when a saved profile is edited, restored or removed.",
                9, fg=T.MUTED, bg=T.CARD, anchor="center", justify="center", wraplength=S(560),
            ).pack(pady=(S(4), 0))
        for index, item in enumerate(items):
            row_card = RoundedCard(
                body, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(12), pady=S(9),
            )
            row_card.pack(fill="x", pady=S(4))
            row = tk.Frame(row_card.body, bg=T.CARD)
            row.pack(fill="x")
            row.grid_columnconfigure(1, weight=1)
            icon_col = tk.Frame(row, bg=T.CARD, width=S(96), height=S(26))
            icon_col.grid(row=0, column=0, rowspan=2, padx=(0, S(8)), sticky="w")
            icon_col.pack_propagate(False)
            logo = self._art_image(item["game_id"], "logo") if item.get("game_id") else None
            if logo is not None:
                logo_label = tk.Label(icon_col, image=logo, bg=T.CARD, bd=0, highlightthickness=0)
                logo_label.image = logo  # type: ignore[attr-defined]
                logo_label.pack(side="left", expand=True)
            else:
                ic = tk.Canvas(icon_col, width=S(26), height=S(26), bg=T.CARD, highlightthickness=0, bd=0)
                draw_icon(ic, "layers", S(13), S(13), S(18), T.PURPLE_BRIGHT)
                ic.pack(side="left")
            self._lbl(row, item["title"], 10, "bold", bg=T.CARD, anchor="w").grid(row=0, column=1, sticky="w")
            self._lbl(row, item["meta"], 8, fg=T.MUTED, bg=T.CARD, anchor="w").grid(row=1, column=1, sticky="w", pady=(S(2), 0))
            op_pill = self._pill(
                row, item["operation"], T.PURPLE_SOFT if item["kind"] == "profile" else T.GREEN_BRIGHT,
                T.PURPLE_BG if item["kind"] == "profile" else T.GREEN_BG, size=7,
            )
            op_pill.grid(row=0, column=2, rowspan=2, padx=(S(8), S(10)), sticky="e")
            actions = tk.Frame(row, bg=T.CARD)
            actions.grid(row=0, column=3, rowspan=2, sticky="e")
            restore_holder, restore_btn = self._action_slot(
                actions, "Restore", lambda kind=item["kind"], bid=item["id"]: self._restore_backup(kind, bid),
            )
            restore_holder.pack(side="left", padx=(0, S(4)))
            delete_holder, delete_btn = self._action_slot(
                actions, "Delete",
                lambda kind=item["kind"], bid=item["id"], title=item["title"]: self._delete_backup(kind, bid, title),
            )
            delete_holder.pack(side="left")
            actions.configure(width=S(140), height=max(h.winfo_reqheight() for h in actions.winfo_children()))
            actions.pack_propagate(False)
            self._backup_rows[index]["buttons"] = {"restore": restore_btn, "delete": delete_btn}  # type: ignore[index]
        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    def _verify_all_backups(self) -> None:
        parts: list[str] = []
        issues: list[str] = []
        failed = 0
        try:
            cleaner_report = self.cleaner.verify_backups()
            parts.append(f"Cleaner: {cleaner_report.verified} verified, {cleaner_report.failed} failed")
            issues.extend(str(item) for item in getattr(cleaner_report, "issues", ()) or ())
            failed += int(getattr(cleaner_report, "failed", 0) or 0)
        except Exception as exc:
            failed += 1
            issues.append(f"Cleaner verification failed: {exc}")
        try:
            profile_report = self.service.verify_profile_backups()
            parts.append(f"Profiles: {profile_report.verified} verified, {profile_report.failed} failed")
            issues.extend(str(item) for item in getattr(profile_report, "issues", ()) or ())
            failed += int(getattr(profile_report, "failed", 0) or 0)
        except Exception as exc:
            failed += 1
            issues.append(f"Profile verification failed: {exc}")
        if issues:
            summary = "Integrity check: " + "; ".join(parts) + ". Issues: " + " | ".join(issues[:3])
            self._backups_status_var.set(summary)
            if self._backups_status_label is not None:
                self._backups_status_label.configure(fg=T.RED_BRIGHT if failed else T.AMBER_BRIGHT)
            messagebox.showwarning("Backup integrity check", summary, parent=self)
        else:
            summary = "Integrity check passed — " + "; ".join(parts) + ". Every backup matches its recorded SHA-256 checksum."
            self._backups_status_var.set(summary)
            if self._backups_status_label is not None:
                self._backups_status_label.configure(fg=T.GREEN_BRIGHT)
            self._toast(summary)

    def _restore_backup(self, kind: str, backup_id: str) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        if kind == "profile":
            self._restore_profile_backup(backup_id)
            return
        record = next((item for item in getattr(self, "_cleaner_backups", []) if item.backup_id == backup_id), None)
        if record is None:
            messagebox.showerror("Restore backup", "The selected backup is no longer available. Refresh the list and try again.", parent=self)
            return
        if not messagebox.askyesno(
            "Restore Cleaner backup?",
            "Restore this backup?\n\nFiles are restored only if the original path is free; existing files are never overwritten. You can stop the restore safely with Cancel safely.",
            parent=self,
            icon="warning",
        ):
            return
        passphrase = None
        if getattr(record, "encryption", "none") == "passphrase":
            proceed, passphrase = self._ask_backup_passphrase("restore", parent=self)
            if not proceed:
                self._toast("Restore cancelled. No files were changed.")
                return
        groups = list(getattr(record, "groups", ()) or ())
        game_id = "rust" if GROUP_RUST in groups else ("robrun" if GROUP_ROBRUN in groups else (self._selected_game or "rust"))
        game = _GAMES_BY_ID.get(game_id, GAMES[0])
        self._restore_backup_context = {"id": backup_id, "kind": "cleaner", "title": f"{game['name']} — Before Cleaner"}

        def worker(cancel_event: threading.Event, run_queue: queue.Queue):
            run_queue.put(("stage", "Restoring backup files"))
            result = self.cleaner.restore_backup(backup_id, cancel_event=cancel_event, passphrase=passphrase)
            run_queue.put(("stage", "Preparing result"))
            return result

        self._begin_progress(
            game["id"],
            "Cleaner — Restore backup",
            "Restoring backup files",
            worker,
            self._backup_restore_done,
            cancellable=True,
            header_title="Restore backup",
            progress_title="Restoring backup files...",
            icon="restore",
            stages=["Restoring backup files", "Preparing result"],
        )

    def _ask_backup_passphrase(self, action: str, parent=None) -> tuple[bool, str | None]:
        from tkinter import simpledialog

        phrase = simpledialog.askstring(
            "Hardware Identity Sandbox",
            f"Enter the backup passphrase to {action} this passphrase-protected backup:",
            show="*",
            parent=parent or self,
        )
        if phrase is None:
            return False, None
        return True, phrase or None

    def _backup_restore_done(self, kind: str, payload) -> None:
        game = _GAMES_BY_ID.get(self._flow_game_id, GAMES[0])
        context = getattr(self, "_restore_backup_context", {"id": None, "title": "Cleaner backup"})
        if kind != "done":
            message = str(payload)
            cancelled = kind == "cancelled"
            data = {
                "game_id": game["id"],
                "game_name": game["name"],
                "operation": "Restore backup",
                "status": "Cancelled" if cancelled else "Failed",
                "fields": [("Status", "Cancelled" if cancelled else "Failed"), ("Backup", str(context.get("title", "Cleaner backup"))), ("Details", message), ("Restart Required", "No")],
                "warnings": [],
                "errors": [] if cancelled else [message],
                "details": [message, "Unrestored files stay in the backup."],
                "identity": False,
                "backup_id": context.get("id"),
                "return_page": "backups",
            }
            self.refresh_all()
            self._show_result(data)
            return
        result = payload
        errors = list(getattr(result, "errors", ()) or ())
        conflicts = list(getattr(result, "conflicts", ()) or ())
        restored_files = int(getattr(result, "restored_files", 0) or 0)
        restored_bytes = int(getattr(result, "restored_bytes", 0) or 0)
        remaining = int(getattr(result, "remaining_files", 0) or 0)
        if getattr(result, "cancelled", False):
            status = "Cancelled"
        elif errors or conflicts:
            status = "Completed with errors" if restored_files else "Failed"
        else:
            status = "Completed"
        backup_state = f"{remaining} file(s) still in backup" if remaining else "Fully restored; empty backup entry removed"
        fields = [
            ("Status", status),
            ("Backup restored", str(context.get("title", "Cleaner backup"))),
            ("Files restored", str(restored_files)),
            ("Space restored", format_bytes(restored_bytes)),
            ("Remaining files", str(remaining)),
            ("Backup", backup_state),
            ("Restart Required", "No"),
        ]
        details = [f"Game: {game['name']}", "Operation: Restore backup", f"Status: {status}"]
        details.extend(f"{label}: {value}" for label, value in fields[1:])
        if getattr(result, "message", ""):
            details.extend(["", str(result.message)])
        if conflicts:
            details.extend(["", "Conflicts (existing files were not overwritten):"] + [f"- {item}" for item in conflicts])
        if errors:
            details.extend(["", "Errors:"] + [f"- {item}" for item in errors])
        details.extend(["", f"Backup: {backup_state}."])
        warnings = list(conflicts)
        data = {
            "game_id": game["id"],
            "game_name": game["name"],
            "operation": "Restore backup",
            "status": status,
            "fields": fields,
            "warnings": warnings,
            "errors": errors + conflicts,
            "details": details,
            "identity": False,
            "backup_id": context.get("id"),
            "return_page": "backups",
        }
        self.refresh_all()
        self._show_result(data)

    def _delete_backup(self, kind: str, backup_id: str, title: str) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        if not messagebox.askyesno(
            "Delete backup?",
            f"Permanently delete '{title}'?\n\nThis cannot be undone. Restored files and saved profiles are not changed.",
            parent=self,
            icon="warning",
        ):
            return
        try:
            if kind == "profile":
                deleted = self.service.delete_profile_backup(backup_id)
            else:
                deleted = self.cleaner.delete_backup(backup_id)
        except Exception as exc:
            messagebox.showerror("Delete backup", f"The backup could not be deleted.\n\n{exc}", parent=self)
            return
        if deleted:
            self._toast("Backup deleted.")
        else:
            self._toast("The backup was already removed.")
        self._backups_status_var.set("")
        if self._backups_status_label is not None:
            self._backups_status_label.configure(fg=T.MUTED)
        self.refresh_all()
        self._render_backups()

    # ------------------------------------------------------------------ settings page
    def _build_settings_page(self) -> None:
        from .app import S

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["settings"] = page
        self._manage_header(page, "Settings", "Session, folders, backups and advanced tools. All identity features are simulation-only.")
        self._settings_body = self._scroll_body(page, "settings")
        body = self._settings_body

        # Session card with env controls used by legacy callbacks.
        session_card = RoundedCard(
            body, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(10),
        )
        session_card.pack(fill="x", pady=S(5))
        self._lbl(session_card.body, "App session", 10, "bold", bg=T.CARD, anchor="w").pack(fill="x")
        self._lbl(
            session_card.body,
            "A session stores temporary simulated profiles. Ending it discards temporary profiles and keeps saved ones. No VM or isolated OS is started.",
            8, fg=T.MUTED, bg=T.CARD, anchor="w", justify="left", wraplength=S(720),
        ).pack(fill="x", pady=(S(2), S(6)))
        env_row = tk.Frame(session_card.body, bg=T.CARD)
        env_row.pack(fill="x")
        self.env_dot = tk.Label(env_row, text="●", font=("Segoe UI", 9), bg=T.CARD, fg=T.GREEN_BRIGHT)
        self.env_dot.pack(side="left", padx=(0, S(6)))
        status_col = tk.Frame(env_row, bg=T.CARD)
        status_col.pack(side="left", fill="x", expand=True)
        self._lbl(status_col, "", 9, "bold", bg=T.CARD, anchor="w", textvariable=self.env_status_var).pack(anchor="w")
        self._lbl(status_col, "", 8, fg=T.MUTED, bg=T.CARD, anchor="w", textvariable=self.env_session_var).pack(anchor="w")
        self._lbl(status_col, "", 8, fg=T.MUTED, bg=T.CARD, anchor="w", justify="left", textvariable=self.env_hint_var).pack(anchor="w")
        self.env_buttons = tk.Frame(env_row, bg=T.CARD)
        self.env_buttons.pack(side="right")
        self.env_start_btn = self._button(self.env_buttons, "Start session", self._on_start_env, "primary")
        self.env_start_btn.configure(font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(5))
        self.env_restart_btn = self._button(self.env_buttons, "Restart", self._on_restart_env, "secondary")
        self.env_restart_btn.configure(font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(5))
        self.env_shutdown_btn = self._button(self.env_buttons, "Shut down", self._on_shutdown_env, "secondary")
        self.env_shutdown_btn.configure(font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(5))

        # Folders and backups card.
        tool_card = RoundedCard(
            body, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(10),
        )
        tool_card.pack(fill="x", pady=S(5))
        self._lbl(tool_card.body, "Folders and backups", 10, "bold", bg=T.CARD, anchor="w").pack(fill="x")
        self._lbl(
            tool_card.body,
            "Installation detection is read-only. Add custom folders if a game is installed elsewhere. Backup limits, encryption and verification apply to new and existing backups.",
            8, fg=T.MUTED, bg=T.CARD, anchor="w", justify="left", wraplength=S(720),
        ).pack(fill="x", pady=(S(2), S(6)))
        tool_row = tk.Frame(tool_card.body, bg=T.CARD)
        tool_row.pack(fill="x")
        for text, cmd in (
            ("Folders...", self._open_custom_paths),
            ("Backup settings...", self._open_backup_manager),
            ("Backups page", lambda: self._show_page("backups")),
        ):
            btn = self._button(tool_row, text, cmd, "secondary")
            btn.configure(font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(5))
            btn.pack(side="left", padx=(0, S(6)))
        self._button(tool_row, "Recheck installations", lambda: self._refresh_game_status_after_folders(), "secondary").configure(
            font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(5)
        )
        tool_row.winfo_children()[-1].pack(side="left")

        # Advanced tools card.
        adv_card = RoundedCard(
            body, fill=T.CARD, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(10),
        )
        adv_card.pack(fill="x", pady=S(5))
        self._lbl(adv_card.body, "Advanced tools", 10, "bold", bg=T.CARD, anchor="w").pack(fill="x")
        self._lbl(
            adv_card.body,
            "Detailed pages for simulated values, Cleaner, saved profiles, compatibility checks and diagnostics. Identity features stay simulation-only; Hyper-V export is unverified.",
            8, fg=T.MUTED, bg=T.CARD, anchor="w", justify="left", wraplength=S(720),
        ).pack(fill="x", pady=(S(2), S(6)))
        adv_row = tk.Frame(adv_card.body, bg=T.CARD)
        adv_row.pack(fill="x")
        for text, key in (
            ("Workspace", "workspace"),
            ("Cleaner", "cleaner"),
            ("Saved profiles", "saved"),
            ("Compatibility", "compatibility"),
            ("Diagnostics", "diagnostics"),
        ):
            btn = self._button(adv_row, text, lambda k=key: self._show_page(k), "secondary")
            btn.configure(font=("Segoe UI", 8, "bold"), padx=S(10), pady=S(5))
            btn.pack(side="left", padx=(0, S(6)), pady=S(2))

        # About card.
        from .. import __version__

        about = RoundedCard(
            body, fill=T.SUBTLE_BG, border=T.BORDER, outer_bg=T.BG, radius=S(10), padx=S(14), pady=S(10),
        )
        about.pack(fill="x", pady=S(5))
        self._lbl(about.body, f"Hardware Identity Sandbox {__version__}", 9, "bold", bg=T.SUBTLE_BG, anchor="w").pack(fill="x")
        self._lbl(
            about.body,
            "Cleaner removes approved temporary files with verified backups. Identity Sandbox stores simulated identity profiles as app data only. No virtual machine, OS isolation or hardware spoofing is provided. Data folder: "
            + str(self.service.data_dir),
            8, fg=T.MUTED, bg=T.SUBTLE_BG, anchor="w", justify="left", wraplength=S(720),
        ).pack(fill="x", pady=(S(2), 0))

    def _render_settings(self) -> None:
        self._render_env_status()
        if getattr(self, "_update_footer", None) is not None:
            self._update_footer()

    # ------------------------------------------------------------------ shared refresh
    def _refresh_flow_views(self) -> None:
        """Update visible flow pages after service state changed."""
        page = getattr(self, "current_page", None)
        try:
            if page == "home":
                self._render_home()
            elif page == "game":
                self._render_game()
            elif page == "identity":
                self._render_identity()
            elif page == "profiles":
                self._render_profiles()
            elif page == "backups":
                self._render_backups()
            elif page == "settings":
                self._render_settings()
        except tk.TclError:
            pass
