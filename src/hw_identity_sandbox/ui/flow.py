"""Game-first interface for Hardware Identity Sandbox.

The flow is: game selection -> game functions -> progress -> result.
Identity Sandbox and Cleaner stay independent. Persistent profiles need an
explicit risk acknowledgement before activation.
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
    GROUP_ROBRUN,
    GROUP_RUST,
    CleanerCancelled,
    format_bytes,
)
from ..models import Lifetime, parse_utc
from . import theme as T

GAMES = (
    {
        "id": "rust",
        "group": GROUP_RUST,
        "name": "Rust",
        "subtitle": "Steam survival game",
        "art": "rust.png",
        "categories": "Rust logs (output_log*.txt), downloaded temp media, Rust temp/cache files and Rust crash dumps.",
    },
    {
        "id": "robrun",
        "group": GROUP_ROBRUN,
        "name": "Robrun (ROB RUN)",
        "subtitle": "ROB RUN",
        "art": "robrun.png",
        "categories": "ROB RUN player logs in LocalLow\\Kefir\\ROB RUN, Robrun cache files, temp files and crash dumps.",
    },
)

_GAMES_BY_ID = {game["id"]: game for game in GAMES}

_ACK_TEXT = "I understand the risks and limitations associated with persistent identity profiles."

_WARNING_BODY = (
    "A temporary profile is a simulated identity record for this app session only. It is discarded when "
    "you end the session or close the app. A persistent profile is saved in this app's library on this PC "
    "and stays until you remove it.\n\n"
    "This app does not create a virtual machine or an isolated operating system. It stores simulated "
    "identifiers and never changes your physical hardware or Windows identity. If you export a profile and "
    "apply it to a separate Hyper-V VM on a suitable host, read these limits:\n"
    "- Some software may not work in a virtualised environment or may detect it. Compatibility is not guaranteed.\n"
    "- Licensing and activation checks may fail or may treat a virtual machine as a new device.\n"
    "- Sign-in and authentication services may block or challenge an unfamiliar device.\n"
    "- Hyper-V, a virtual machine and vTPM need extra disk space, memory, administrator rights and "
    "virtualization support. Windows Home cannot run them.\n"
    "- Data inside a virtual machine can be lost if it is reset, damaged or removed. App backups do not protect it.\n"
    "- A reboot may be needed after you change virtualization or vTPM settings on that host.\n"
    "- Backups cover app profiles and Cleaner files only. They do not back up a guest operating system, game installs or game saves.\n"
    "- Using virtualised or modified environments may conflict with third-party terms of service.\n"
    "- Hyper-V export here is unverified and applies only static MAC addresses and vTPM to a new empty VM. "
    "It does not apply board serial, SMBIOS UUID, storage serials, machine ID or computer name inside a guest OS.\n\n"
    "Only continue if you accept these limits."
)


def _local_time(iso_timestamp: str) -> str:
    try:
        return parse_utc(iso_timestamp).astimezone().strftime("%d %b %Y, %H:%M")
    except (TypeError, ValueError):
        return iso_timestamp or "unknown"


class FlowMixin:
    """Game-first pages added to SandboxApp."""

    # ------------------------------------------------------------------ setup
    def _init_flow_state(self) -> None:
        self._selected_game: str | None = None
        self._game_status: dict[str, dict] | None = None
        self._game_status_thread: threading.Thread | None = None
        self._art_cache: dict[tuple[str, int], tk.PhotoImage] = {}
        self._flow_profile_var = tk.StringVar(value="temporary")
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
        self._flow_progress_game_var = tk.StringVar(value="")
        self._flow_progress_op_var = tk.StringVar(value="")
        self._flow_progress_stage_var = tk.StringVar(value="Starting...")
        self._flow_progress_detail_var = tk.StringVar(value="")
        self._manage_tree: ttk.Treeview | None = None
        self._manage_status_var = tk.StringVar(value="")
        self._manage_active_var = tk.StringVar(value="")
        self._flow_stage_history: list[str] = []
        self._flow_progress_warnings: list[str] = []
        self._flow_progress_warning_var = tk.StringVar(value="")
        self.game_cards: dict[str, dict] = {}

    def _art_image(self, name: str, divisor: int = 1) -> tk.PhotoImage | None:
        key = (name, divisor)
        cached = self._art_cache.get(key)
        if cached is not None:
            return cached
        base = Path(getattr(sys, "_MEIPASS", "")) / "hw_identity_sandbox" / "ui" / "assets"
        candidates = [base / name, Path(__file__).resolve().parent / "assets" / name]
        for path in candidates:
            if path.is_file():
                try:
                    image = tk.PhotoImage(file=str(path))
                    if divisor > 1:
                        image = image.subsample(divisor, divisor)
                    self._art_cache[key] = image
                    return image
                except tk.TclError:
                    return None
        return None

    def _build_flow_pages(self) -> None:
        self._build_home_page()
        self._build_game_page()
        self._build_manage_page()
        self._build_progress_page()
        self._build_result_page()

    # ------------------------------------------------------------------ game selection
    def _build_home_page(self) -> None:
        from .app import S, font

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["home"] = page
        header, actions = self._page_header(
            page,
            "Choose a game",
            "Pick a supported game to open its tools. Nothing runs until you choose a function.",
        )
        self._button(actions, "Profiles & Backups", lambda: self._show_page("manage"), "secondary").pack(side="left")
        self._home_cards = tk.Frame(page, bg=T.BG)
        self._home_cards.pack(fill="both", expand=True, padx=S(28), pady=(0, S(10)))
        self.home_footer_var = tk.StringVar(value="")
        tk.Label(
            page,
            textvariable=self.home_footer_var,
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
        ).pack(fill="x", padx=S(28), pady=(0, S(18)))

    def _render_home(self) -> None:

        if self._game_status is None:
            self._request_game_status()
        for child in self._home_cards.winfo_children():
            child.destroy()
        self.game_cards = {}
        row = tk.Frame(self._home_cards, bg=T.BG)
        row.pack(fill="x", pady=(8, 0))
        for game in GAMES:
            self._build_home_card(row, game)
        active = self.service.current_profile
        if self.service.environment_active and active is not None:
            kind = "Temporary" if active.lifetime is Lifetime.TEMPORARY else "Persistent"
            self.home_footer_var.set(f"Active environment: {kind} profile '{active.name}'. Use Profiles & Backups to manage or close it.")
        else:
            self.home_footer_var.set("No active profile. Cleaner and Identity Sandbox run only when you start them.")

    def _build_home_card(self, parent: tk.Frame, game: dict) -> None:
        from .app import S, font

        outer = tk.Frame(parent, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER, cursor="hand2")
        outer.pack(side="left", padx=(0, S(18)), anchor="n")
        body = tk.Frame(outer, bg=T.CARD, cursor="hand2")
        body.pack(fill="both", expand=True, padx=S(16), pady=S(16))
        art = self._art_image(game["art"], 2)
        art_label = tk.Label(body, bg=T.CARD, image=art, cursor="hand2") if art is not None else tk.Label(
            body, text="Artwork unavailable", bg=T.SUBTLE_BG, fg=T.MUTED, width=38, height=9, cursor="hand2"
        )
        if art is not None:
            art_label.image = art  # type: ignore[attr-defined]
        art_label.pack(anchor="w")
        title_row = tk.Frame(body, bg=T.CARD, cursor="hand2")
        title_row.pack(fill="x", pady=(S(12), 0))
        title = tk.Label(title_row, text=game["name"], font=font(14, "bold"), bg=T.CARD, fg=T.TEXT, cursor="hand2")
        title.pack(side="left")
        status = self._game_status.get(game["id"], {}) if self._game_status else {}
        checking = self._game_status is None
        installed = bool(status.get("installed"))
        problem = status.get("error")
        if checking:
            label, color = "Checking...", T.MUTED
        elif problem:
            label, color = "Requires Attention", T.AMBER_BRIGHT
        elif installed:
            label, color = "Ready", T.GREEN_BRIGHT
        else:
            label, color = "Not Installed", T.MUTED
        badge = tk.Label(
            title_row,
            text=label,
            font=font(8, "bold"),
            bg=T.SUBTLE_BG,
            fg=color,
            padx=S(8),
            pady=S(3),
        )
        badge.pack(side="right")
        sub = tk.Label(body, text=game["subtitle"], font=font(9), bg=T.CARD, fg=T.MUTED, anchor="w", cursor="hand2")
        sub.pack(fill="x", pady=(S(2), S(8)))

        cleaner_text = "Ready" if installed else ("Unavailable" if not checking else "Checking...")
        cleaner_color = T.GREEN_BRIGHT if installed else T.FAINT
        fn_row = tk.Frame(body, bg=T.CARD, cursor="hand2")
        fn_row.pack(fill="x", pady=(0, S(4)))
        tk.Label(fn_row, text="Cleaner", font=font(9), bg=T.CARD, fg=T.MUTED).pack(side="left")
        tk.Label(fn_row, text=f" {cleaner_text}", font=font(9, "bold"), bg=T.CARD, fg=cleaner_color).pack(side="left")
        fn_row2 = tk.Frame(body, bg=T.CARD, cursor="hand2")
        fn_row2.pack(fill="x", pady=(0, S(12)))
        tk.Label(fn_row2, text="Identity Sandbox", font=font(9), bg=T.CARD, fg=T.MUTED).pack(side="left")
        tk.Label(fn_row2, text=" Ready", font=font(9, "bold"), bg=T.CARD, fg=T.PURPLE_SOFT).pack(side="left")

        btn = self._button(body, f"Open {game['name']}", lambda gid=game["id"]: self._open_game(gid), "primary")
        btn.pack(fill="x")
        self.game_cards[game["id"]] = {"frame": outer, "badge": badge, "button": btn}
        if not installed and not checking:
            detail = "No approved installation or game data found yet. Open the game card for detection status and folder options."
            tk.Label(
                body,
                text=detail,
                font=font(8),
                bg=T.CARD,
                fg=T.MUTED,
                wraplength=S(280),
                justify="left",
                anchor="w",
                cursor="hand2",
            ).pack(fill="x", pady=(S(8), 0))

        def open_card(_event=None, gid=game["id"]):
            self._open_game(gid)

        def hover(_event=None, on=True):
            color = T.CARD_HOVER if on else T.CARD
            for widget in (
                outer, body, title_row, title, sub, fn_row, fn_row2, badge,
                *[child for child in fn_row.winfo_children()], *[child for child in fn_row2.winfo_children()],
            ):
                try:
                    widget.configure(bg=color)
                except tk.TclError:
                    pass

        for widget in (outer, body, art_label, title_row, title, sub, fn_row, fn_row2, badge):
            widget.bind("<Button-1>", open_card)
            widget.bind("<Enter>", hover)
            widget.bind("<Leave>", hover)

    def _refresh_game_status_after_folders(self) -> None:
        """Re-run installation detection after custom folders change."""
        self._game_status = None
        self._game_status_result = None
        self._game_status_thread = None
        if getattr(self, "current_page", None) in ("home", "game"):
            self._request_game_status()

    def _request_game_status(self) -> None:
        if self._game_status_thread is not None and self._game_status_thread.is_alive():
            return
        self._game_status = None
        self._game_status_result: dict[str, dict] | None = None

        def work() -> None:
            status: dict[str, dict] = {}
            try:
                installations, _rules = self.cleaner._current_rules()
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
            # The worker never calls Tk. The main thread polls this value.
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
        except tk.TclError:
            pass

    def _open_game(self, game_id: str) -> None:
        if game_id not in _GAMES_BY_ID:
            return
        if self._flow_busy:
            self._toast("An operation is still running. Wait for it to finish.")
            return
        self._selected_game = game_id
        self._render_game()
        self._show_page("game")

    # ------------------------------------------------------------------ game functions
    def _build_game_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["game"] = page
        self._game_header = tk.Frame(page, bg=T.BG)
        self._game_header.pack(fill="x", padx=28, pady=(22, 10))
        self._game_body = tk.Frame(page, bg=T.BG)
        self._game_body.pack(fill="both", expand=True, padx=28, pady=(0, 18))

    def _render_game(self) -> None:
        from .app import S, font

        if self._selected_game is None:
            return
        game = _GAMES_BY_ID[self._selected_game]
        for child in self._game_header.winfo_children():
            child.destroy()
        for child in self._game_body.winfo_children():
            child.destroy()

        left = tk.Frame(self._game_header, bg=T.BG)
        left.pack(side="left", fill="x", expand=True)
        back = self._button(left, "← All games", lambda: self._show_page("home"), "secondary")
        back.pack(anchor="w")
        title_row = tk.Frame(left, bg=T.BG)
        title_row.pack(fill="x", pady=(S(12), 0))
        art = self._art_image(game["art"], 4)
        if art is not None:
            art_label = tk.Label(title_row, bg=T.BG, image=art)
            art_label.image = art  # type: ignore[attr-defined]
            art_label.pack(side="left", padx=(0, S(14)))
        titles = tk.Frame(title_row, bg=T.BG)
        titles.pack(side="left", fill="x", expand=True)
        tk.Label(titles, text=game["name"], font=font(19, "bold"), bg=T.BG, fg=T.TEXT, anchor="w").pack(anchor="w")
        self._game_status_label = tk.Label(titles, text="", font=font(9, "bold"), bg=T.BG, fg=T.MUTED, anchor="w")
        self._game_status_label.pack(anchor="w", pady=(S(2), 0))
        tk.Label(
            titles,
            text="Choose one tool. Cleaner and Identity Sandbox are independent and never run each other.",
            font=font(9),
            bg=T.BG,
            fg=T.MUTED,
            anchor="w",
            justify="left",
            wraplength=S(620),
        ).pack(anchor="w", pady=(S(2), 0))

        status = self._game_status.get(game["id"], {}) if self._game_status else {}
        checking = self._game_status is None
        installed = bool(status.get("installed"))
        if checking:
            status_text, status_color = "Checking installation...", T.MUTED
        elif status.get("error"):
            status_text, status_color = "Installation detection needs attention", T.AMBER_BRIGHT
        elif installed:
            status_text, status_color = "Ready — installation or game data detected", T.GREEN_BRIGHT
        else:
            status_text, status_color = "Not installed — automatic detection found no approved files", T.MUTED
        self._game_status_label.configure(text=status_text, fg=status_color)

        columns = tk.Frame(self._game_body, bg=T.BG)
        columns.pack(fill="both", expand=True)
        columns.grid_columnconfigure(0, weight=1, uniform="fn")
        columns.grid_columnconfigure(1, weight=1, uniform="fn")
        columns.grid_rowconfigure(0, weight=1)
        self._build_cleaner_function_card(columns, game, installed, checking).grid(row=0, column=0, sticky="nsew", padx=(0, S(9)))
        self._build_identity_function_card(columns, game, installed, checking).grid(row=0, column=1, sticky="nsew", padx=(S(9), 0))

    def _function_card(self, parent: tk.Misc, title: str, accent: str) -> tuple[tk.Frame, tk.Frame]:
        from .app import S, font

        outer = tk.Frame(parent, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        stripe = tk.Frame(outer, bg=accent, height=S(3))
        stripe.pack(fill="x")
        inner = tk.Frame(outer, bg=T.CARD)
        inner.pack(fill="both", expand=True, padx=S(18), pady=S(14))
        tk.Label(inner, text=title, font=font(14, "bold"), bg=T.CARD, fg=T.TEXT, anchor="w").pack(fill="x")
        return outer, inner

    def _build_cleaner_function_card(self, parent: tk.Frame, game: dict, installed: bool, checking: bool) -> tk.Frame:
        from .app import S, font

        outer, inner = self._function_card(parent, "Cleaner", T.PURPLE)
        tk.Label(
            inner,
            text="Removes approved temporary files and ordinary logs or caches for this game.",
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            wraplength=S(400),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(S(4), S(8)))

        def fact(label: str, text: str) -> None:
            row = tk.Frame(inner, bg=T.CARD)
            row.pack(fill="x", pady=(0, S(5)))
            tk.Label(row, text=label, font=font(8, "bold"), bg=T.CARD, fg=T.PURPLE_SOFT, width=11, anchor="nw").pack(side="left", anchor="n")
            tk.Label(
                row,
                text=text,
                font=font(9),
                bg=T.CARD,
                fg=T.TEXT,
                wraplength=S(320),
                justify="left",
                anchor="w",
            ).pack(side="left", fill="x", expand=True)

        fact("Manages", game["categories"])
        fact("Protects", "Saves, settings, credentials, game binaries, anti-cheat folders and unrelated apps stay untouched.")
        fact("Backup", "Yes. A backup with SHA-256 checksums is created before any file is removed.")
        fact("Reversible", "Yes. Restore the backup from Profiles & Backups while it is kept.")
        fact("Restart", "Not required.")
        fact("Affects", "Only the approved files listed above. It does not touch the physical hardware or Windows identity.")
        tk.Frame(inner, bg=T.CARD, height=S(4)).pack(fill="x")
        self._flow_cleaner_status = tk.Label(
            inner,
            text=(
                "Checking installation..."
                if checking
                else ("Ready." if installed else "No approved installation found. Use Folders... if the game is in a custom location.")
            ),
            font=font(9, "bold"),
            bg=T.CARD,
            fg=(T.GREEN_BRIGHT if installed else (T.MUTED if checking else T.AMBER_BRIGHT)),
            wraplength=S(400),
            justify="left",
            anchor="w",
        )
        self._flow_cleaner_status.pack(fill="x", pady=(S(6), S(8)))
        buttons = tk.Frame(inner, bg=T.CARD)
        buttons.pack(fill="x", pady=(S(2), 0))
        self._flow_run_cleaner_btn = self._button(
            buttons, "Run Cleaner", lambda gid=game["id"]: self._run_cleaner_flow(gid), "primary"
        )
        self._flow_run_cleaner_btn.pack(side="left")
        self._button(buttons, "Folders...", self._open_custom_paths, "secondary").pack(side="left", padx=(S(8), 0))
        self._button(buttons, "Backups...", self._open_flow_cleaner_backups, "secondary").pack(side="left", padx=(S(8), 0))
        if not installed and not checking:
            self._enable_button(self._flow_run_cleaner_btn, False, "primary")
        return outer

    def _build_identity_function_card(self, parent: tk.Frame, game: dict, installed: bool, checking: bool) -> tk.Frame:
        from .app import S, font

        outer, inner = self._function_card(parent, "Identity Sandbox", T.AMBER_BRIGHT)
        tk.Label(
            inner,
            text="SIMULATION ONLY — NO VM OR OS ISOLATION",
            font=font(8, "bold"),
            bg=T.CARD,
            fg=T.AMBER_BRIGHT,
            anchor="w",
        ).pack(fill="x", pady=(S(2), 0))
        tk.Label(
            inner,
            text="Stores a simulated hardware profile for testing and export. It does not start a virtual machine or isolate software, and games or Windows do not see these values.",
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            wraplength=S(400),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(S(4), S(8)))

        for value, title, text in (
            (
                "temporary",
                "Temporary Profile",
                "Simulation only. A test record for this app session. Discarded when you end the session, close the app or restart. No risk acknowledgement is needed.",
            ),
            (
                "persistent",
                "Persistent Profile",
                "Simulation only. Saved in this app's library across app restarts until you remove it. Requires a risk acknowledgement before activation.",
            ),
        ):
            row = tk.Frame(inner, bg=T.SUBTLE_BG, highlightthickness=1, highlightbackground=T.BORDER)
            row.pack(fill="x", pady=(0, S(7)))
            radio = tk.Radiobutton(
                row,
                text=title,
                variable=self._flow_profile_var,
                value=value,
                command=self._update_flow_launch_button,
                font=font(10, "bold"),
                bg=T.SUBTLE_BG,
                fg=T.TEXT,
                activebackground=T.SUBTLE_BG,
                activeforeground=T.TEXT,
                selectcolor=T.PURPLE_BG,
                highlightthickness=0,
                anchor="w",
                cursor="hand2",
            )
            radio.pack(fill="x", padx=S(10), pady=(S(7), 0))
            tk.Label(
                row,
                text=text,
                font=font(8),
                bg=T.SUBTLE_BG,
                fg=T.MUTED,
                wraplength=S(360),
                justify="left",
                anchor="w",
            ).pack(fill="x", padx=S(32), pady=(S(1), S(7)))

        def fact(label: str, text: str) -> None:
            row = tk.Frame(inner, bg=T.CARD)
            row.pack(fill="x", pady=(0, S(5)))
            tk.Label(row, text=label, font=font(8, "bold"), bg=T.CARD, fg=T.PURPLE_SOFT, width=11, anchor="nw").pack(side="left", anchor="n")
            tk.Label(
                row,
                text=text,
                font=font(9),
                bg=T.CARD,
                fg=T.TEXT,
                wraplength=S(320),
                justify="left",
                anchor="w",
            ).pack(side="left", fill="x", expand=True)

        fact("Affects", "Only simulated values stored by this app. No VM or OS is isolated; hardware, TPM, MAC addresses, Windows settings, games and other software are not changed or redirected.")
        fact("Reversible", "Remove the profile in Profiles & Backups. Temporary profiles expire automatically.")
        fact("Restart", "Closing the app discards temporary profiles and keeps persistent ones. A separate VM or vTPM host may need a reboot.")
        fact("Status", "Simulation only. Hyper-V export in Advanced is unverified and applies only MAC addresses and vTPM to a new empty VM.")
        tk.Frame(inner, bg=T.CARD, height=S(2)).pack(fill="x")
        self._flow_launch_btn = self._button(inner, "", self._on_launch_profile, "primary")
        self._flow_launch_btn.pack(fill="x", pady=(S(8), 0))
        self._update_flow_launch_button()
        return outer

    def _update_flow_launch_button(self) -> None:
        button = getattr(self, "_flow_launch_btn", None)
        if button is None:
            return
        if self._flow_profile_var.get() == "persistent":
            self._enable_button(button, not self._flow_busy, "primary")
            button.configure(text="Activate Persistent Profile")
        else:
            self._enable_button(button, not self._flow_busy, "primary")
            button.configure(text="Activate Temporary Profile")

    def _on_launch_profile(self) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("An operation is still running. Wait for it to finish.")
            return
        if self._selected_game is None:
            return
        if self._flow_profile_var.get() == "persistent":
            self._show_persistent_warning(self._start_persistent_profile)
        else:
            self._start_temporary_profile()

    def _open_flow_cleaner_backups(self) -> None:
        self._refresh_cleaner_backups()
        self._open_cleaner_backups()

    # ------------------------------------------------------------------ persistent warning
    def _show_persistent_warning(self, on_continue) -> None:
        from .app import S, font

        if self._persistent_warning_window is not None and self._persistent_warning_window.winfo_exists():
            self._persistent_on_continue = on_continue
            self._persistent_ack_var.set(False)
            self._update_persistent_continue()
            self._persistent_warning_window.lift()
            self._persistent_warning_window.focus_force()
            return
        win = tk.Toplevel(self)
        self._persistent_warning_window = win
        win.title("Persistent profile — risk acknowledgement")
        win.configure(bg=T.BG)
        win.resizable(False, False)
        try:
            win.transient(self)
            win.grab_set()
        except tk.TclError:
            pass
        width, height = S(600), min(S(650), max(S(420), self.winfo_screenheight() - S(90)))
        x = self.winfo_rootx() + max(0, (self.winfo_width() - width) // 2)
        y = self.winfo_rooty() + max(0, (self.winfo_height() - height) // 2)
        win.geometry(f"{width}x{height}+{x}+{y}")
        self._persistent_ack_var.set(False)
        self._persistent_on_continue = on_continue

        panel = tk.Frame(win, bg=T.CARD, highlightthickness=1, highlightbackground=T.AMBER)
        panel.pack(fill="both", expand=True, padx=S(12), pady=S(12))
        inner = tk.Frame(panel, bg=T.CARD)
        inner.pack(fill="both", expand=True, padx=S(18), pady=S(14))
        tk.Label(
            inner,
            text="Persistent profile — read before you continue",
            font=font(13, "bold"),
            bg=T.CARD,
            fg=T.AMBER_BRIGHT,
            anchor="w",
        ).pack(fill="x")
        tk.Label(
            inner,
            text="A persistent profile stays in this app until you remove it. It is simulated data only: no virtual machine starts and your PC does not change.",
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
            wraplength=S(510),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(S(4), S(10)))

        text_frame = tk.Frame(inner, bg=T.SUBTLE_BG, highlightthickness=1, highlightbackground=T.BORDER)
        text_frame.pack(fill="both", expand=True)
        body = tk.Text(
            text_frame,
            wrap="word",
            font=font(9),
            bg=T.SUBTLE_BG,
            fg=T.TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=S(10),
            pady=S(8),
            spacing1=S(2),
            spacing3=S(2),
            height=12,
        )
        scroll = ttk.Scrollbar(text_frame, orient="vertical", command=body.yview, style="Hwis.Vertical.TScrollbar")
        body.configure(yscrollcommand=scroll.set)
        body.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        body.insert("1.0", _WARNING_BODY)
        body.configure(state=tk.DISABLED)

        ack = tk.Checkbutton(
            inner,
            text=_ACK_TEXT,
            variable=self._persistent_ack_var,
            command=self._update_persistent_continue,
            font=font(9),
            bg=T.CARD,
            fg=T.TEXT,
            activebackground=T.CARD,
            activeforeground=T.TEXT,
            selectcolor=T.SUBTLE_BG,
            highlightthickness=0,
            wraplength=S(490),
            justify="left",
            anchor="w",
            cursor="hand2",
        )
        ack.pack(fill="x", pady=(S(10), S(8)))
        buttons = tk.Frame(inner, bg=T.CARD)
        buttons.pack(fill="x")
        self._persistent_cancel_btn = self._button(buttons, "Cancel", self._cancel_persistent_warning, "secondary")
        self._persistent_cancel_btn.pack(side="right")
        self._persistent_continue_btn = tk.Button(
            buttons,
            text="I Understand — Continue",
            command=self._confirm_persistent_warning,
            font=font(10, "bold"),
            relief="flat",
            bd=0,
            highlightthickness=1,
            bg=T.AMBER_BRIGHT,
            fg="#141018",
            activebackground=T.AMBER_BRIGHT,
            activeforeground="#141018",
            disabledforeground=T.DISABLED_FG,
            highlightbackground=T.AMBER,
            cursor="hand2",
            padx=S(14),
            pady=S(8),
        )
        self._persistent_continue_btn.pack(side="right", padx=(0, S(8)))
        self._update_persistent_continue()
        win.protocol("WM_DELETE_WINDOW", self._cancel_persistent_warning)
        win.bind("<Escape>", lambda _event: self._cancel_persistent_warning())
        win.focus_set()

    def _update_persistent_continue(self) -> None:
        button = self._persistent_continue_btn
        if button is None:
            return
        enabled = bool(self._persistent_ack_var.get())
        button.configure(
            state=tk.NORMAL if enabled else tk.DISABLED,
            bg=T.AMBER_BRIGHT if enabled else T.DISABLED_BG,
            fg="#141018" if enabled else T.DISABLED_FG,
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

        def worker(_event: threading.Event, _queue: queue.Queue):
            profile = self.service.generate_profile()
            return {"profile": profile, "mode": "temporary"}

        self._begin_progress(game["id"], "Identity Sandbox — Temporary simulation", "Saving temporary simulated profile", worker, self._identity_done, cancellable=False)

    def _start_persistent_profile(self, profile_id: str | None = None) -> None:
        if self._flow_busy or getattr(self, "_cleaner_busy", False):
            self._toast("Another operation is still running. Wait for it to finish.")
            return
        if self._selected_game is None:
            return
        if not self._ensure_environment():
            return
        game = _GAMES_BY_ID[self._selected_game]

        def worker(_event: threading.Event, _queue: queue.Queue):
            if profile_id is not None:
                profile = self.service.load_saved(profile_id)
            elif self.service.saved_profiles:
                profile = self.service.load_saved(self.service.saved_profiles[0].profile_id)
            else:
                profile = self.service.generate_profile()
                profile = self.service.save_current()
            return {"profile": profile, "mode": "persistent"}

        self._begin_progress(game["id"], "Identity Sandbox — Persistent simulation", "Loading persistent simulated profile", worker, self._identity_done, cancellable=False)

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
                "fields": [],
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
            ("Type", f"{kind_label} simulated profile"),
            ("Status", status_line),
            ("Scope", scope_line),
            ("Created", _local_time(profile.created_at)),
            ("Profile ID", profile.profile_id),
            ("Virtual TPM plan", "Enabled (plan only, not applied)" if profile.tpm.enabled else "Disabled (not applied)"),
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
                "",
                "This app does not create an isolated environment or modify your physical hardware or Windows identity.",
                "Open Workspace from Advanced to view or edit simulated values.",
                "To use a profile with a VM, export a bundle from Advanced > Saved profiles and review provision-hyperv.ps1. It is export-only and unverified.",
            ]
        )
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
        }
        self._show_result(data)

    # ------------------------------------------------------------------ progress / cleaner job
    def _build_progress_page(self) -> None:
        from .app import S, font

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["progress"] = page
        header, _actions = self._page_header(page, "Working", "The operation runs in the background. You can keep the window open.")
        for child in header.winfo_children()[0].winfo_children():
            if isinstance(child, tk.Label) and child.cget("text") == "Working":
                child.configure(textvariable=self._flow_progress_title_var)
        card = tk.Frame(page, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        card.pack(fill="x", padx=28, pady=(4, 12))
        inner = tk.Frame(card, bg=T.CARD)
        inner.pack(fill="x", padx=S(18), pady=S(16))
        info = tk.Frame(inner, bg=T.CARD)
        info.pack(fill="x")
        tk.Label(info, text="Game", font=font(8, "bold"), bg=T.CARD, fg=T.PURPLE_SOFT, width=10, anchor="w").grid(row=0, column=0, sticky="w", pady=S(3))
        tk.Label(info, textvariable=self._flow_progress_game_var, font=font(10, "bold"), bg=T.CARD, fg=T.TEXT, anchor="w").grid(row=0, column=1, sticky="w", pady=S(3))
        tk.Label(info, text="Operation", font=font(8, "bold"), bg=T.CARD, fg=T.PURPLE_SOFT, width=10, anchor="w").grid(row=1, column=0, sticky="w", pady=S(3))
        tk.Label(info, textvariable=self._flow_progress_op_var, font=font(10), bg=T.CARD, fg=T.TEXT, anchor="w").grid(row=1, column=1, sticky="w", pady=S(3))
        tk.Label(inner, textvariable=self._flow_progress_stage_var, font=font(11, "bold"), bg=T.CARD, fg=T.TEXT, anchor="w").pack(fill="x", pady=(S(14), S(6)))
        self._flow_progress_bar = ttk.Progressbar(
            inner, orient="horizontal", mode="indeterminate", style="Hwis.Horizontal.TProgressbar", maximum=100
        )
        self._flow_progress_bar.pack(fill="x", pady=(0, S(6)))
        tk.Label(inner, textvariable=self._flow_progress_detail_var, font=font(9), bg=T.CARD, fg=T.MUTED, anchor="w").pack(fill="x")
        tk.Label(
            inner,
            textvariable=self._flow_progress_warning_var,
            font=font(9, "bold"),
            bg=T.CARD,
            fg=T.AMBER_BRIGHT,
            anchor="w",
            justify="left",
            wraplength=900,
        ).pack(fill="x", pady=(S(4), 0))
        self._flow_progress_steps = tk.Text(
            page,
            height=7,
            wrap="word",
            font=font(9),
            bg=T.SUBTLE_BG,
            fg=T.TEXT,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=T.BORDER,
            padx=S(12),
            pady=S(10),
            state=tk.DISABLED,
        )
        self._flow_progress_steps.pack(fill="both", expand=True, padx=28, pady=(0, 12))
        actions = tk.Frame(page, bg=T.BG)
        actions.pack(fill="x", padx=28, pady=(0, 18))
        self._flow_cancel_btn = self._button(actions, "Cancel", self._on_flow_cancel, "secondary")
        self._flow_cancel_btn.pack(side="right")
        self._enable_button(self._flow_cancel_btn, False, "secondary")

    def _set_progress_steps(self, lines: list[str]) -> None:
        widget = getattr(self, "_flow_progress_steps", None)
        if widget is None:
            return
        try:
            widget.configure(state=tk.NORMAL)
            widget.delete("1.0", "end")
            widget.insert("1.0", "\n".join(lines))
            widget.configure(state=tk.DISABLED)
        except tk.TclError:
            pass

    def _begin_progress(self, game_id: str, operation: str, first_stage: str, worker, done_callback, *, cancellable: bool) -> None:

        game = _GAMES_BY_ID.get(game_id, GAMES[0])
        self._flow_busy = True
        self._flow_cancellable = cancellable
        self._flow_done_callback = done_callback
        self._flow_started = time.perf_counter()
        self._flow_game_id = game_id
        self._flow_operation = operation
        self._flow_queue = queue.Queue()
        self._flow_cancel_event = threading.Event()
        self._flow_progress_title_var.set("Working")
        self._flow_progress_game_var.set(game["name"])
        self._flow_progress_op_var.set(operation)
        self._flow_progress_stage_var.set(first_stage)
        self._flow_progress_detail_var.set("")
        self._flow_progress_warning_var.set("")
        self._flow_stage_history = [first_stage]
        self._flow_progress_warnings = []
        self._set_progress_steps([f"• {first_stage} (current)"])
        try:
            self._flow_progress_bar.stop()
            self._flow_progress_bar.configure(mode="indeterminate")
            self._flow_progress_bar.start(12)
        except tk.TclError:
            pass
        self._enable_button(self._flow_cancel_btn, cancellable, "secondary")
        self._flow_cancel_btn.configure(text="Cancel")
        self._show_page("progress")
        self._update_flow_launch_button()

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
                    self._apply_flow_progress(payload, 0, 0, "")
                elif kind == "warning":
                    text = str(payload)
                    if text:
                        self._flow_progress_warnings.append(text)
                        try:
                            self._flow_progress_warning_var.set("Warning: " + " | ".join(self._flow_progress_warnings[:3]))
                        except tk.TclError:
                            pass
        except queue.Empty:
            pass
        except tk.TclError:
            return
        if terminal is not None:
            self._flow_busy = False
            self._flow_cancellable = False
            try:
                self._flow_progress_bar.stop()
            except tk.TclError:
                pass
            callback = self._flow_done_callback
            self._flow_done_callback = None
            self._flow_queue = None
            self._flow_cancel_event = None
            self._enable_button(self._flow_cancel_btn, False, "secondary")
            if callback is not None:
                callback(terminal[0], terminal[1])
            return
        try:
            self.after(40, self._poll_flow_queue)
        except tk.TclError:
            pass

    def _apply_flow_progress(self, stage: str, done: int, total: int, detail: str) -> None:
        try:
            self._flow_progress_stage_var.set(stage)
            if detail:
                self._flow_progress_detail_var.set(detail)
            if total > 0:
                self._flow_progress_bar.stop()
                self._flow_progress_bar.configure(mode="determinate", maximum=max(1, total))
                self._flow_progress_bar["value"] = min(done, total)
                self._flow_progress_detail_var.set(f"{done} of {total} file(s) processed")
            clean_stage = stage.strip()
            history = getattr(self, "_flow_stage_history", [])
            if not history:
                history = [clean_stage]
            elif history[-1] != clean_stage:
                history.append(clean_stage)
            self._flow_stage_history = history
            lines = [f"Game: {_GAMES_BY_ID.get(self._flow_game_id, {}).get('name', '')}", f"Operation: {self._flow_operation}", ""]
            for item in history[:-1]:
                lines.append(f"✓ {item}")
            lines.append(f"• {history[-1]} (current)")
            for warning in getattr(self, "_flow_progress_warnings", []):
                lines.append(f"Warning: {warning}")
            self._set_progress_steps(lines)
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
                "Saves, settings and game binaries stay untouched. You can restore the backup from Profiles & Backups.\n\nContinue?",
                parent=self,
                icon="warning",
            )
            if not proceed:
                return

        def worker(cancel_event: threading.Event, run_queue: queue.Queue):
            run_queue.put(("stage", "Scanning approved locations..."))
            plan = self.cleaner.scan(cancel_event=cancel_event)
            for warning in getattr(plan, "warnings", ()) or ():
                run_queue.put(("warning", warning))
            candidates = plan.candidates_for([game["group"]])
            file_total, file_bytes = plan.totals(candidates)
            if cancel_event.is_set():
                raise CleanerCancelled("Cleanup was cancelled before any file was changed. No files were moved.")
            if file_total == 0:
                return {"scan": plan, "result": None}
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
            run_queue.put(("progress", ("Preparing backup...", 0, file_total, "Approved files are scanned. Cleaning starts now.")))

            def on_progress(stage: str, done: int, total: int) -> None:
                if stage == "cleaning":
                    run_queue.put(("progress", (f"Backing up and removing files ({done}/{total})", done, total, "")))

            result = self.cleaner.clean(
                plan,
                [game["group"]],
                progress=on_progress,
                confirm_real_host=confirm_real_host,
                cancel_event=cancel_event,
            )
            return {"scan": plan, "result": result}

        self._begin_progress(game["id"], "Cleaner", "Scanning approved locations...", worker, self._cleaner_flow_done, cancellable=True)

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
                "fields": [],
                "warnings": [],
                "errors": [] if cancelled else [message],
                "details": [message],
                "identity": False,
                "backup_id": None,
                "return_page": "game",
            }
            self._refresh_cleaner_backups()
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
            backup_text = f"Created — backup ID {backup_id}. SHA-256 checksums recorded; restore it from Profiles & Backups."
        elif files == 0:
            backup_text = "Not needed — no approved files matched."
        else:
            backup_text = "Not created — no file was removed."
        fields = [
            ("Status", status),
            ("Duration", f"{duration_ms:.0f} ms"),
            ("Files processed", str(files)),
            ("Space recovered", format_bytes(removed_bytes)),
            ("Backup", backup_text),
            ("Skipped items", str(len(skipped))),
            ("Restart required", "No"),
        ]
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
        if warnings:
            details.append("")
            details.append("Warnings:")
            details.extend(f"- {item}" for item in warnings)
        if errors:
            details.append("")
            details.append("Errors:")
            details.extend(f"- {item}" for item in errors)
        if skipped:
            details.append("")
            details.append("Skipped:")
            details.extend(f"- {item}" for item in skipped[:30])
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
        self._render_diagnostics()
        self._show_result(data)

    # ------------------------------------------------------------------ result screen
    def _build_result_page(self) -> None:

        page = tk.Frame(self.content, bg=T.BG)
        self.pages["result"] = page
        header, _actions = self._page_header(page, "Result", "Summary of the last operation.")
        self._result_title_label = None
        for child in header.winfo_children()[0].winfo_children():
            if isinstance(child, tk.Label) and child.cget("text") == "Result":
                self._result_title_label = child
        self._result_body = tk.Frame(page, bg=T.BG)
        self._result_body.pack(fill="both", expand=True, padx=28, pady=(0, 16))

    def _show_result(self, data: dict) -> None:
        self._flow_result = data
        self._render_result()
        self._show_page("result")

    def _render_result(self) -> None:
        from .app import S, font

        data = self._flow_result
        if data is None:
            return
        for child in self._result_body.winfo_children():
            child.destroy()
        if self._result_title_label is not None:
            self._result_title_label.configure(text=f"{data['game_name']} — {data['operation']}")
        status = str(data.get("status", "Completed"))
        if status == "Completed":
            color = T.GREEN_BRIGHT
        elif status in ("Completed with warnings", "Completed with errors", "Cancelled", "Nothing to clean", "Simulated only"):
            color = T.AMBER_BRIGHT if status != "Nothing to clean" else T.MUTED
        else:
            color = T.RED_BRIGHT
        card = tk.Frame(self._result_body, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        card.pack(fill="x", pady=(0, S(10)))
        inner = tk.Frame(card, bg=T.CARD)
        inner.pack(fill="x", padx=S(18), pady=S(14))
        top = tk.Frame(inner, bg=T.CARD)
        top.pack(fill="x", pady=(0, S(10)))
        tk.Label(top, text=status, font=font(15, "bold"), bg=T.CARD, fg=color, anchor="w").pack(side="left")
        tk.Label(
            top,
            text=f"{data['game_name']} · {data['operation']}",
            font=font(9),
            bg=T.CARD,
            fg=T.MUTED,
        ).pack(side="right")
        for label, value in data.get("fields", []):
            row = tk.Frame(inner, bg=T.CARD)
            row.pack(fill="x", pady=(0, S(4)))
            tk.Label(row, text=label, font=font(9, "bold"), bg=T.CARD, fg=T.PURPLE_SOFT, width=16, anchor="nw").pack(side="left", anchor="n")
            tk.Label(row, text=str(value), font=font(9), bg=T.CARD, fg=T.TEXT, wraplength=S(560), justify="left", anchor="w").pack(side="left", fill="x", expand=True)

        notes = list(data.get("warnings", [])) + list(data.get("errors", []))
        if notes:
            box = tk.Frame(self._result_body, bg=T.SUBTLE_BG, highlightthickness=1, highlightbackground=T.BORDER)
            box.pack(fill="both", expand=True, pady=(0, S(10)))
            text = tk.Text(
                box, height=6, wrap="word", font=font(9), bg=T.SUBTLE_BG, fg=T.TEXT, relief="flat", bd=0,
                highlightthickness=0, padx=S(10), pady=S(8), state=tk.NORMAL,
            )
            text.pack(fill="both", expand=True)
            for item in data.get("warnings", []):
                text.insert("end", f"Warning: {item}\n")
            for item in data.get("errors", []):
                text.insert("end", f"Error: {item}\n")
            text.configure(state=tk.DISABLED)

        buttons = tk.Frame(self._result_body, bg=T.BG)
        buttons.pack(fill="x")
        self._result_return_btn = self._button(buttons, f"Return to {data['game_name']}", lambda: self._open_game(data["game_id"]), "primary")
        self._result_return_btn.pack(side="left")
        self._button(buttons, "View Details", self._show_result_details, "secondary").pack(side="left", padx=(S(8), 0))
        if data.get("backup_id"):
            self._button(buttons, "Restore backup...", self._open_flow_cleaner_backups, "secondary").pack(side="left", padx=(S(8), 0))
        self._button(buttons, "Profiles & Backups", lambda: self._show_page("manage"), "secondary").pack(side="left", padx=(S(8), 0))
        if data.get("identity") and self.service.environment_active:
            self._button(buttons, "End session", self._on_flow_close_environment, "secondary").pack(side="right")

    def _on_flow_close_environment(self) -> None:
        try:
            expired = self.service.shutdown_environment()
        except Exception as exc:
            messagebox.showerror("Hardware Identity Sandbox", f"The session could not be ended.\n\n{exc}", parent=self)
            return
        self._toast(f"Session ended. {expired} temporary profile(s) discarded.")
        self.refresh_all()
        if self.current_page == "result" and self._flow_result is not None:
            data = self._flow_result
            if data.get("identity"):
                closed_note = "Session ended — temporary simulated profiles were discarded; persistent profiles stay in the library."
                data["fields"] = [
                    (label, closed_note if label == "Status" else value)
                    for label, value in data.get("fields", [])
                ]
                warning = "The profile session is closed. Activate a profile again to start a new session."
                if warning not in data.get("warnings", []):
                    data.setdefault("warnings", []).append(warning)
                    data.setdefault("details", []).extend(["", warning])
            self._render_result()

    def _show_result_details(self) -> None:
        from .app import S, font

        data = self._flow_result
        if data is None:
            return
        win = tk.Toplevel(self)
        win.title(f"Details — {data['operation']}")
        win.configure(bg=T.BG)
        win.geometry(f"{S(640)}x{S(480)}+{self.winfo_rootx() + S(120)}+{self.winfo_rooty() + S(80)}")
        frame = tk.Frame(win, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        frame.pack(fill="both", expand=True, padx=S(12), pady=S(12))
        text = tk.Text(frame, wrap="word", font=font(9, family=T.MONO), bg=T.SUBTLE_BG, fg=T.TEXT, relief="flat", bd=0, highlightthickness=0, padx=S(12), pady=S(10))
        scroll = ttk.Scrollbar(frame, orient="vertical", command=text.yview, style="Hwis.Vertical.TScrollbar")
        text.configure(yscrollcommand=scroll.set)
        text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")
        text.insert("1.0", "\n".join(data.get("details", [])) or "No further details.")
        text.configure(state=tk.DISABLED)
        self._button(win, "Close", win.destroy, "secondary").pack(pady=(0, S(12)))

    # ------------------------------------------------------------------ management
    def _build_manage_page(self) -> None:
        page = tk.Frame(self.content, bg=T.BG)
        self.pages["manage"] = page
        _header, actions = self._page_header(
            page,
            "Profiles & Backups",
            "Manage simulated profiles and backups. Nothing here starts a VM or changes your physical hardware or Windows identity.",
        )
        self._button(actions, "All games", lambda: self._show_page("home"), "secondary").pack(side="left")
        self._manage_body = tk.Frame(page, bg=T.BG)
        self._manage_body.pack(fill="both", expand=True, padx=28, pady=(0, 18))

    def _render_manage(self) -> None:
        from .app import S, font

        for child in self._manage_body.winfo_children():
            child.destroy()
        service = self.service
        active = service.current_profile
        env_active = service.environment_active

        active_card = tk.Frame(self._manage_body, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        active_card.pack(fill="x", pady=(0, S(10)))
        inner = tk.Frame(active_card, bg=T.CARD)
        inner.pack(fill="x", padx=S(16), pady=S(12))
        top = tk.Frame(inner, bg=T.CARD)
        top.pack(fill="x")
        tk.Label(top, text="Active simulated profile", font=font(11, "bold"), bg=T.CARD, fg=T.TEXT).pack(side="left")
        if not env_active:
            status_text, status_color = "Session ended", T.MUTED
        elif active is None:
            status_text, status_color = "No active profile", T.MUTED
        else:
            kind = "Temporary" if active.lifetime is Lifetime.TEMPORARY else "Persistent"
            status_text, status_color = f"Active in app session · {kind}", T.GREEN_BRIGHT
        tk.Label(top, text=status_text, font=font(9, "bold"), bg=T.CARD, fg=status_color).pack(side="right")
        if env_active and active is not None:
            kind = "Temporary simulated profile (discarded when the session ends)" if active.lifetime is Lifetime.TEMPORARY else "Persistent simulated profile (stays until removed)"
            detail = f"{active.name} · {kind}\nSimulation only — no VM or isolated OS is running.\nCreated {_local_time(active.created_at)} · Updated {_local_time(active.updated_at)} · ID {active.profile_id[:8]}"
            self._manage_active_var.set(detail)
        elif not env_active:
            self._manage_active_var.set("The app session is ended. Activate a simulated profile from a game card to start a new session.")
        else:
            self._manage_active_var.set("No simulated profile is active. Activate a temporary or persistent profile from a game card.")
        tk.Label(
            inner, textvariable=self._manage_active_var, font=font(9), bg=T.CARD, fg=T.MUTED,
            justify="left", anchor="w", wraplength=S(760),
        ).pack(fill="x", pady=(S(6), S(8)))
        active_buttons = tk.Frame(inner, bg=T.CARD)
        active_buttons.pack(fill="x")
        self._manage_close_btn = self._button(active_buttons, "End session", self._on_flow_close_environment, "secondary")
        self._manage_close_btn.pack(side="left")
        self._enable_button(self._manage_close_btn, env_active, "secondary")
        self._button(active_buttons, "Open workspace", lambda: self._show_page("workspace"), "secondary").pack(side="left", padx=(S(8), 0))

        profiles_card = tk.Frame(self._manage_body, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        profiles_card.pack(fill="both", expand=True, pady=(0, S(10)))
        p_inner = tk.Frame(profiles_card, bg=T.CARD)
        p_inner.pack(fill="both", expand=True, padx=S(16), pady=S(12))
        p_head = tk.Frame(p_inner, bg=T.CARD)
        p_head.pack(fill="x")
        tk.Label(p_head, text="Persistent simulated profiles", font=font(11, "bold"), bg=T.CARD, fg=T.TEXT).pack(side="left")
        saved = list(service.saved_profiles)
        tk.Label(p_head, text=f"{len(saved)} saved", font=font(9), bg=T.CARD, fg=T.MUTED).pack(side="right")
        tree_frame, tree = self._tree(
            p_inner,
            [("name", "Name", 180, True), ("created", "Created", 140, True), ("updated", "Updated", 140, True), ("status", "Status", 110, False)],
            height=4,
        )
        tree_frame.pack(fill="both", expand=True, pady=(S(6), S(6)))
        self._manage_tree = tree
        for profile in saved:
            is_active = active is not None and active.profile_id == profile.profile_id and env_active
            tree.insert(
                "", "end", iid=profile.profile_id,
                values=(profile.name, _local_time(profile.created_at), _local_time(profile.updated_at), "Active" if is_active else "Inactive"),
                tags=("active",) if is_active else (),
            )
        try:
            tree.tag_configure("active", foreground=T.GREEN_BRIGHT)
        except tk.TclError:
            pass
        if not saved:
            tk.Label(
                p_inner,
                text="No persistent profiles yet. Choose Persistent Profile on a game screen to create one after the risk acknowledgement.",
                font=font(9), bg=T.CARD, fg=T.MUTED, anchor="w", wraplength=S(760),
            ).pack(fill="x", pady=(0, S(4)))
        p_buttons = tk.Frame(p_inner, bg=T.CARD)
        p_buttons.pack(fill="x", pady=(S(4), 0))
        self._manage_activate_btn = self._button(p_buttons, "Activate selected", self._on_manage_activate, "primary")
        self._manage_activate_btn.pack(side="left")
        self._manage_remove_btn = self._button(p_buttons, "Remove selected", self._on_manage_remove, "danger")
        self._manage_remove_btn.pack(side="left", padx=(S(8), 0))
        self._manage_profile_btn = self._button(p_buttons, "Profile backups...", self._on_manage_profile_backups, "secondary")
        self._manage_profile_btn.pack(side="right")
        has_saved = bool(saved)
        self._enable_button(self._manage_activate_btn, has_saved, "primary")
        self._enable_button(self._manage_remove_btn, has_saved, "danger")
        tree.bind("<<TreeviewSelect>>", lambda _e: self._update_manage_buttons())

        backups_card = tk.Frame(self._manage_body, bg=T.CARD, highlightthickness=1, highlightbackground=T.BORDER)
        backups_card.pack(fill="x")
        b_inner = tk.Frame(backups_card, bg=T.CARD)
        b_inner.pack(fill="x", padx=S(16), pady=S(12))
        tk.Label(b_inner, text="Backups", font=font(11, "bold"), bg=T.CARD, fg=T.TEXT, anchor="w").pack(fill="x")
        try:
            profile_backups = service.list_profile_backups()
        except Exception:
            profile_backups = []
        try:
            cleaner_backups = self.cleaner.list_backups()
        except Exception:
            cleaner_backups = []
        self._refresh_cleaner_backups()
        latest = _local_time(cleaner_backups[0].created_at) if cleaner_backups else "none"
        tk.Label(
            b_inner,
            text=f"Profile backups: {len(profile_backups)} saved. Cleaner backups: {len(cleaner_backups)} saved (latest: {latest}).",
            font=font(9), bg=T.CARD, fg=T.MUTED, anchor="w", wraplength=S(760),
        ).pack(fill="x", pady=(S(4), S(8)))
        b_buttons = tk.Frame(b_inner, bg=T.CARD)
        b_buttons.pack(fill="x")
        self._button(b_buttons, "Cleaner backups...", self._on_manage_cleaner_backups, "secondary").pack(side="left")
        self._button(b_buttons, "Profile backups...", self._on_manage_profile_backups, "secondary").pack(side="left", padx=(S(8), 0))
        self._manage_status_var.set("Backups stay until you delete them or a retention limit removes them.")
        tk.Label(b_inner, textvariable=self._manage_status_var, font=font(8), bg=T.CARD, fg=T.MUTED, anchor="w").pack(fill="x", pady=(S(6), 0))

    def _manage_selected_profile(self) -> str | None:
        tree = self._manage_tree
        if tree is None:
            return None
        selection = tree.selection()
        return selection[0] if selection else None

    def _update_manage_buttons(self) -> None:
        selected = self._manage_selected_profile() is not None
        self._enable_button(getattr(self, "_manage_activate_btn", None), selected, "primary")
        self._enable_button(getattr(self, "_manage_remove_btn", None), selected, "danger")

    def _on_manage_activate(self) -> None:
        profile_id = self._manage_selected_profile()
        if profile_id is None:
            return
        profile = next((item for item in self.service.saved_profiles if item.profile_id == profile_id), None)
        if profile is None:
            self._render_manage()
            return
        if self._selected_game is None:
            self._selected_game = "rust"
        # Persistent activation requires the same informed acknowledgement.
        self._show_persistent_warning(lambda pid=profile_id: self._start_persistent_profile(pid))

    def _on_manage_remove(self) -> None:
        profile_id = self._manage_selected_profile()
        if profile_id is None:
            return
        profile = next((item for item in self.service.saved_profiles if item.profile_id == profile_id), None)
        name = profile.name if profile is not None else profile_id[:8]
        if not messagebox.askyesno(
            "Remove persistent profile?",
            f"Remove persistent profile '{name}'?\n\nA safety backup is saved first. The profile is removed from the library; backups stay available under Profile backups.",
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
        self._render_manage()

    def _on_manage_profile_backups(self) -> None:
        self._open_backup_manager()

    def _on_manage_cleaner_backups(self) -> None:
        self._refresh_cleaner_backups()
        self._open_cleaner_backups()

    def _refresh_flow_views(self) -> None:
        """Update visible flow pages after service state changed."""
        page = getattr(self, "current_page", None)
        try:
            if page == "home":
                self._render_home()
            elif page == "game":
                self._render_game()
            elif page == "manage":
                self._render_manage()
        except tk.TclError:
            pass
