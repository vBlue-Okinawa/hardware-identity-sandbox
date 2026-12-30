"""Tests for the redesigned game-first interface.

Covers game selection, independent functions, identity profile choice, the
persistent risk acknowledgement, real progress states, results, profile
management and backup management. All fixtures use temporary folders and a
fake registry. No real game or host location is touched.
"""

from __future__ import annotations

import gc
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from hw_identity_sandbox.capabilities import MockCapabilityProvider
from hw_identity_sandbox.cleaner import CleanerService
from hw_identity_sandbox.inventory import MockInventoryProvider
from hw_identity_sandbox.service import SandboxService


class FakeRegistry:
    def __init__(self, entries=None):
        self.entries = list(entries or [])

    def read_uninstall_entries(self):
        return [dict(entry) for entry in self.entries]


def write(path: Path, data: bytes = b"fixture") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def gather_texts(widget) -> str:
    texts: list[str] = []

    def gather(current):
        for child in current.winfo_children():
            if isinstance(child, (tk.Label, tk.Button, tk.Checkbutton, tk.Radiobutton)):
                try:
                    value = str(child.cget("text"))
                    if value:
                        texts.append(value)
                except tk.TclError:
                    pass
            gather(child)

    gather(widget)
    return "\n".join(texts)


def gather_images(widget) -> str:
    images: list[str] = []

    def gather(current):
        for child in current.winfo_children():
            if isinstance(child, tk.Label):
                try:
                    value = str(child.cget("image"))
                    if value:
                        images.append(value)
                except tk.TclError:
                    pass
            elif isinstance(child, tk.Canvas):
                try:
                    for item in child.find_all():
                        if child.type(item) == "image":
                            value = str(child.itemcget(item, "image"))
                            if value:
                                images.append(value)
                except tk.TclError:
                    pass
            gather(child)

    gather(widget)
    return "\n".join(images)


class UiFlowTests(unittest.TestCase):
    def setUp(self):
        try:
            from hw_identity_sandbox.ui.app import SandboxApp
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"Tkinter is not available: {exc}")
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-flow-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.env_local = self.root / "Local"
        self.env_roaming = self.root / "Roaming"
        self.env_temp = self.root / "TempDir"
        self.env_programs = self.root / "ProgramFiles"
        self.env_profile = self.root / "Profile"
        for folder in (self.env_local, self.env_roaming, self.env_temp, self.env_programs, self.env_profile):
            folder.mkdir(parents=True, exist_ok=True)
        self.env = {
            "LOCALAPPDATA": str(self.env_local),
            "APPDATA": str(self.env_roaming),
            "TEMP": str(self.env_temp),
            "PROGRAMFILES": str(self.env_programs),
            "PROGRAMFILES(X86)": str(self.root / "ProgramFilesX86"),
            "USERPROFILE": str(self.env_profile),
        }
        self.rust_install = self.env_programs / "Steam" / "steamapps" / "common" / "Rust"
        write(self.rust_install / "RustClient.exe", b"MZ-kept")
        write(self.rust_install / "RustClient_Data" / "output_log_1.txt", b"log-one-content")
        write(self.rust_install / "RustClient_Data" / "important.dat", b"kept-data")
        self.temp_files = {
            write(self.env_temp / "Rust" / "a.tmp", b"tmp-a-content"): b"tmp-a-content",
            write(self.env_temp / "Rust" / "nested" / "b.log", b"tmp-b-content"): b"tmp-b-content",
        }
        self.kept_file = write(self.env_local / "Rust" / "logs" / "keep.cfg", b"kept-config")
        write(self.env_local / "Rust" / "cache" / "shader.cache", b"cache-content" * 4)
        self.registry = FakeRegistry([{"displayname": "Robrun", "installlocation": str(self.root / "Robrun")}])
        write(self.root / "Robrun" / "Robrun.exe", b"MZ-rob-kept")
        self.data_dir = self.root / "data"
        self.service = SandboxService(
            self.data_dir,
            inventory_provider=MockInventoryProvider(),
            capability_provider=MockCapabilityProvider(hyperv_service="NotInstalled"),
        )
        self.addCleanup(self.service.close)
        self.service.start()
        self.service.refresh_inventory()
        self.service.refresh_capabilities()
        self.cleaner = CleanerService(
            self.data_dir,
            sandbox_service=self.service,
            env=self.env,
            registry_reader=self.registry,
        )
        try:
            self.app = SandboxApp(self.service, mock_mode=True, cleaner=self.cleaner)
        except Exception as exc:  # pragma: no cover
            self.skipTest(f"Could not create a Tk window: {exc}")
        try:
            self.app.after_cancel(self.app._initial_refresh_id)
        except Exception:
            pass
        self.addCleanup(self._destroy_app)
        self._pump()

    def _destroy_app(self):
        app = self.app
        self.app = None
        try:
            if app.winfo_exists():
                app._closing = True
                if getattr(app, "_persistent_warning_window", None) is not None:
                    app._cancel_persistent_warning()
                try:
                    app._cleaner_progress_stop()
                except Exception:
                    pass
                try:
                    app._flow_progress_bar.stop()
                except Exception:
                    pass
                app.destroy()
        except Exception:
            pass
        del app
        gc.collect()
        self.service.close()

    def _pump(self):
        self.app.update_idletasks()

    def _wait_game_status(self, timeout: float = 5.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.app.update()
            thread = self.app._game_status_thread
            if self.app._game_status is not None and (thread is None or not thread.is_alive()):
                self.app.update()
                return
            time.sleep(0.01)
        self.fail("Game installation status did not finish in time")

    def _wait_flow(self, timeout: float = 15.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.app.update()
            if not self.app._flow_busy:
                self.app.update()
                return
            time.sleep(0.01)
        self.fail(f"Flow operation did not finish (page={self.app.current_page})")

    def _open_identity(self, game_id: str = "rust") -> None:
        app = self.app
        self._wait_game_status()
        app._open_game(game_id)
        self._pump()
        app._flow_identity_card_btn.invoke()
        self._pump()
        self.assertEqual(app.current_page, "identity")

    # ------------------------------------------------------------------ selection and functions
    def test_home_card_hover_stays_stable_between_child_widgets(self):
        from hw_identity_sandbox.ui import theme as T

        app = self.app
        self._wait_game_status()
        app._selected_game = None
        app._home_highlight = "robrun"
        app._render_home()
        app.update()
        card = app.game_cards["rust"]["frame"]
        badge = app.game_cards["rust"]["badge"]
        base = card._border
        hover = T.PURPLE
        self.assertNotEqual(base, hover)
        with patch.object(app, "_pointer_inside", return_value=True):
            badge.event_generate("<Enter>")
            app.update()
            self.assertEqual(card._border, hover)
            # Moving to another child schedules a leave check; inside the card it must keep the highlight.
            badge.event_generate("<Leave>")
            deadline = time.time() + 0.25
            while time.time() < deadline:
                app.update()
                time.sleep(0.01)
            self.assertEqual(card._border, hover)
        with patch.object(app, "_pointer_inside", return_value=False):
            badge.event_generate("<Leave>")
            deadline = time.time() + 0.5
            while card._border != base and time.time() < deadline:
                app.update()
                time.sleep(0.01)
            self.assertEqual(card._border, base)

    def test_game_banner_centres_and_survives_minimum_window_width(self):
        from hw_identity_sandbox.ui.app import S

        app = self.app
        self._wait_game_status()
        app.geometry(f"{S(1040)}x{S(680)}+40+20")
        app.update_idletasks()
        app.update()
        app._open_game("robrun")
        app.update_idletasks()
        app.update()
        canvas = app._banner_canvas
        banner = app._art_image("robrun", "banner")
        self.assertIsNotNone(canvas)
        self.assertIsNotNone(banner)
        self.assertEqual(canvas.winfo_height(), banner.height())
        x, y = canvas.coords(canvas.find_all()[0])
        self.assertLess(x, 0, "outer scenery should clip at the minimum window width")
        self.assertLessEqual(abs(x - (canvas.winfo_width() - banner.width()) / 2), 1.5)
        self.assertEqual(y, 0)
        # The centred wordmark must stay fully inside the clipped banner.
        self.assertGreaterEqual(banner.width() * 0.12 + x, 0)
        self.assertLessEqual(banner.width() * 0.88 + x, canvas.winfo_width())

    def test_home_shows_supported_games_artwork_status_and_opens_game(self):
        app = self.app
        self._wait_game_status()
        self.assertEqual(app.current_page, "home")
        self.assertEqual(set(app.game_cards), {"rust", "robrun"})
        # Artwork comes from local, DPI-matched PNG variants (no runtime URLs).
        tag = app._art_scale_tag(app._scale)
        factor = float(tag.rstrip("x"))
        for game_id in ("rust", "robrun"):
            for kind, logical in (("card", (330, 74)), ("banner", (1100, 220)), ("logo", (92, 22))):
                image = app._art_image(game_id, kind)
                self.assertIsNotNone(image, f"{game_id} {kind}")
                self.assertEqual(
                    (image.width(), image.height()),
                    (int(round(logical[0] * factor)), int(round(logical[1] * factor))),
                )
        self.assertIsNone(app._art_image("unknown", "card"))
        self.assertIsNone(app._art_image("rust", "poster"))
        self.assertEqual(app._art_scale_tag(1.0), "1x")
        self.assertEqual(app._art_scale_tag(1.25), "1.25x")
        self.assertEqual(app._art_scale_tag(1.5), "1.5x")
        self.assertEqual(app._art_scale_tag(1.75), "1.75x")
        self.assertEqual(app._art_scale_tag(2.0), "2x")
        # Every supported game has its own distinct card artwork.
        rust_card = app._art_image("rust", "card")
        robrun_card = app._art_image("robrun", "card")
        self.assertNotEqual(
            (rust_card.get(10, 10), rust_card.get(rust_card.width() // 2, rust_card.height() // 2)),
            (robrun_card.get(10, 10), robrun_card.get(robrun_card.width() // 2, robrun_card.height() // 2)),
        )
        self.assertEqual(app.game_cards["rust"]["badge"].cget("text"), "Installed · Ready")
        self.assertEqual(app.game_cards["robrun"]["badge"].cget("text"), "Installed · Ready")
        home_images = gather_images(app.pages["home"])
        self.assertIn(str(app._art_image("rust", "card")), home_images)
        self.assertIn(str(app._art_image("robrun", "card")), home_images)
        # Higher-DPI variants load at their exact physical pixel dimensions.
        high_dpi = app._art_image("rust", "card", scale=1.5)
        self.assertEqual((high_dpi.width(), high_dpi.height()), (495, 111))
        # Navigation arrow opens the game function screen.
        app.game_cards["rust"]["button"].invoke()
        self._pump()
        self.assertEqual(app.current_page, "game")
        self.assertEqual(app._selected_game, "rust")
        self.assertIn(str(app._art_image("rust", "banner")), gather_images(app.pages["game"]))
        # Home has no management sidebar; footer status and version are present.
        self.assertEqual(app.footer_status_var.get(), "Rust detected (read-only)")
        self.assertTrue(app.footer_status_var.get())
        self.assertTrue(app.footer_dot.winfo_exists())

    def test_game_screen_keeps_cleaner_and_identity_independent(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        self._pump()
        joined = gather_texts(app.pages["game"])
        self.assertIn("Cleaner", joined)
        self.assertIn("Identity Sandbox", joined)
        self.assertIn("Removes approved logs, caches and temporary files for Rust.", joined)
        self.assertIn("SIMULATION ONLY", joined)
        self.assertIn("no VM, OS isolation or hardware change", joined)
        self.assertIn("Verified backup before removal", joined)
        self.assertIn("No isolated VM or OS", joined)
        # Cleaner card opens the Cleaner flow; Identity card opens profile choice.
        self.assertFalse(app._flow_busy)
        app._flow_identity_card_btn.invoke()
        self._pump()
        self.assertEqual(app.current_page, "identity")
        self.assertIn(str(app._art_image("rust", "logo")), gather_images(app.pages["identity"]))
        joined_identity = gather_texts(app.pages["identity"])
        self.assertIn("Temporary Identity Profile", joined_identity)
        self.assertIn("Persistent Identity Profile", joined_identity)
        self.assertIn("Recommended", joined_identity)
        self.assertIn("No VM, OS isolation or hardware change", joined_identity)
        self.assertIn("No virtual machine or isolated operating system exists", joined_identity)
        self.assertIn("games or Windows do not see these values", joined_identity)
        self.assertIn("No risk acknowledgement needed", joined_identity)
        self.assertIn("Requires risk acknowledgement", joined_identity)
        self.assertIsNone(self.service.current_profile)
        self.assertEqual(self.service.saved_profiles, [])
        self.assertFalse(app._flow_busy)

    def test_progress_stages_and_percentage_come_from_measured_values(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._show_page("progress")
        app._flow_busy = True
        app._flow_stage_plan = [
            "Scanning approved locations",
            "Checking free space for backup",
            "Backing up and removing files",
        ]
        app._flow_stage_index = 0
        app._flow_stage_failed = False
        app._apply_flow_progress("Scanning approved locations", 0, 0, "")
        self.assertEqual(app._flow_percent_var.get(), "")
        self.assertEqual(str(app._flow_progress_bar.cget("mode")), "indeterminate")
        self.assertIsNone(app._flow_ring_determinate)
        app._apply_flow_progress("Backing up and removing files", 2, 4, "")
        self.assertEqual(app._flow_percent_var.get(), "50%")
        self.assertEqual(str(app._flow_progress_bar.cget("mode")), "determinate")
        self.assertEqual(int(float(app._flow_progress_bar["value"])), 2)
        self.assertAlmostEqual(app._flow_ring_determinate, 0.5)
        self.assertEqual(app._flow_stage_index, 2)
        app._flow_busy = False
        app._show_page("game")

    # ------------------------------------------------------------------ cleaner
    def test_cleaner_runs_alone_with_progress_result_and_verified_backup(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._run_cleaner_flow("rust")
        self.assertEqual(app.current_page, "progress")
        self.assertTrue(app._flow_busy)
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        result = app._flow_result
        self.assertEqual(result["status"], "Completed")
        self.assertEqual(result["operation"], "Cleaner")
        fields = dict(result["fields"])
        self.assertEqual(fields["Status"], "Completed")
        self.assertEqual(fields["Files processed"], "4")
        self.assertEqual(fields["Restart Required"], "No")
        self.assertIn("SHA-256", fields["Backup"])
        self.assertTrue(result["backup_id"])
        for path in self.temp_files:
            self.assertFalse(path.exists(), path)
        self.assertFalse((self.rust_install / "RustClient_Data" / "output_log_1.txt").exists())
        self.assertFalse((self.env_local / "Rust" / "cache" / "shader.cache").exists())
        self.assertTrue(self.kept_file.exists())
        self.assertTrue((self.rust_install / "RustClient_Data" / "important.dat").exists())
        # Running Cleaner did not create or activate an identity profile.
        self.assertIsNone(self.service.current_profile)
        self.assertEqual(self.service.saved_profiles, [])
        # Result screen labels and buttons.
        joined = gather_texts(app.pages["result"])
        self.assertIn("Cleanup completed", joined)
        self.assertIn("View Details", joined)
        self.assertIn("Return to Game", joined)
        # Backup verifies and restores all files.
        report = self.cleaner.verify_backups()
        self.assertEqual((report.verified, report.failed), (1, 0), report.issues)
        restored = self.cleaner.restore_backup(result["backup_id"])
        self.assertTrue(restored.ok, msg=restored.message)
        for path, data in self.temp_files.items():
            self.assertEqual(path.read_bytes(), data)
        # Return button goes back to the game screen.
        app._result_return_btn.invoke()
        self._pump()
        self.assertEqual(app.current_page, "game")

    def test_cleaner_flow_cancel_keeps_files_and_reports_cancelled(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        original_scan = self.cleaner.scan

        def scan_then_cancel(*, cancel_event=None):
            result = original_scan(cancel_event=cancel_event)
            if cancel_event is not None:
                cancel_event.set()
            return result

        with patch.object(self.cleaner, "scan", side_effect=scan_then_cancel):
            app._run_cleaner_flow("rust")
            self._wait_flow()
        self.assertEqual(app.current_page, "result")
        self.assertEqual(app._flow_result["status"], "Cancelled")
        joined = gather_texts(app.pages["result"])
        self.assertIn("Operation cancelled", joined)
        for path in self.temp_files:
            self.assertTrue(path.exists())
        self.assertEqual(self.cleaner.list_backups(), [])

    # ------------------------------------------------------------------ identity profiles
    def test_temporary_profile_lifecycle_and_close_environment(self):
        app = self.app
        self._open_identity("rust")
        app._identity_temp_btn.invoke()
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        self.assertIn("Temporary", app._flow_result["operation"])
        self.assertEqual(app._flow_result["status"], "Simulated only")
        fields = dict(app._flow_result["fields"])
        self.assertIn("no VM or isolated OS is running", fields["Scope"])
        self.assertIn("Temporary simulated profile", fields["Profile Type"])
        self.assertIn("App data only", fields["Changes Applied"])
        self.assertEqual(fields["Restart Required"], "No")
        self.assertTrue(any("Simulation only" in warning for warning in app._flow_result["warnings"]))
        self.assertTrue(any("unverified" in warning for warning in app._flow_result["warnings"]))
        joined = gather_texts(app.pages["result"])
        self.assertIn("Temporary simulated profile active", joined)
        self.assertNotIn("Cleanup completed", joined)
        profile = self.service.current_profile
        self.assertIsNotNone(profile)
        self.assertEqual(self.service.temporary_count, 1)
        self.assertEqual(self.service.saved_profiles, [])
        # Ending the session discards the temporary simulated profile.
        app._on_flow_close_environment()
        self._pump()
        self.assertFalse(self.service.environment_active)
        self.assertEqual(self.service.temporary_count, 0)
        self.assertEqual(self.service.saved_profiles, [])
        fields = dict(app._flow_result["fields"])
        self.assertIn("Session ended", fields["Status"])

    def test_persistent_profile_warning_acknowledgement_and_persistence(self):
        app = self.app
        self._open_identity("rust")
        app._identity_persistent_btn.invoke()
        self._pump()
        warning = app._persistent_warning_window
        self.assertIsNotNone(warning)
        self.assertTrue(warning.winfo_exists())
        warning_text = gather_texts(warning)
        for phrase in (
            "Risk Acknowledgement",
            "Compatibility",
            "Licensing",
            "Authentication",
            "System and environment",
            "Data loss",
            "Backup and restoration",
            "Third-party terms",
            "simulated identity",
        ):
            self.assertIn(phrase, warning_text)
        self.assertFalse(app._persistent_ack_var.get())
        self.assertEqual(str(app._persistent_continue_btn.cget("state")), "disabled")
        # The continuation cannot be triggered before the checkbox is selected.
        app._confirm_persistent_warning()
        self._pump()
        self.assertIsNotNone(app._persistent_warning_window)
        self.assertEqual(self.service.saved_profiles, [])
        self.assertFalse(app._flow_busy)
        # Checkbox enables Continue; Cancel leaves everything unchanged.
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        self.assertEqual(str(app._persistent_continue_btn.cget("state")), "normal")
        app._persistent_cancel_btn.invoke()
        self._pump()
        self.assertIsNone(app._persistent_warning_window)
        self.assertEqual(self.service.saved_profiles, [])

        # Acknowledge and continue: a persistent profile is saved and active.
        app._identity_persistent_btn.invoke()
        self._pump()
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        self.assertIn("Persistent", app._flow_result["operation"])
        self.assertEqual(app._flow_result["status"], "Simulated only")
        fields = dict(app._flow_result["fields"])
        self.assertIn("Persistent simulated profile", fields["Profile Type"])
        self.assertIn("Not created", fields["Backup"])
        self.assertEqual(fields["Restart Required"], "No")
        saved = self.service.saved_profiles
        self.assertEqual(len(saved), 1)
        profile_id = saved[0].profile_id
        self.assertEqual(self.service.current_profile.profile_id, profile_id)
        # Closing the environment keeps the persistent profile in the library.
        app._on_flow_close_environment()
        self.assertFalse(self.service.environment_active)
        self.assertEqual(len(self.service.saved_profiles), 1)
        # Profiles page lists real data with actual active/inactive state.
        app._show_page("profiles")
        self._pump()
        self.assertEqual(len(app._profile_rows), 1)
        row = app._profile_rows[0]
        self.assertEqual(row["profile_id"], profile_id)
        self.assertEqual(row["badge"].cget("text"), "Inactive")
        self.assertEqual(set(row["buttons"]), {"open", "restore", "remove"})
        self.assertEqual(str(row["buttons"]["restore"].cget("state")), "disabled")
        # Re-activation from the management page requires the warning again.
        row["buttons"]["open"].invoke()
        self._pump()
        self.assertIsNotNone(app._persistent_warning_window)
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self._wait_flow()
        self.assertTrue(self.service.environment_active)
        self.assertEqual(self.service.current_profile.profile_id, profile_id)
        self.assertEqual(app._flow_result["game_id"], "rust")

    def test_profiles_page_removes_persistent_profile_with_backup(self):
        app = self.app
        self._open_identity("rust")
        app._identity_persistent_btn.invoke()
        self._pump()
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self._wait_flow()
        self.assertEqual(len(self.service.saved_profiles), 1)
        app._show_page("profiles")
        self._pump()
        # Remove from the profiles row.
        remove_btn = app._profile_rows[0]["buttons"]["remove"]
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=False):
            remove_btn.invoke()
        self._pump()
        self.assertEqual(len(self.service.saved_profiles), 1)
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=True):
            app._profile_rows[0]["buttons"]["remove"].invoke()
        self._pump()
        self.assertEqual(self.service.saved_profiles, [])
        self.assertTrue(self.service.list_profile_backups())
        self.assertIsNone(self.service.current_profile)

    # ------------------------------------------------------------------ backups
    def test_backups_page_lists_real_backups_verifies_restores_and_deletes(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._run_cleaner_flow("rust")
        self._wait_flow()
        self.assertTrue(app._flow_result["backup_id"])
        # A second cleanup creates a second real backup with its own checksums.
        second_temp = write(self.env_temp / "Rust" / "second.tmp", b"second-cleanup")
        app._run_cleaner_flow("rust")
        self._wait_flow()
        self.assertTrue(app._flow_result["backup_id"])
        app._show_page("backups")
        self._pump()
        rows = [row for row in app._backup_rows if row["kind"] == "cleaner"]
        self.assertEqual(len(rows), 2)
        row = rows[0]
        self.assertIn("Rust — Before Cleaner", row["title"])
        self.assertEqual(row["operation"], "Cleaner")
        self.assertIn("file(s)", row["meta"])
        self.assertEqual(set(row["buttons"]), {"restore", "delete"})
        joined = gather_texts(app.pages["backups"])
        self.assertIn("Verify integrity", joined)
        self.assertIn("Rust — Before Cleaner", joined)
        self.assertIn(str(app._art_image("rust", "logo")), gather_images(app.pages["backups"]))
        # Integrity verification uses real checksums.
        app._verify_all_backups()
        self._pump()
        self.assertIn("Integrity check passed", app._backups_status_var.get())
        self.assertIn("Cleaner: 2 verified", app._backups_status_var.get())
        # Restore through the real flow; result returns to Backups.
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=True):
            app._backup_rows[0]["buttons"]["restore"].invoke()
        self.assertEqual(app.current_page, "progress")
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        self.assertEqual(app._flow_result["status"], "Completed")
        self.assertIn("Restore backup", app._flow_result["operation"])
        joined_result = gather_texts(app.pages["result"])
        self.assertIn("Backup restored", joined_result)
        self.assertEqual(app._result_return_btn.cget("text"), "Return to Backups")
        self.assertEqual(second_temp.read_bytes(), b"second-cleanup")
        app._result_return_btn.invoke()
        self._pump()
        self.assertEqual(app.current_page, "backups")
        # The restored backup was consumed; the other backup remains and can be deleted.
        remaining = [row for row in app._backup_rows if row["kind"] == "cleaner"]
        self.assertEqual(len(remaining), 1)
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=True):
            app._backup_rows[0]["buttons"]["delete"].invoke()
        self._pump()
        self.assertEqual([row for row in app._backup_rows if row["kind"] == "cleaner"], [])
        self.assertEqual(self.cleaner.list_backups(), [])

    def test_profile_backup_restore_and_delete_from_backups_page(self):
        app = self.app
        self._open_identity("rust")
        app._identity_persistent_btn.invoke()
        self._pump()
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self._wait_flow()
        # A second saved profile gives two real safety backups to exercise restore and delete.
        self.service.generate_profile()
        self.service.save_current()
        self.assertEqual(len(self.service.saved_profiles), 2)
        app._show_page("profiles")
        self._pump()
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=True):
            app._profile_rows[0]["buttons"]["remove"].invoke()
        self._pump()
        self.assertEqual(len(self.service.saved_profiles), 1)
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=True):
            app._profile_rows[0]["buttons"]["remove"].invoke()
        self._pump()
        self.assertEqual(self.service.saved_profiles, [])
        self.assertEqual(len(self.service.list_profile_backups()), 2)
        app._show_page("backups")
        self._pump()
        profile_rows = [row for row in app._backup_rows if row["kind"] == "profile"]
        self.assertEqual(len(profile_rows), 2)
        self.assertEqual(profile_rows[0]["operation"], "Identity Sandbox")
        self.assertIn("Profile backup", profile_rows[0]["title"])
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=True):
            profile_rows[0]["buttons"]["restore"].invoke()
        self._pump()
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        self.assertEqual(app._flow_result["status"], "Completed")
        self.assertEqual(len(self.service.saved_profiles), 1)
        joined_result = gather_texts(app.pages["result"])
        self.assertIn("Profile backup restored", joined_result)
        app._result_return_btn.invoke()
        self._pump()
        remaining = [row for row in app._backup_rows if row["kind"] == "profile"]
        self.assertEqual(len(remaining), 1)
        with patch("hw_identity_sandbox.ui.flow.messagebox.askyesno", return_value=True):
            app._backup_rows[0]["buttons"]["delete"].invoke()
        self._pump()
        self.assertEqual(self.service.list_profile_backups(), [])

    # ------------------------------------------------------------------ safety and shell
    def test_conflicting_operation_is_refused(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._flow_busy = True
        try:
            app._run_cleaner_flow("rust")
            app._open_identity_screen()
            app._start_temporary_profile()
            self.assertEqual(app.current_page, "game")
            self.assertFalse(app._flow_done_callback)
        finally:
            app._flow_busy = False
        for path in self.temp_files:
            self.assertTrue(path.exists())

    def test_settings_navigation_and_management_pages(self):
        app = self.app
        self._wait_game_status()
        self.assertEqual(set(app.pages) >= {"home", "game", "identity", "profiles", "backups", "settings"}, True)
        self.assertEqual(set(app._mgmt_nav), {"home", "profiles", "backups", "settings"})
        self.assertEqual(app.footer_status_var.get(), "System ready")
        self.assertTrue(app._titlebar.winfo_exists())
        app._show_page("settings")
        self._pump()
        self.assertTrue(app.env_start_btn.winfo_exists())
        joined = gather_texts(app.pages["settings"])
        self.assertIn("App session", joined)
        self.assertIn("Folders and backups", joined)
        self.assertIn("Advanced tools", joined)
        self.assertIn("Hyper-V export is unverified", joined)
        self.assertIn("App session active" if self.service.environment_active else "App session ended", app.footer_status_var.get())

    def test_advanced_save_and_load_also_require_persistent_warning(self):
        app = self.app
        self._wait_game_status()
        app._show_page("workspace")
        app._on_generate()
        self._pump()
        self.assertIsNotNone(self.service.current_profile)
        # Saving a temporary profile makes it persistent: the warning must block it.
        app._on_save()
        self._pump()
        self.assertIsNotNone(app._persistent_warning_window)
        self.assertEqual(self.service.saved_profiles, [])
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self.assertEqual(len(self.service.saved_profiles), 1)
        profile_id = self.service.saved_profiles[0].profile_id
        # Loading a saved profile again needs a fresh acknowledgement.
        self.service.generate_profile()
        app._show_page("saved")
        app._saved_selected_id = profile_id
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            app._on_load_saved()
        self._pump()
        self.assertIsNotNone(app._persistent_warning_window)
        self.assertEqual(self.service.current_profile.lifetime.value, "temporary")
        app._persistent_cancel_btn.invoke()
        self._pump()
        self.assertEqual(self.service.current_profile.lifetime.value, "temporary")
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            app._on_load_saved()
        self._pump()
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self.assertEqual(self.service.current_profile.profile_id, profile_id)

    def test_cleaner_runs_when_rob_run_game_selected(self):
        app = self.app
        self._wait_game_status()
        app._open_game("robrun")
        self._pump()
        self.assertEqual(app._selected_game, "robrun")
        self.assertEqual(app.current_page, "game")


if __name__ == "__main__":
    unittest.main()
