import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from helpers import TempServiceCase

from hw_identity_sandbox.errors import (
    EnvironmentStateError,
    StorageError,
    ValidationError,
)
from hw_identity_sandbox.generator import ProfileGenerator
from hw_identity_sandbox.inventory import MockInventoryProvider
from hw_identity_sandbox.models import Lifetime, normalize_identifier, simulated_values
from hw_identity_sandbox.service import SandboxService
from hw_identity_sandbox.store import ProfileStore

PROJECT_ROOT = Path(__file__).resolve().parents[1]


class RecordingGenerator(ProfileGenerator):
    def __init__(self):
        super().__init__(rng=random.Random(42))
        self.last_forbidden = None

    def generate(self, **kwargs):
        self.last_forbidden = list(kwargs.get("forbidden_values", []))
        return super().generate(**kwargs)


class ServiceLifecycleTests(TempServiceCase):
    def test_start_creates_active_environment_and_session(self):
        service = self.start_service()
        self.assertTrue(service.environment_active)
        self.assertIsNotNone(service.session_id)
        self.assertEqual(service.temporary_count, 0)
        self.assertIsNone(service.current_profile)
        self.assertFalse(service.can_save_current)

    def test_generate_uses_physical_values_as_forbidden_input(self):
        generator = RecordingGenerator()
        service = SandboxService(
            self.data_dir,
            inventory_provider=MockInventoryProvider(),
            generator=generator,
        )
        self.addCleanup(service.close)
        service.start()
        service.refresh_inventory()
        profile = service.generate_profile()
        self.assertIsNotNone(generator.last_forbidden)
        self.assertIn("PHY-MB-4D9A2C71E0B8", generator.last_forbidden)
        physical = {normalize_identifier(value) for value in service.inventory.usable_values}
        for _, value in simulated_values(profile):
            self.assertNotIn(normalize_identifier(value), physical)

    def test_temporary_profile_expires_on_restart(self):
        service = self.start_service()
        profile = service.generate_profile()
        self.assertEqual(service.temporary_count, 1)
        self.assertEqual(profile.lifetime, Lifetime.TEMPORARY)
        result = service.restart_environment()
        self.assertEqual(result.discarded, 1)
        self.assertIsNone(service.current_profile)
        self.assertEqual(service.temporary_count, 0)
        self.assertIsNotNone(result.session.session_id)
        with self.assertRaises(EnvironmentStateError):
            service.rename_current("no profile")

    def test_temporary_profile_expires_on_shutdown_and_restart_of_environment(self):
        service = self.start_service()
        service.generate_profile()
        discarded = service.shutdown_environment()
        self.assertEqual(discarded, 1)
        self.assertFalse(service.environment_active)
        self.assertIsNone(service.current_profile)
        with self.assertRaises(EnvironmentStateError):
            service.generate_profile()
        result = service.start_environment()
        self.assertEqual(result.discarded, 0)
        self.assertTrue(service.environment_active)

    def test_close_expires_temporary_profile_immediately(self):
        first = self.make_service()
        first.start()
        first.generate_profile()
        self.assertEqual(first.temporary_count, 1)
        first.close()
        self.assertFalse(first.store.session_path.exists())
        second = self.make_service()
        result = second.start()
        self.assertEqual(result.discarded, 0)
        self.assertIsNone(second.current_profile)
        self.assertEqual(second.temporary_count, 0)

    def test_stale_session_from_crash_expires_at_startup(self):
        store = ProfileStore(self.data_dir)
        store.open_session()
        store.save_temporary(ProfileGenerator(rng=random.Random(8)).generate())
        service = self.make_service()
        result = service.start()
        self.assertEqual(result.discarded, 1)
        self.assertEqual(service.temporary_count, 0)

    def test_generate_replaces_previous_temporary_draft(self):
        service = self.start_service()
        first = service.generate_profile()
        second = service.generate_profile()
        self.assertNotEqual(first.profile_id, second.profile_id)
        self.assertEqual(service.temporary_count, 1)
        raw = json.loads(service.store.session_path.read_text(encoding="utf-8"))
        self.assertEqual([p["profile_id"] for p in raw["temporary_profiles"]], [second.profile_id])

    def test_cannot_start_service_twice(self):
        service = self.start_service()
        with self.assertRaises(EnvironmentStateError):
            service.start()

    def test_second_service_on_same_data_dir_is_blocked(self):
        service = self.start_service()
        other = SandboxService(self.data_dir, inventory_provider=MockInventoryProvider())
        with self.assertRaises(StorageError):
            other.start()
        other.close()
        service.close()
        later = self.start_service()
        self.assertTrue(later.environment_active)


class ServiceProfileTests(TempServiceCase):
    def setUp(self):
        super().setUp()
        self.service = self.start_service()
        self.profile = self.service.generate_profile()

    def test_new_temporary_profile_is_saved_only_as_temporary(self):
        self.assertEqual(self.service.saved_profiles, [])
        self.assertTrue(self.service.can_save_current)
        self.assertFalse(self.service.has_unsaved_changes)

    def test_rename_temporary_persists_in_session_and_validates(self):
        updated = self.service.rename_current("  Lab   Profile  ")
        self.assertEqual(updated.name, "Lab Profile")
        self.assertEqual(self.service.temporary_count, 1)
        # Rename survives a new session store read.
        raw = json.loads(self.service.store.session_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["temporary_profiles"][0]["name"], "Lab Profile")
        with self.assertRaises(ValidationError):
            self.service.rename_current("   ")
        self.assertEqual(self.service.current_profile.name, "Lab Profile")

    def test_save_converts_temporary_profile_to_durable(self):
        saved = self.service.save_current()
        self.assertEqual(saved.lifetime, Lifetime.SAVED)
        self.assertEqual(self.service.temporary_count, 0)
        self.assertFalse(self.service.has_unsaved_changes)
        self.assertEqual([p.profile_id for p in self.service.saved_profiles], [saved.profile_id])
        files = list(self.service.store.profiles_dir.glob("*.json"))
        self.assertEqual([p.stem for p in files], [saved.profile_id])
        on_disk = HardwareProfileLoader.load(files[0])
        self.assertEqual(on_disk.lifetime, Lifetime.SAVED)

    def test_edit_saved_profile_requires_save_and_persists(self):
        saved = self.service.save_current()
        renamed = self.service.rename_current("Edited profile")
        self.assertEqual(renamed.name, "Edited profile")
        self.assertTrue(self.service.has_unsaved_changes)
        self.assertTrue(self.service.can_save_current)
        # Library still holds the old name until Save.
        self.assertEqual(self.service.saved_profiles[0].name, saved.name)
        updated = self.service.save_current()
        self.assertEqual(updated.name, "Edited profile")
        self.assertFalse(self.service.has_unsaved_changes)
        self.assertEqual(self.service.saved_profiles[0].name, "Edited profile")
        self.assertEqual(len(self.service.saved_profiles), 1)

    def test_tpm_toggle_marks_dirty_and_saves(self):
        saved = self.service.save_current()
        self.assertTrue(saved.tpm.enabled)
        updated = self.service.set_tpm_enabled(False)
        self.assertFalse(updated.tpm.enabled)
        self.assertTrue(self.service.has_unsaved_changes)
        self.service.save_current()
        self.assertFalse(self.service.current_profile.tpm.enabled)
        on_disk = json.loads(
            (self.service.store.profiles_dir / f"{saved.profile_id}.json").read_text(encoding="utf-8")
        )
        self.assertFalse(on_disk["tpm"]["enabled"])

    def test_generate_keeps_saved_profile_and_creates_temp_draft(self):
        saved = self.service.save_current()
        temporary = self.service.generate_profile()
        self.assertNotEqual(temporary.profile_id, saved.profile_id)
        self.assertEqual(self.service.temporary_count, 1)
        self.assertEqual([p.profile_id for p in self.service.saved_profiles], [saved.profile_id])

    def test_load_saved_discards_temp_draft(self):
        saved = self.service.save_current()
        self.service.generate_profile()
        self.assertEqual(self.service.temporary_count, 1)
        loaded = self.service.load_saved(saved.profile_id)
        self.assertEqual(loaded.profile_id, saved.profile_id)
        self.assertEqual(self.service.temporary_count, 0)
        self.assertFalse(self.service.has_unsaved_changes)

    def test_reset_temporary_discards_it(self):
        outcome = self.service.reset_current()
        self.assertEqual(outcome, "temporary_removed")
        self.assertIsNone(self.service.current_profile)
        self.assertEqual(self.service.temporary_count, 0)
        self.assertEqual(self.service.saved_profiles, [])

    def test_reset_saved_keeps_library_copy(self):
        saved = self.service.save_current()
        outcome = self.service.reset_current()
        self.assertEqual(outcome, "saved_cleared")
        self.assertIsNone(self.service.current_profile)
        self.assertEqual([p.profile_id for p in self.service.saved_profiles], [saved.profile_id])
        self.assertEqual(self.service.reset_current(), "empty")

    def test_delete_saved_removes_current_and_library_copy(self):
        saved = self.service.save_current()
        self.assertTrue(self.service.delete_saved(saved.profile_id))
        self.assertIsNone(self.service.current_profile)
        self.assertEqual(self.service.saved_profiles, [])
        self.assertFalse(self.service.delete_saved(saved.profile_id))
        with self.assertRaises(StorageError):
            self.service.load_saved(saved.profile_id)

    def test_edit_saved_profile_creates_backup_and_restore_reverts(self):
        saved = self.service.save_current()
        self.service.rename_current("Edited profile")
        updated = self.service.save_current()
        backups = self.service.list_profile_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].reason, "edit")
        self.assertEqual(backups[0].profile_name, saved.name)
        restored = self.service.restore_profile_backup()
        self.assertEqual(restored, saved)
        self.assertEqual(self.service.saved_profiles[0], saved)
        self.assertEqual(self.service.current_profile, saved)
        self.assertFalse(self.service.has_unsaved_changes)
        on_disk = HardwareProfileLoader.load(self.service.store.profiles_dir / f"{saved.profile_id}.json")
        self.assertEqual(on_disk, saved)
        backups = self.service.list_profile_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].reason, "restore")
        self.assertEqual(backups[0].profile_name, updated.name)
        # The replaced edit is kept, so the restore can be undone too.
        back = self.service.restore_profile_backup()
        self.assertEqual(back, updated)
        self.assertEqual(self.service.saved_profiles[0], updated)
        self.assertEqual(self.service.current_profile, updated)
        self.assertFalse(self.service.has_unsaved_changes)

    def test_delete_saved_profile_creates_backup_and_restore_returns_it(self):
        saved = self.service.save_current()
        self.assertTrue(self.service.delete_saved(saved.profile_id))
        self.assertIsNone(self.service.current_profile)
        self.assertEqual(self.service.saved_profiles, [])
        backups = self.service.list_profile_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].reason, "delete")
        self.assertEqual(backups[0].profile_name, saved.name)
        restored = self.service.restore_profile_backup()
        self.assertEqual(restored, saved)
        self.assertEqual(self.service.saved_profiles, [saved])
        self.assertIsNone(self.service.current_profile)
        self.assertEqual(self.service.list_profile_backups(), [])
        self.assertEqual(self.service.load_saved(saved.profile_id), saved)

    def test_backup_failure_blocks_edit_and_delete(self):
        saved = self.service.save_current()
        with patch.object(
            self.service.store,
            "backup_saved",
            side_effect=StorageError("Simulated backup failure"),
        ):
            self.service.rename_current("Edited")
            with self.assertRaises(StorageError):
                self.service.save_current()
            with self.assertRaises(StorageError):
                self.service.delete_saved(saved.profile_id)
        self.assertEqual(self.service.saved_profiles[0], saved)
        on_disk = HardwareProfileLoader.load(self.service.store.profiles_dir / f"{saved.profile_id}.json")
        self.assertEqual(on_disk, saved)
        self.assertEqual(self.service.current_profile.name, "Edited")
        self.assertTrue(self.service.has_unsaved_changes)

    def test_backup_policy_verify_delete_and_diagnostics(self):
        self.service.save_current()
        self.service.rename_current("Edit one")
        self.service.save_current()
        self.service.rename_current("Edit two")
        self.service.save_current()
        self.assertEqual(len(self.service.list_profile_backups()), 2)
        removed = self.service.update_backup_policy(max_age_days=30, max_backups=1, max_total_mb=200)
        self.assertEqual(removed, 1)
        backups = self.service.list_profile_backups()
        self.assertEqual(len(backups), 1)
        report = self.service.verify_profile_backups()
        self.assertEqual((report.verified, report.legacy, report.failed), (1, 0, 0))
        self.assertGreater(report.total_bytes, 0)
        self.assertEqual(self.service.prune_profile_backups(), 0)
        self.assertTrue(self.service.delete_profile_backup(backups[0].backup_id))
        self.assertFalse(self.service.delete_profile_backup(backups[0].backup_id))
        self.assertEqual(self.service.list_profile_backups(), [])
        with self.assertRaises(ValidationError):
            self.service.update_backup_policy(max_age_days=-1, max_backups=1, max_total_mb=10)
        with self.assertRaises(ValidationError):
            self.service.update_backup_policy(max_age_days=1, max_backups=1.5, max_total_mb=10)
        text = self.service.diagnostics_report()
        self.assertIn("Profile backup policy:", text)
        self.assertIn("Profile backup storage:", text)
        self.assertIn("vTPM readiness detail:", text)

    def test_delete_saved_invalid_id_raises_validation_error(self):
        with self.assertRaises(ValidationError):
            self.service.delete_saved("not-a-uuid")

    def test_generate_avoids_values_from_saved_profiles(self):
        saved = self.service.save_current()
        saved_values = {normalize_identifier(value) for _label, value in simulated_values(saved)}
        generated = self.service.generate_profile()
        for _label, value in simulated_values(generated):
            self.assertNotIn(normalize_identifier(value), saved_values)

    def test_unsaved_edits_do_not_overwrite_library_until_save(self):
        saved = self.service.save_current()
        self.service.rename_current("Draft title")
        on_disk = HardwareProfileLoader.load(self.service.store.profiles_dir / f"{saved.profile_id}.json")
        self.assertEqual(on_disk.name, saved.name)
        self.assertEqual(self.service.saved_profiles[0].name, saved.name)

    def test_export_current_bundle(self):
        folder = Path(self._temp.name) / "export-current"
        paths = self.service.export_bundle(folder)
        self.assertEqual({p.name for p in paths}, {"profile.json", "provision-hyperv.ps1", "README.txt"})
        manifest = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["profile"]["profile_id"], self.profile.profile_id)
        text = (folder / "profile.json").read_text(encoding="utf-8") + (folder / "provision-hyperv.ps1").read_text(encoding="utf-8")
        self.assertNotIn("PHY-MB-4D9A2C71E0B8", text)

    def test_export_saved_profile_by_id(self):
        saved = self.service.save_current()
        self.service.rename_current("Unsaved name")
        folder = Path(self._temp.name) / "export-saved"
        self.service.export_bundle(folder, profile_id=saved.profile_id)
        manifest = json.loads((folder / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["profile"]["name"], saved.name)

    def test_diagnostics_report_omits_raw_values_and_writes_file(self):
        folder = Path(self._temp.name) / "report"
        saved = self.service.save_current()
        self.service.refresh_inventory()
        self.service.refresh_capabilities()
        report = self.service.diagnostics_report()
        self.assertIn("diagnostic report", report.lower())
        self.assertIn("Overall:", report)
        self.assertIn("[Compatibility summary]", report)
        self.assertIn("Host firmware, TPM and Windows identifiers are never changed", report)
        self.assertNotIn("PHY-MB-4D9A2C71E0B8", report)  # mock physical board
        self.assertNotIn("PHY-DISK-", report)
        self.assertNotIn(saved.board_serial, report)
        self.assertNotIn(saved.smbios_uuid, report)
        target = self.service.save_diagnostics_report(folder / "diag.txt")
        saved_text = target.read_text(encoding="utf-8")

        def without_generated_line(text: str) -> list[str]:
            return [line for line in text.splitlines() if not line.startswith("Generated (UTC):")]

        self.assertEqual(without_generated_line(saved_text), without_generated_line(report))

    def test_compatibility_checks_ready_on_mock_running_host(self):
        self.service.close()
        ready = self.start_service(hyperv_service="Running")
        ready.generate_profile()
        checks = ready.compatibility_checks()
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["profile_tpm"], "PASS")
        self.assertNotIn("FAIL", statuses.values())


class HardwareProfileLoader:
    @staticmethod
    def load(path):
        from hw_identity_sandbox.models import HardwareProfile

        return HardwareProfile.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


class CliTests(unittest.TestCase):
    def test_headless_diagnostics_with_mock_data(self):
        with tempfile.TemporaryDirectory(prefix="hwis-cli-") as temp:
            data_dir = Path(temp) / "data"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "hw_identity_sandbox",
                    "--diagnostics",
                    "--mock-inventory",
                    "--data-dir",
                    str(data_dir),
                ],
                cwd=str(PROJECT_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, msg=completed.stdout + completed.stderr)
            self.assertIn("Hardware Identity Sandbox", completed.stdout)
            self.assertIn("mock data", completed.stdout)
            self.assertIn("[Compatibility summary]", completed.stdout)
            self.assertNotIn("PHY-MB-4D9A2C71E0B8", completed.stdout)
            # Headless mode closes its session and releases the data directory.
            service = SandboxService(data_dir, inventory_provider=MockInventoryProvider())
            try:
                result = service.start()
                self.assertEqual(result.discarded, 0)
            finally:
                service.close()

    def test_report_out_writes_file(self):
        with tempfile.TemporaryDirectory(prefix="hwis-cli-report-") as temp:
            data_dir = Path(temp) / "data"
            report_path = Path(temp) / "report.txt"
            env = os.environ.copy()
            env["PYTHONPATH"] = str(PROJECT_ROOT / "src")
            completed = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "hw_identity_sandbox",
                    "--report-out",
                    str(report_path),
                    "--mock-inventory",
                    "--data-dir",
                    str(data_dir),
                ],
                cwd=str(PROJECT_ROOT),
                env=env,
                capture_output=True,
                text=True,
                timeout=60,
                check=False,
            )
            self.assertEqual(completed.returncode, 0, msg=completed.stdout + completed.stderr)
            self.assertTrue(report_path.exists())
            report = report_path.read_text(encoding="utf-8")
            self.assertIn("[Host capabilities]", report)
            self.assertIn("Source: mock host", report)


if __name__ == "__main__":
    unittest.main()
