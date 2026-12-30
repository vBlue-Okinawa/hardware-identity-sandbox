"""Tkinter smoke test. It can skip on machines without an interactive desktop."""

import gc
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from hw_identity_sandbox.capabilities import MockCapabilityProvider
from hw_identity_sandbox.backup_crypto import encryption_available, passphrase_encryption_available
from hw_identity_sandbox.cleaner import GROUP_RUST, CleanerService
from hw_identity_sandbox.inventory import MockInventoryProvider
from hw_identity_sandbox.errors import StorageError
from hw_identity_sandbox.service import SandboxService


class _EmptyRegistry:
    def read_uninstall_entries(self):
        return []


def _write_fixture(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class UiSmokeTests(unittest.TestCase):
    def setUp(self):
        try:
            import tkinter as tk  # noqa: F401
            from hw_identity_sandbox.ui.app import SandboxApp
        except Exception as exc:  # pragma: no cover - depends on Tk availability
            self.skipTest(f"Tkinter is not available: {exc}")
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-ui-")
        self.addCleanup(self._temp.cleanup)
        root = Path(self._temp.name)
        data_dir = root / "data"
        self.env_local = root / "Local"
        self.env_roaming = root / "Roaming"
        self.env_temp = root / "TempDir"
        self.env_programs = root / "ProgramFiles"
        for folder in (self.env_local, self.env_roaming, self.env_temp, self.env_programs):
            folder.mkdir(parents=True, exist_ok=True)
        self.env = {
            "LOCALAPPDATA": str(self.env_local),
            "APPDATA": str(self.env_roaming),
            "TEMP": str(self.env_temp),
            "PROGRAMFILES": str(self.env_programs),
            "PROGRAMFILES(X86)": str(root / "ProgramFilesX86"),
            "USERPROFILE": str(root / "Profile"),
        }
        self.service = SandboxService(
            data_dir,
            inventory_provider=MockInventoryProvider(),
            capability_provider=MockCapabilityProvider(hyperv_service="NotInstalled"),
        )
        self.addCleanup(self.service.close)
        self.service.start()
        self.service.refresh_inventory()
        self.service.refresh_capabilities()
        self.cleaner = CleanerService(
            data_dir,
            sandbox_service=self.service,
            env=self.env,
            registry_reader=_EmptyRegistry(),
        )
        try:
            self.app = SandboxApp(self.service, mock_mode=True, cleaner=self.cleaner)
        except Exception as exc:  # pragma: no cover - e.g. no display
            self.skipTest(f"Could not create a Tk window: {exc}")
        self.app.after_cancel(self.app._initial_refresh_id)
        self.addCleanup(self._destroy_app)
        self.app.update_idletasks()

    def _destroy_app(self):
        app = self.app
        self.app = None
        try:
            if app.winfo_exists():
                app._closing = True
                try:
                    app._cleaner_progress_stop()
                except Exception:
                    pass
                app.destroy()
        except Exception:
            pass
        # Tk Variables call Tcl from __del__. Collect them on the main thread;
        # if a later cleaner worker thread collects them, the Tcl call blocks.
        del app
        gc.collect()
        self.service.close()

    def _pump(self):
        self.app.update_idletasks()

    def _maybe_consent(self, action):
        """Run a persistent-profile activation and pass the risk warning if shown."""
        action()
        self._pump()
        app = self.app
        window = getattr(app, "_persistent_warning_window", None)
        if window is not None and window.winfo_exists():
            self.assertEqual(str(app._persistent_continue_btn.cget("state")), "disabled")
            app._persistent_ack_var.set(True)
            app._update_persistent_continue()
            app._persistent_continue_btn.invoke()
            self._pump()

    def _wait_cleaner(self, timeout: float = 20.0) -> None:
        import sys
        import threading
        import traceback

        deadline = time.time() + timeout
        while time.time() < deadline:
            self.app.update()
            if not self.app._cleaner_busy and self.app._cleaner_plan is not None:
                return
            time.sleep(0.01)
        frames = sys._current_frames()
        stacks = []
        for thread in threading.enumerate():
            if thread.ident == threading.get_ident() or thread.ident not in frames:
                continue
            chain = " < ".join(
                f"{Path(entry.filename).name}:{entry.lineno}:{entry.name}"
                for entry in traceback.extract_stack(frames[thread.ident])[-6:]
            )
            stacks.append(f"{thread.name}[{chain}]")
        self.fail(
            "Cleaner operation did not finish in time "
            f"(busy={self.app._cleaner_busy}, status={self.app.cleaner_status_var.get()!r}, "
            f"threads={stacks})."
        )

    def test_mock_workspace_generate_save_load_and_pages(self):
        app = self.app
        self._pump()
        # Physical rows come from mock data and are marked read-only.
        physical_rows = app.physical_tree.get_children()
        self.assertGreaterEqual(len(physical_rows), 8)
        self.assertIn("Mock data", app.physical_subtitle_var.get())
        self.assertEqual(app.sim_tree.get_children(), ())
        self.assertIn("No simulated profile", app.empty_title_var.get())
        self.assertEqual(str(app.generate_btn["state"]), "normal")
        self.assertEqual(str(app.save_btn["state"]), "disabled")
        self.assertEqual(str(app.export_btn["state"]), "disabled")

        # Generate a temporary simulated profile.
        app._on_generate()
        self._pump()
        profile = self.service.current_profile
        self.assertIsNotNone(profile)
        self.assertEqual(len(app.sim_tree.get_children()), 8)
        self.assertEqual(app.sim_title_var.get(), profile.name)
        self.assertIn("Temporary profile", app.lifetime_var.get())
        self.assertEqual(str(app.save_btn["state"]), "normal")
        self.assertEqual(str(app.export_btn["state"]), "normal")
        self.assertEqual(app.name_var.get(), profile.name)
        self.assertTrue(app.tpm_var.get())
        self.assertNotEqual(app.toast_var.get(), "")
        values = [app.sim_tree.item(iid, "values")[1] for iid in app.sim_tree.get_children()]
        self.assertIn(profile.board_serial, values)
        self.assertIn(profile.mac_addresses[0], values)

        # Saved page is empty while the profile is temporary.
        app._show_page("saved")
        self._pump()
        self.assertEqual(app.saved_tree.get_children(), ())
        self.assertIn("No saved profile selected", app.saved_detail_text.get("1.0", "end"))
        self.assertEqual(str(app.load_saved_btn["state"]), "disabled")

        # Save it, then it appears in the library.
        app._show_page("workspace")
        self._maybe_consent(app._on_save)
        self._pump()
        self.assertEqual(self.service.temporary_count, 0)
        self.assertEqual(len(self.service.saved_profiles), 1)
        self.assertIn("Saved profile", app.lifetime_var.get())
        self.assertIn("persists across restarts", app.lifetime_var.get())
        app._show_page("saved")
        self._pump()
        self.assertEqual(app.saved_tree.get_children(), (self.service.saved_profiles[0].profile_id,))
        self.assertEqual(app.saved_tree.selection(), (self.service.saved_profiles[0].profile_id,))
        self.assertIn(self.service.saved_profiles[0].board_serial, app.saved_detail_text.get("1.0", "end"))

        # Compatibility page shows checks, including a warning for missing Hyper-V.
        app._show_page("compatibility")
        self._pump()
        check_rows = app.compat_tree.get_children()
        self.assertGreaterEqual(len(check_rows), 6)
        self.assertIn("NOT READY", app.compat_tpm_badge_var.get())
        self.assertIn("Works with limits", app.compat_overall_var.get())
        # One warning for the missing Hyper-V platform and one for the vTPM plan that depends on it.
        self.assertIn("WARN 2", app.compat_counts_var.get())

        # Diagnostics page shows the report and recent activity.
        app._show_page("diagnostics")
        self._pump()
        report = app.diag_report_text.get("1.0", "end")
        self.assertIn("diagnostic report", report.lower())
        self.assertIn("Source: mock host", report)
        self.assertNotIn("PHY-MB-4D9A2C71E0B8", report)
        self.assertIn("Generated temporary simulated profile", app.diag_log_text.get("1.0", "end"))

        # Toggle vTPM off and back on through the UI handler.
        app._show_page("workspace")
        app.tpm_var.set(False)
        app._on_tpm_toggle()
        self._pump()
        self.assertFalse(self.service.current_profile.tpm.enabled)
        self.assertTrue(self.service.current_dirty)
        self.assertIn("unsaved", app.lifetime_var.get())
        self.assertEqual(app.save_btn.cget("text"), "Save changes")
        self.assertEqual(str(app.generate_btn["state"]), "normal")
        self._maybe_consent(app._on_save)
        self._pump()
        self.assertFalse(self.service.current_dirty)
        self.assertFalse(self.service.current_profile.tpm.enabled)

        # Shut down the environment (no temporary or dirty profile, so no prompt).
        app._on_shutdown_env()
        self._pump()
        self.assertFalse(self.service.environment_active)
        self.assertIn("STOPPED", app.env_status_var.get())
        self.assertEqual(str(app.generate_btn["state"]), "disabled")
        self.assertIn("stopped", app.empty_title_var.get())
        self.assertEqual(app.sim_tree.get_children(), ())
        app._on_start_env()
        self._pump()
        self.assertTrue(self.service.environment_active)
        self.assertIn("ACTIVE", app.env_status_var.get())

    def test_reset_temporary_and_load_saved_with_mocked_dialogs(self):
        app = self.app
        app._on_generate()
        self._pump()
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True) as ask:
            app._on_reset()
        self._pump()
        self.assertTrue(ask.called)
        self.assertIsNone(self.service.current_profile)
        self.assertEqual(self.service.temporary_count, 0)
        self.assertEqual(app.sim_tree.get_children(), ())
        self.assertIn("No simulated profile", app.empty_title_var.get())

        # Save one profile, generate a temporary draft, then load the saved one.
        app._on_generate()
        self._maybe_consent(app._on_save)
        self._pump()
        saved = self.service.current_profile
        app._on_generate()
        self._pump()
        self.assertEqual(self.service.temporary_count, 1)
        app._saved_selected_id = saved.profile_id
        app._show_page("saved")
        app._render_saved()
        self._pump()
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            self._maybe_consent(app._on_load_saved)
        self._pump()
        self.assertEqual(app.current_page, "workspace")
        self.assertEqual(self.service.current_profile.profile_id, saved.profile_id)
        self.assertEqual(self.service.temporary_count, 0)
        self.assertIn("Saved profile", app.lifetime_var.get())

        # Delete the saved profile with a mocked confirmation.
        app._show_page("saved")
        app._saved_selected_id = saved.profile_id
        app._render_saved()
        self._pump()
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            app._on_delete_saved()
        self._pump()
        self.assertEqual(self.service.saved_profiles, [])
        self.assertEqual(app.saved_tree.get_children(), ())

    def test_saved_profile_backup_restore_from_saved_page(self):
        app = self.app
        app._on_generate()
        self._maybe_consent(app._on_save)
        self._pump()
        saved = self.service.current_profile
        self.service.rename_current("Edited UI")
        self.service.save_current()
        app._show_page("saved")
        app._saved_selected_id = saved.profile_id
        app._render_saved()
        self._pump()
        self.assertIn("backup", app.saved_count_var.get().lower())
        self.assertEqual(str(app.saved_restore_btn["state"]), "normal")
        self._maybe_consent(app._on_restore_saved_backup)
        self._pump()
        self.assertEqual(self.service.saved_profiles[0].name, saved.name)
        self.assertEqual(self.service.current_profile.name, saved.name)
        self.assertIn("Restored", app.toast_var.get())
        # The edited version was backed up before the restore, so restore stays enabled.
        self.assertEqual(str(app.saved_restore_btn["state"]), "normal")

    def test_backup_manager_restore_verify_policy_and_delete(self):
        app = self.app
        app._on_generate()
        self._maybe_consent(app._on_save)
        self._pump()
        saved = self.service.current_profile
        self.service.rename_current("Edited UI backup")
        self.service.save_current()
        app._show_page("saved")
        app._saved_selected_id = saved.profile_id
        app._render_saved()
        self._pump()
        self.assertEqual(str(app.saved_backups_btn["state"]), "normal")
        app._open_backup_manager()
        self._pump()
        self.assertIsNotNone(app._backup_window)
        tree = app._bm_tree
        self.assertIsNotNone(tree)
        rows = tree.get_children()
        self.assertEqual(len(rows), 1)
        self.assertEqual(tree.item(rows[0], "values")[0], saved.name)
        self.assertEqual(tree.item(rows[0], "values")[4], "Verified")
        tree.selection_set(rows[0])
        app._on_bm_select()
        self._pump()
        self.assertEqual(str(app._bm_restore_btn["state"]), "normal")
        self.assertEqual(str(app._bm_delete_btn["state"]), "normal")

        app._on_bm_verify()
        self._pump()
        self.assertIn("Integrity check", app._bm_status_var.get())
        self.assertIn("1 verified", app._bm_status_var.get())

        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            self._maybe_consent(app._on_bm_restore)
        self._pump()
        self.assertEqual(self.service.saved_profiles[0].name, saved.name)
        self.assertIn("Restored", app.toast_var.get())
        # The edited version was backed up first, so one backup remains selectable.
        rows = app._bm_tree.get_children()
        self.assertEqual(len(rows), 1)
        self.assertEqual(app._bm_tree.item(rows[0], "values")[0], "Edited UI backup")

        app._bm_policy_vars["age"].set("not-a-number")
        with patch("hw_identity_sandbox.ui.app.messagebox.showerror") as show:
            app._on_bm_save_policy()
        self.assertTrue(show.called)
        app._bm_policy_vars["age"].set("30")
        app._bm_policy_vars["count"].set("1")
        app._bm_policy_vars["mb"].set("200")
        app._on_bm_save_policy()
        self._pump()
        self.assertIn("limits saved", app._bm_status_var.get().lower())
        self.assertEqual(self.service.backup_policy.max_backups, 1)

        rows = app._bm_tree.get_children()
        self.assertEqual(len(rows), 1)
        app._bm_tree.selection_set(rows[0])
        app._on_bm_select()
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            app._on_bm_delete()
        self._pump()
        self.assertEqual(self.service.list_profile_backups(), [])
        self.assertEqual(app._bm_tree.get_children(), ())
        app._close_backup_manager()
        self.assertIsNone(app._backup_window)

    def test_cleaner_page_scan_clean_restore_with_temp_fixtures(self):
        rust_cache = self.env_local / "Rust" / "cache"
        rust_logs = self.env_local / "Rust" / "logs"
        rust_temp = self.env_temp / "Rust"
        removable = [
            _write_fixture(rust_cache / "shader.cache", b"c" * 100),
            _write_fixture(rust_logs / "client.log", b"l" * 50),
            _write_fixture(rust_temp / "a.tmp", b"t" * 25),
        ]
        protected = [
            _write_fixture(rust_cache / "settings.ini", b"keep-config"),
            _write_fixture(rust_cache / "EasyAntiCheat" / "ac.cache", b"keep-anticheat"),
        ]
        rob_temp = self.env_temp / "ROB RUN" / "r.tmp"
        _write_fixture(rob_temp, b"r" * 10)
        app = self.app
        app._show_page("cleaner")
        self._wait_cleaner()
        self.assertIn("Detected", app.cleaner_rust_status_var.get())
        rows = app.cleaner_tree.get_children()
        self.assertGreaterEqual(len(rows), 4)
        self.assertIn("recoverable", app.cleaner_total_var.get())
        self.assertEqual(str(app.cleaner_clean_btn["state"]), "normal")
        self.assertEqual(str(app.cleaner_restore_btn["state"]), "disabled")
        self.assertIn("No backups yet", app.cleaner_backup_var.get())

        # Toggle Robrun off and confirm the preview drops that option.
        app.cleaner_robrun_var.set(False)
        app._on_cleaner_group_toggle()
        self._pump()
        shown_groups = {app.cleaner_tree.item(iid, "values")[1] for iid in app.cleaner_tree.get_children()}
        self.assertNotIn("Robrun (ROB RUN)", shown_groups)

        # Clean selected (Rust + Sandbox; Robrun is unchecked).
        app._on_cleaner_clean()
        self._wait_cleaner()
        self.assertIn("Removed", app.cleaner_result_var.get())
        self.assertIn("backup", app.cleaner_result_var.get().lower())
        self.assertIn("1 backup(s)", app.cleaner_backup_var.get())
        self.assertIn("Finished in", app.cleaner_result_var.get())
        for path in removable:
            self.assertFalse(path.exists(), msg=f"Not cleaned: {path}")
        for path in protected:
            self.assertTrue(path.exists(), msg=f"Protected file was removed: {path}")
        self.assertTrue(rob_temp.exists(), msg="Unchecked Robrun file was removed.")
        self.assertEqual(str(app.cleaner_restore_btn["state"]), "normal")

        # Diagnostics includes the cleaner report.
        app._show_page("diagnostics")
        self._pump()
        report = app.diag_report_text.get("1.0", "end")
        self.assertIn("[Game Cleaner]", report)
        self.assertIn("Last cleanup:", report)
        self.assertIn("Available backups: 1", report)

        # Restore the backup and confirm the preview refreshes automatically.
        app._show_page("cleaner")
        self._pump()
        app._on_cleaner_restore()
        self._wait_cleaner()
        self.assertIn("Restored 3 file(s)", app.cleaner_result_var.get())
        for path in removable:
            self.assertTrue(path.exists(), msg=f"Not restored: {path}")
        self.assertIn("No backups yet", app.cleaner_backup_var.get())
        self.assertEqual(str(app.cleaner_restore_btn["state"]), "disabled")
        self.assertGreaterEqual(len(app.cleaner_tree.get_children()), 3)
        self.assertTrue(rob_temp.exists())
        app.cleaner_robrun_var.set(True)
        app._on_cleaner_group_toggle()
        self._pump()
        restored_groups = {app.cleaner_tree.item(iid, "values")[1] for iid in app.cleaner_tree.get_children()}
        self.assertIn("Robrun (ROB RUN)", restored_groups)
        app._show_page("diagnostics")
        self._pump()
        self.assertIn("Last restore:", app.diag_report_text.get("1.0", "end"))

    def test_high_dpi_scaling_builds_scaled_layout(self):
        import os
        import subprocess
        import sys

        project_root = Path(__file__).resolve().parents[1]
        script = (
            "import tempfile, tkinter as tk\n"
            "from pathlib import Path\n"
            "from unittest.mock import patch\n"
            "from hw_identity_sandbox.capabilities import MockCapabilityProvider\n"
            "from hw_identity_sandbox.inventory import MockInventoryProvider\n"
            "from hw_identity_sandbox.service import SandboxService\n"
            "from hw_identity_sandbox.ui.app import SandboxApp, S\n"
            "temp = tempfile.TemporaryDirectory(prefix='hwis-dpi-')\n"
            "service = SandboxService(Path(temp.name)/'data', inventory_provider=MockInventoryProvider(), capability_provider=MockCapabilityProvider())\n"
            "service.start()\n"
            "with patch.object(tk.Misc, 'winfo_fpixels', return_value=144.0):\n"
            "    app = SandboxApp(service, mock_mode=True)\n"
            "app.after_cancel(app._initial_refresh_id)\n"
            "app.update_idletasks()\n"
            "assert abs(app._scale - 1.5) < 0.01, app._scale\n"
            "assert S(100) == 150, S(100)\n"
            "app._show_page('saved')\n"
            "app._open_backup_manager()\n"
            "app.update_idletasks()\n"
            "assert app._backup_window is not None\n"
            "assert app._backup_window.winfo_width() >= S(760), app._backup_window.winfo_width()\n"
            "app._close_backup_manager()\n"
            "app._open_cleaner_backups()\n"
            "app.update_idletasks()\n"
            "assert app._cleaner_backup_window is not None\n"
            "assert app._cleaner_backup_window.winfo_width() >= S(820), app._cleaner_backup_window.winfo_width()\n"
            "app._close_cleaner_backups()\n"
            "app._open_custom_paths()\n"
            "app.update_idletasks()\n"
            "assert app._folder_window is not None\n"
            "assert app._folder_window.winfo_width() >= S(680), app._folder_window.winfo_width()\n"
            "app._close_custom_paths()\n"
            "app._show_page('cleaner')\n"
            "app.update_idletasks()\n"
            "def bottom(w):\n"
            "    return w.winfo_rooty() + w.winfo_height()\n"
            "assert bottom(app.cleaner_cancel_btn) <= bottom(app.cleaner_options_card) + 1, (bottom(app.cleaner_cancel_btn), bottom(app.cleaner_options_card))\n"
            "assert bottom(app.cleaner_passphrase_entry) <= bottom(app.cleaner_options_card) + 1\n"
            "for check, _ in app.cleaner_group_checks:\n"
            "    assert bottom(check.master) <= bottom(app.cleaner_options_card) + 1, (bottom(check.master), bottom(app.cleaner_options_card))\n"
            "assert bottom(app.cleaner_result_card) <= bottom(app) + 1, (bottom(app.cleaner_result_card), bottom(app))\n"
            "assert bottom(app.cleaner_preview_card) <= bottom(app.cleaner_result_card) + 1\n"
            "geometry = app.geometry().split('+')[0]\n"
            "width, height = (int(part) for part in geometry.split('x'))\n"
            "assert width >= S(900), (width, S(900))\n"
            "assert height >= S(620), (height, S(620))\n"
            "app._closing = True\n"
            "app.destroy()\n"
            "service.close()\n"
            "temp.cleanup()\n"
            "print('DPI_OK')\n"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = str(project_root / "src")
        completed = subprocess.run(
            [sys.executable, "-c", script],
            cwd=str(project_root),
            env=env,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        if "no display" in (completed.stderr or "").lower():
            self.skipTest("Tk could not create a window in this environment.")
        self.assertEqual(completed.returncode, 0, msg=completed.stdout + completed.stderr)
        self.assertIn("DPI_OK", completed.stdout)

    def test_cleaner_backups_dialog_metadata_selected_restore_verify_delete(self):
        rust_temp = self.env_temp / "Rust"
        first_file = _write_fixture(rust_temp / "first.tmp", b"first-backup")
        app = self.app
        app._show_page("cleaner")
        self._wait_cleaner()
        app._on_cleaner_clean()
        self._wait_cleaner()
        self.assertFalse(first_file.exists())
        second_file = _write_fixture(rust_temp / "second.tmp", b"second-backup")
        app._on_cleaner_scan()
        self._wait_cleaner()
        app._on_cleaner_clean()
        self._wait_cleaner()
        self.assertFalse(second_file.exists())
        self.assertGreaterEqual(len(app._cleaner_backups), 2)

        app._open_cleaner_backups()
        self._pump()
        self.assertIsNotNone(app._cleaner_backup_window)
        rows = app._cb_tree.get_children()
        self.assertGreaterEqual(len(rows), 2)
        values = app._cb_tree.item(rows[0], "values")
        self.assertIn("Rust", values[1])
        self.assertEqual(values[5], "SHA-256 recorded")
        self.assertEqual(values[6], "Off")
        self.assertIn("stored", app._cb_status_var.get())

        # Rendering while a cleaner worker holds its lock must use the cache and
        # never call list_backups() on the UI thread (that would freeze the app).
        app._cleaner_busy = True
        try:
            with patch.object(
                self.cleaner, "list_backups", side_effect=AssertionError("UI called the cleaner while busy")
            ):
                app._render_cleaner_backup_window()
        finally:
            app._cleaner_busy = False
        self.assertGreaterEqual(len(app._cb_tree.get_children()), 2)

        older_row = rows[-1]
        app._cb_tree.selection_set(older_row)
        app._on_cb_select()
        self._pump()
        detail = app._cb_detail.get("1.0", "end")
        self.assertIn("Created:", detail)
        self.assertIn("Original locations:", detail)
        self.assertIn(str(rust_temp), detail)
        self.assertIn("Integrity: SHA-256", detail)
        self.assertEqual(str(app._cb_buttons["restore"]["state"]), "normal")
        self.assertEqual(str(app._cb_buttons["delete"]["state"]), "normal")

        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            app._on_cb_restore()
        self._wait_cleaner()
        self.assertTrue(first_file.exists())
        self.assertEqual(first_file.read_bytes(), b"first-backup")
        self.assertEqual(len(app._cb_tree.get_children()), 1)

        app._cb_tree.selection_set(app._cb_tree.get_children()[0])
        app._on_cb_select()
        app._on_cb_verify()
        self._wait_cleaner()
        self.assertIn("Integrity check", app._cb_status_var.get())
        self.assertIn("1 verified", app._cb_status_var.get())

        app._cb_tree.selection_set(app._cb_tree.get_children()[0])
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True):
            app._on_cb_delete()
        self._wait_cleaner()
        self.assertEqual(app._cb_tree.get_children(), ())
        self.assertEqual(app.cleaner.list_backups(), [])
        app._close_cleaner_backups()
        self.assertIsNone(app._cleaner_backup_window)

    def test_custom_folder_picker_adds_valid_folder_and_rejects_invalid(self):
        app = self.app
        app._open_custom_paths()
        self._pump()
        self.assertIsNotNone(app._folder_window)
        self.assertEqual(app._folder_tree.get_children(), ())

        rust = Path(self._temp.name) / "PortableRust"
        _write_fixture(rust / "RustClient.exe", b"MZ-fixture")
        plain = Path(self._temp.name) / "PlainFolder"
        plain.mkdir()
        with patch("hw_identity_sandbox.ui.app.filedialog.askdirectory", return_value=str(plain)), patch(
            "hw_identity_sandbox.ui.app.messagebox.showerror"
        ) as show:
            app._on_folder_add(GROUP_RUST)
        self.assertTrue(show.called)
        self.assertIn("RustClient.exe", app._folder_status_var.get())
        self.assertEqual(app.cleaner.custom_paths()["rust"], ())

        with patch("hw_identity_sandbox.ui.app.filedialog.askdirectory", return_value=str(rust)):
            app._on_folder_add(GROUP_RUST)
        self._wait_cleaner()
        self.assertEqual(app.cleaner.custom_paths()["rust"], (rust,))
        self.assertEqual(len(app._folder_tree.get_children()), 1)
        self.assertIn("Rust", app._folder_tree.item("0", "values")[0])
        self.assertIn(str(rust), app._folder_tree.item("0", "values")[1])

        app._folder_tree.selection_set("0")
        app._on_folder_select()
        app._on_folder_remove()
        self._wait_cleaner()
        self.assertEqual(app.cleaner.custom_paths()["rust"], ())
        self.assertTrue((rust / "RustClient.exe").exists())
        app._close_custom_paths()
        self.assertIsNone(app._folder_window)

    @unittest.skipUnless(encryption_available(), "Windows DPAPI is not available")
    def test_backup_manager_encryption_checkbox_saves_setting(self):
        app = self.app
        app._open_backup_manager()
        self._pump()
        self.assertFalse(app._bm_encrypt_var.get())
        app._bm_encrypt_var.set(True)
        app._on_bm_save_policy()
        self._pump()
        self.assertTrue(self.service.backup_encryption_enabled)
        self.assertIn("limits saved", app._bm_status_var.get().lower())
        self.assertIn("encryption: on", app._bm_status_var.get().lower())
        app._close_backup_manager()
        app._open_backup_manager()
        self._pump()
        self.assertTrue(app._bm_encrypt_var.get())
        app._bm_encrypt_var.set(False)
        app._on_bm_save_policy()
        self._pump()
        self.assertFalse(self.service.backup_encryption_enabled)
        app._close_backup_manager()

    @unittest.skipUnless(passphrase_encryption_available(), "cryptography is not installed")
    def test_cleaner_passphrase_clean_verify_restore_and_prompts(self):
        rust_temp = self.env_temp / "Rust"
        payload = b"ui-passphrase-content"
        source = _write_fixture(rust_temp / "portable.tmp", payload)
        app = self.app
        app._show_page("cleaner")
        self._wait_cleaner()
        self.assertEqual(app.cleaner_cancel_btn.cget("text"), "Cancel")
        # A short passphrase is refused before anything is cleaned.
        app.cleaner_passphrase_var.set("short")
        with patch("hw_identity_sandbox.ui.app.messagebox.showerror") as show:
            app._on_cleaner_clean()
        self.assertTrue(show.called)
        self.assertFalse(app._cleaner_busy)
        self.assertTrue(source.exists())
        app.cleaner_passphrase_var.set("ui-passphrase-9")
        app._on_cleaner_clean()
        self._wait_cleaner()
        self.assertFalse(source.exists())
        self.assertIn("backup", app.cleaner_result_var.get().lower())
        self.assertEqual(app._cleaner_backups[0].encryption, "passphrase")
        # The passphrase is cleared from the entry and not saved in settings.json.
        self.assertEqual(app.cleaner_passphrase_var.get(), "")
        settings_text = (self.service.data_dir / "settings.json").read_text(encoding="utf-8") if (self.service.data_dir / "settings.json").exists() else ""
        self.assertNotIn("ui-passphrase-9", settings_text)

        app._open_cleaner_backups()
        self._pump()
        rows = app._cb_tree.get_children()
        self.assertGreaterEqual(len(rows), 1)
        self.assertEqual(app._cb_tree.item(rows[0], "values")[6], "Passphrase")
        app._cb_tree.selection_set(rows[0])
        app._on_cb_select()
        self._pump()
        detail = app._cb_detail.get("1.0", "end")
        self.assertIn("passphrase", detail.lower())
        self.assertIn("not stored", detail.lower())

        # Verify all prompts for the passphrase and reports the real result.
        with patch("hw_identity_sandbox.ui.app.simpledialog.askstring", return_value="ui-passphrase-9") as ask:
            app._on_cb_verify()
            self._wait_cleaner()
        self.assertTrue(ask.called)
        self.assertIn("1 verified", app._cb_status_var.get())
        self.assertIn("0 locked", app._cb_status_var.get())

        # Restore asks for confirmation and the passphrase, then restores the file.
        app._cb_tree.selection_set(app._cb_tree.get_children()[0])
        app._on_cb_select()
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True), patch(
            "hw_identity_sandbox.ui.app.simpledialog.askstring", return_value="ui-passphrase-9"
        ):
            app._on_cb_restore()
            self._wait_cleaner()
        self.assertTrue(source.exists())
        self.assertEqual(source.read_bytes(), payload)
        app._close_cleaner_backups()
        self.assertIsNone(app._cleaner_backup_window)

    def test_cleaner_handles_empty_environment(self):
        app = self.app
        app._show_page("cleaner")
        self._wait_cleaner()
        self.assertIn("Not detected", app.cleaner_rust_status_var.get())
        self.assertIn("No supported files found", app.cleaner_tree.item("_placeholder", "values")[0])
        self.assertEqual(str(app.cleaner_clean_btn["state"]), "disabled")
        self.assertEqual(str(app.cleaner_restore_btn["state"]), "disabled")

    def test_close_exits_cleanly_without_pending_temporary_profile(self):
        app = self.app
        app._on_generate()
        self._pump()
        with patch("hw_identity_sandbox.ui.app.messagebox.askyesno", return_value=True) as ask:
            app._on_close()
        self.assertTrue(ask.called)
        self.assertFalse(self.service.environment_active)
        self.service.close()


class RunGuiStartupTests(unittest.TestCase):
    def test_service_constructor_failure_returns_2_without_unbound_error(self):
        from hw_identity_sandbox.ui.app import run_gui

        with patch("hw_identity_sandbox.ui.app.SandboxService", side_effect=StorageError("bad data folder")), patch(
            "hw_identity_sandbox.ui.app.messagebox.showerror"
        ) as show:
            code = run_gui(Path("unused"))
        self.assertEqual(code, 2)
        self.assertTrue(show.called)
        self.assertIn("bad data folder", show.call_args[0][1])

    def test_window_creation_failure_closes_service_and_releases_lock(self):
        from hw_identity_sandbox.ui.app import run_gui

        temp = tempfile.TemporaryDirectory(prefix="hwis-ui-start-")
        self.addCleanup(temp.cleanup)
        data_dir = Path(temp.name) / "data"
        with patch("hw_identity_sandbox.ui.app.SandboxApp", side_effect=RuntimeError("no display")), patch(
            "hw_identity_sandbox.ui.app.messagebox.showerror"
        ) as show:
            code = run_gui(data_dir, mock_inventory=True)
        self.assertEqual(code, 2)
        self.assertTrue(show.called)
        # The service lock must be free after the failed startup.
        service = SandboxService(
            data_dir,
            inventory_provider=MockInventoryProvider(),
            capability_provider=MockCapabilityProvider(),
        )
        service.start()
        service.close()


if __name__ == "__main__":
    unittest.main()
