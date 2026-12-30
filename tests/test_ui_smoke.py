"""Tkinter smoke test. It can skip on machines without an interactive desktop."""

import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from hw_identity_sandbox.capabilities import MockCapabilityProvider
from hw_identity_sandbox.cleaner import CleanerService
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
        try:
            if self.app.winfo_exists():
                self.app._closing = True
                try:
                    self.app._cleaner_progress_stop()
                except Exception:
                    pass
                self.app.destroy()
        except Exception:
            pass
        self.service.close()

    def _pump(self):
        self.app.update_idletasks()

    def _wait_cleaner(self, timeout: float = 10.0) -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.app.update()
            if not self.app._cleaner_busy and self.app._cleaner_plan is not None:
                return
            time.sleep(0.01)
        self.fail("Cleaner operation did not finish in time.")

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
        app._on_save()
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
        app._on_save()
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
        app._on_save()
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
            app._on_load_saved()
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
        app._on_save()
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
        app._on_restore_saved_backup()
        self._pump()
        self.assertEqual(self.service.saved_profiles[0].name, saved.name)
        self.assertEqual(self.service.current_profile.name, saved.name)
        self.assertIn("Restored", app.toast_var.get())
        # The edited version was backed up before the restore, so restore stays enabled.
        self.assertEqual(str(app.saved_restore_btn["state"]), "normal")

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
