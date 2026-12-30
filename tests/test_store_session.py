import json
import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from hw_identity_sandbox.errors import ProfileFormatError, StorageError
from hw_identity_sandbox.generator import ProfileGenerator
from hw_identity_sandbox.models import Lifetime
from hw_identity_sandbox.settings import AppSettings, BackupPolicy
from hw_identity_sandbox.store import InstanceLock, ProfileStore


class StoreSessionTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-store-")
        self.addCleanup(self._temp.cleanup)
        self.data_dir = Path(self._temp.name) / "data"
        self.store = ProfileStore(self.data_dir)

    def test_open_session_starts_clean(self):
        result = self.store.open_session()
        self.assertEqual(result.discarded, 0)
        self.assertTrue(self.store.session_path.exists())
        raw = json.loads(self.store.session_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["temporary_profiles"], [])
        self.assertEqual(raw["session_id"], result.session.session_id)

    def test_temporary_profile_lives_only_in_active_session(self):
        profile = ProfileGenerator(rng=random.Random(1)).generate()
        self.store.open_session()
        self.store.save_temporary(profile)
        self.store.close_session()
        self.assertFalse(self.store.session_path.exists())
        self.assertEqual(self.store.list_saved(), [])

    def test_new_session_expires_previous_temporary_profiles(self):
        profile = ProfileGenerator(rng=random.Random(2)).generate()
        first = self.store.open_session()
        self.store.save_temporary(profile)
        second = self.store.open_session()
        self.assertEqual(second.discarded, 1)
        self.assertEqual(second.previous_started_at, first.session.started_at)
        self.assertNotEqual(first.session.session_id, second.session.session_id)
        raw = json.loads(self.store.session_path.read_text(encoding="utf-8"))
        self.assertEqual(raw["temporary_profiles"], [])

    def test_close_session_reports_discarded_count(self):
        self.store.open_session()
        self.store.save_temporary(ProfileGenerator(rng=random.Random(3)).generate())
        self.assertEqual(self.store.close_session(), 1)
        self.assertEqual(self.store.close_session(), 0)

    def test_save_temporary_rejects_saved_profile(self):
        saved = ProfileGenerator(rng=random.Random(4)).generate(lifetime=Lifetime.SAVED)
        self.store.open_session()
        with self.assertRaises(ProfileFormatError):
            self.store.save_temporary(saved)

    def test_temporary_replace_and_remove(self):
        self.store.open_session()
        profile = ProfileGenerator(rng=random.Random(5)).generate()
        self.store.save_temporary(profile)
        renamed = replace(profile, name="Renamed")
        self.store.save_temporary(renamed)
        session = self.store._load_session()
        self.assertEqual(len(session.temporary_profiles), 1)
        self.assertEqual(session.temporary_profiles[0].name, "Renamed")
        self.assertTrue(self.store.remove_temporary(profile.profile_id))
        self.assertFalse(self.store.remove_temporary(profile.profile_id))

    def test_saved_profiles_persist_across_store_instances(self):
        profile = ProfileGenerator(rng=random.Random(6)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        reopened = ProfileStore(self.data_dir)
        self.assertEqual([p.profile_id for p in reopened.list_saved()], [profile.profile_id])
        self.assertEqual(reopened.load_saved(profile.profile_id), profile)
        self.assertTrue(reopened.delete_saved(profile.profile_id))
        self.assertFalse(reopened.delete_saved(profile.profile_id))
        self.assertEqual(reopened.list_saved(), [])

    def test_saved_profile_file_is_standalone_json(self):
        profile = ProfileGenerator(rng=random.Random(7)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        path = self.store.profiles_dir / f"{profile.profile_id}.json"
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(raw["lifetime"], "saved")
        self.assertNotIn("PHY-", path.read_text(encoding="utf-8"))

    def test_corrupt_profile_is_quarantined_not_crashed(self):
        (self.store.profiles_dir / "not-json.json").write_text("{broken", encoding="utf-8")
        profiles = self.store.list_saved()
        self.assertEqual(profiles, [])
        warnings = self.store.take_warnings()
        self.assertTrue(any("not-json.json" in warning for warning in warnings))
        names = [path.name for path in self.store.profiles_dir.iterdir()]
        self.assertTrue(any(".corrupt-" in name for name in names))
        self.assertFalse((self.store.profiles_dir / "not-json.json").exists())

    def test_corrupt_session_is_discarded_on_open(self):
        self.store.session_dir.mkdir(parents=True, exist_ok=True)
        self.store.session_path.write_text("not json", encoding="utf-8")
        result = self.store.open_session()
        self.assertEqual(result.discarded, 0)
        self.assertTrue(any(".corrupt-" in warning for warning in result.warnings))
        self.assertTrue(self.store.session_path.exists())

    def test_saved_profile_backup_edit_and_restore_round_trip(self):
        profile = ProfileGenerator(rng=random.Random(8)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        backup = self.store.backup_saved(profile.profile_id, reason="edit")
        self.assertIsNotNone(backup)
        edited = replace(profile, name="Edited")
        self.store.save_saved(edited)
        restored = self.store.restore_profile_backup()
        self.assertEqual(restored, profile)
        self.assertEqual(self.store.load_saved(profile.profile_id), profile)
        backups = self.store.list_profile_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].reason, "restore")
        self.assertEqual(backups[0].profile_name, "Edited")
        again = self.store.restore_profile_backup()
        self.assertEqual(again, edited)
        self.assertEqual(self.store.load_saved(profile.profile_id), edited)

    def test_restore_with_tight_retention_keeps_selected_backup_until_written(self):
        profile = ProfileGenerator(rng=random.Random(19)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        backup = self.store.backup_saved(profile.profile_id, reason="edit")
        edited = replace(profile, name="Edited")
        self.store.save_saved(edited)
        self.store.update_backup_policy(BackupPolicy(max_age_days=30, max_backups=1, max_total_mb=200))
        restored = self.store.restore_profile_backup(backup.backup_id)
        self.assertEqual(restored, profile)
        self.assertEqual(self.store.load_saved(profile.profile_id), profile)
        backups = self.store.list_profile_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].reason, "restore")
        self.assertFalse(any("could not remove the used backup" in warning for warning in self.store.take_warnings()))
        again = self.store.restore_profile_backup()
        self.assertEqual(again, edited)

    def test_saved_profile_backup_delete_and_restore(self):
        profile = ProfileGenerator(rng=random.Random(9)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        backup = self.store.backup_saved(profile.profile_id, reason="delete")
        self.assertTrue(self.store.delete_saved(profile.profile_id))
        self.assertEqual(self.store.list_saved(), [])
        restored = self.store.restore_profile_backup(backup.backup_id)
        self.assertEqual(restored, profile)
        self.assertEqual(self.store.list_saved(), [profile])
        self.assertEqual(self.store.list_profile_backups(), [])

    def test_missing_or_corrupt_profile_backup_is_safe(self):
        with self.assertRaises(StorageError):
            self.store.restore_profile_backup()
        (self.store.profile_backups_dir / "broken.json").write_text("{broken", encoding="utf-8")
        self.assertEqual(self.store.list_profile_backups(), [])
        warnings = self.store.take_warnings()
        self.assertTrue(any("backup" in warning.lower() for warning in warnings))
        with self.assertRaises(StorageError):
            self.store.restore_profile_backup("missing")

    def test_backup_integrity_check_detects_tampering(self):
        profile = ProfileGenerator(rng=random.Random(10)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        backup = self.store.backup_saved(profile.profile_id, reason="edit")
        self.assertTrue(backup.verified)
        path = backup.path
        raw = json.loads(path.read_text(encoding="utf-8"))
        self.assertIn("profile_sha256", raw)
        raw["profile"]["name"] = "Tampered name"
        path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(self.store.list_profile_backups(), [])
        self.assertTrue(any("integrity" in warning.lower() for warning in self.store.take_warnings()))
        report = self.store.verify_profile_backups()
        self.assertEqual(report.failed, 1)
        self.assertEqual(report.verified, 0)
        with self.assertRaises(StorageError):
            self.store.restore_profile_backup(backup.backup_id)

    def test_legacy_backup_without_checksum_is_readable_but_unverified(self):
        profile = ProfileGenerator(rng=random.Random(11)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        self.store.delete_saved(profile.profile_id)
        backup_id = "20260101T000000000000-aaaaaaaa"
        payload = {
            "schema_version": 1,
            "backup_id": backup_id,
            "created_at": "2026-01-01T00:00:00Z",
            "reason": "delete",
            "profile_id": profile.profile_id,
            "profile": profile.to_dict(),
        }
        path = self.store.profile_backups_dir / f"{backup_id}.json"
        path.write_text(json.dumps(payload), encoding="utf-8")
        records = self.store.list_profile_backups()
        self.assertEqual(len(records), 1)
        self.assertFalse(records[0].verified)
        report = self.store.verify_profile_backups()
        self.assertEqual((report.verified, report.legacy, report.failed), (0, 1, 0))
        restored = self.store.restore_profile_backup(backup_id)
        self.assertEqual(restored, profile)

    def test_backup_retention_by_count_age_and_size(self):
        profile = ProfileGenerator(rng=random.Random(12)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        ids = [self.store.backup_saved(profile.profile_id, reason="edit").backup_id for _ in range(3)]
        self.assertEqual(len(self.store.list_profile_backups()), 3)
        self.store.update_backup_policy(BackupPolicy(max_age_days=30, max_backups=2, max_total_mb=200))
        removed = self.store.prune_profile_backups()
        self.assertEqual(removed, 1)
        records = self.store.list_profile_backups()
        self.assertEqual(len(records), 2)
        self.assertEqual(records[0].backup_id, ids[-1])
        self.assertEqual(records[1].backup_id, ids[-2])

        # Age expiry removes the older backup but always keeps the newest.
        records = self.store.list_profile_backups()
        oldest_path = records[1].path
        raw = json.loads(oldest_path.read_text(encoding="utf-8"))
        raw["created_at"] = "2020-01-01T00:00:00Z"
        oldest_path.write_text(json.dumps(raw), encoding="utf-8")
        self.assertEqual(self.store.prune_profile_backups(BackupPolicy(max_age_days=30)), 1)
        self.assertEqual(len(self.store.list_profile_backups()), 1)
        self.assertEqual(self.store.prune_profile_backups(BackupPolicy(max_age_days=0.000001)), 0)

        # Size limit keeps only the newest backup when the limit is very small.
        self.store.backup_saved(profile.profile_id, reason="edit")
        self.assertEqual(len(self.store.list_profile_backups()), 2)
        removed = self.store.prune_profile_backups(
            BackupPolicy(max_backups=0, max_age_days=0, max_total_mb=0.0001)
        )
        self.assertEqual(removed, 1)
        self.assertEqual(len(self.store.list_profile_backups()), 1)

    def test_automatic_prune_after_edit_backup(self):
        profile = ProfileGenerator(rng=random.Random(13)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        self.store.update_backup_policy(BackupPolicy(max_backups=2, max_age_days=30, max_total_mb=200))
        for _ in range(4):
            self.store.backup_saved(profile.profile_id, reason="edit")
        records = self.store.list_profile_backups()
        self.assertEqual(len(records), 2)

    def test_delete_selected_backup_removes_only_that_file(self):
        profile = ProfileGenerator(rng=random.Random(14)).generate(lifetime=Lifetime.SAVED)
        self.store.save_saved(profile)
        first = self.store.backup_saved(profile.profile_id, reason="edit")
        second = self.store.backup_saved(profile.profile_id, reason="edit")
        self.assertNotEqual(first.backup_id, second.backup_id)
        self.assertTrue(self.store.delete_profile_backup(first.backup_id))
        self.assertFalse(self.store.delete_profile_backup(first.backup_id))
        records = self.store.list_profile_backups()
        self.assertEqual([record.backup_id for record in records], [second.backup_id])

    def test_integer_backup_setting_rejects_fraction_with_warning(self):
        settings, warnings = AppSettings.from_dict(
            {"schema_version": 1, "backups": {"max_backups": 1.5}, "custom_game_paths": {}}
        )
        self.assertEqual(settings.backup_policy.max_backups, 100)
        self.assertTrue(any("max_backups" in warning for warning in warnings))

    def test_settings_file_loads_custom_paths_and_rejects_bad_values(self):
        custom = Path(self._temp.name) / "Games" / "Rust"
        custom.mkdir(parents=True, exist_ok=True)
        settings_file = self.data_dir / "settings.json"
        settings_file.write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "backups": {"max_age_days": -5, "max_backups": "many", "max_total_mb": 64},
                    "custom_game_paths": {"rust": [str(custom), "relative/path"], "robrun": []},
                }
            ),
            encoding="utf-8",
        )
        store = ProfileStore(self.data_dir)
        self.assertEqual(store.backup_policy.max_age_days, 30.0)
        self.assertEqual(store.backup_policy.max_backups, 100)
        self.assertEqual(store.backup_policy.max_total_mb, 64.0)
        self.assertEqual(store.settings.custom_rust_paths, (custom,))
        warnings = store.take_warnings()
        self.assertTrue(any("max_age_days" in warning for warning in warnings))
        self.assertTrue(any("not absolute" in warning for warning in warnings))

    def test_instance_lock_blocks_a_second_holder(self):
        first = InstanceLock(self.data_dir / ".instance.lock")
        second = InstanceLock(self.data_dir / ".instance.lock")
        first.acquire()
        self.addCleanup(first.release)
        with self.assertRaises(StorageError):
            second.acquire()
        first.release()
        second.acquire()
        second.release()


if __name__ == "__main__":
    unittest.main()
