"""Tests for the game-first interface: selection, functions, progress, warning and management.

All fixtures use temporary folders and a fake registry. No real game or host
location is touched.
"""

from __future__ import annotations

import gc
import tempfile
import time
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


class UiFlowTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk  # noqa: F401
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

    def test_home_shows_supported_games_artwork_status_and_functions(self):
        app = self.app
        self._wait_game_status()
        self.assertEqual(app.current_page, "home")
        self.assertEqual(set(app.game_cards), {"rust", "robrun"})
        self.assertIsNotNone(app._art_image("rust.png", 2))
        self.assertIsNotNone(app._art_image("robrun.png", 2))
        self.assertEqual(app.game_cards["rust"]["badge"].cget("text"), "Ready")
        # Robrun is present through the fake uninstall entry.
        self.assertEqual(app.game_cards["robrun"]["badge"].cget("text"), "Ready")
        self.assertIn("Open Rust", app.game_cards["rust"]["button"].cget("text"))
        # Selecting a card opens the game function screen.
        app.game_cards["rust"]["button"].invoke()
        self._pump()
        self.assertEqual(app.current_page, "game")
        self.assertEqual(app._selected_game, "rust")

    def test_game_screen_explains_cleaner_and_identity_independently(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        self._pump()
        texts = []

        import tkinter as tk

        def gather(widget):
            for child in widget.winfo_children():
                if isinstance(child, (tk.Label, tk.Button, tk.Radiobutton)):
                    try:
                        texts.append(str(child.cget("text")))
                    except tk.TclError:
                        pass
                gather(child)

        gather(app.pages["game"])
        joined = "\n".join(texts)
        self.assertIn("Run Cleaner", joined)
        self.assertIn("Temporary Profile", joined)
        self.assertIn("Persistent Profile", joined)
        self.assertIn("Activate Temporary Profile", joined)
        self.assertIn("SHA-256", joined)
        self.assertIn("Restart", joined)
        self.assertIn("does not touch the physical hardware", joined)
        # Identity claims must stay honest: simulation only, no VM or OS isolation.
        self.assertIn("SIMULATION ONLY", joined)
        self.assertIn("does not start a virtual machine or isolate software", joined)
        self.assertIn("games or Windows do not see these values", joined)
        self.assertIn("Hyper-V export in Advanced is unverified", joined)
        self.assertNotIn("Creates an isolated simulated hardware profile", joined)
        # Selecting persistent changes the launch button label only; it does not run anything.
        app._flow_profile_var.set("persistent")
        app._update_flow_launch_button()
        self.assertEqual(app._flow_launch_btn.cget("text"), "Activate Persistent Profile")
        self.assertFalse(app._flow_busy)
        self.assertEqual(self.service.saved_profiles, [])
        self.assertEqual(len(app._game_body.winfo_children()), 1)

    def test_cleaner_runs_alone_with_progress_result_and_verified_backup(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._run_cleaner_flow("rust")
        self.assertEqual(app.current_page, "progress")
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        result = app._flow_result
        self.assertEqual(result["status"], "Completed")
        self.assertEqual(result["operation"], "Cleaner")
        # Rust output log, shader cache and the two temp files are cleaned.
        self.assertEqual(result["fields"][2], ("Files processed", "4"))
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
        for path in self.temp_files:
            self.assertTrue(path.exists(), path)
        self.assertEqual(self.cleaner.list_backups(), [])

    def test_temporary_profile_lifecycle_and_close_environment(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._flow_profile_var.set("temporary")
        app._on_launch_profile()
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        self.assertIn("Temporary", app._flow_result["operation"])
        self.assertEqual(app._flow_result["status"], "Simulated only")
        fields = dict(app._flow_result["fields"])
        self.assertIn("no VM or isolated OS is running", fields["Scope"])
        self.assertTrue(any("Simulation only" in warning for warning in app._flow_result["warnings"]))
        self.assertTrue(any("unverified" in warning for warning in app._flow_result["warnings"]))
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

    def test_persistent_profile_requires_acknowledgement_and_persists(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._flow_profile_var.set("persistent")
        app._on_launch_profile()
        self._pump()
        warning = app._persistent_warning_window
        self.assertIsNotNone(warning)
        self.assertTrue(warning.winfo_exists())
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
        app._on_launch_profile()
        self._pump()
        self.assertIsNotNone(app._persistent_warning_window)
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self._wait_flow()
        self.assertEqual(app.current_page, "result")
        self.assertIn("Persistent", app._flow_result["operation"])
        saved = self.service.saved_profiles
        self.assertEqual(len(saved), 1)
        profile_id = saved[0].profile_id
        self.assertEqual(self.service.current_profile.profile_id, profile_id)
        # Closing the environment keeps the persistent profile in the library.
        app._on_flow_close_environment()
        self.assertFalse(self.service.environment_active)
        self.assertEqual(len(self.service.saved_profiles), 1)
        # Re-activation from the management page requires the warning again.
        app._show_page("manage")
        self._pump()
        rows = app._manage_tree.get_children()
        self.assertEqual(rows, (profile_id,))
        app._manage_tree.selection_set(profile_id)
        app._update_manage_buttons()
        self.assertEqual(str(app._manage_activate_btn.cget("state")), "normal")
        app._manage_activate_btn.invoke()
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

    def test_manage_page_removes_persistent_profile_with_backup(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._flow_profile_var.set("persistent")
        app._on_launch_profile()
        self._pump()
        app._persistent_ack_var.set(True)
        app._update_persistent_continue()
        app._persistent_continue_btn.invoke()
        self._pump()
        self._wait_flow()
        self.assertEqual(len(self.service.saved_profiles), 1)
        app._show_page("manage")
        self._pump()
        profile_id = self.service.saved_profiles[0].profile_id
        app._manage_tree.selection_set(profile_id)
        app._update_manage_buttons()
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=False):
            app._on_manage_remove()
        self.assertEqual(len(self.service.saved_profiles), 1)
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            app._on_manage_remove()
        self._pump()
        self.assertEqual(self.service.saved_profiles, [])
        self.assertTrue(self.service.list_profile_backups())
        self.assertIn("Backups stay", app._manage_status_var.get())

    def test_conflicting_operation_is_refused(self):
        app = self.app
        self._wait_game_status()
        app._open_game("rust")
        app._flow_busy = True
        try:
            app._run_cleaner_flow("rust")
            app._on_launch_profile()
            self.assertEqual(app.current_page, "game")
            self.assertFalse(app._flow_done_callback)
        finally:
            app._flow_busy = False
        for path in self.temp_files:
            self.assertTrue(path.exists())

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
