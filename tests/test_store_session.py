import json
import random
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path

from hw_identity_sandbox.errors import ProfileFormatError, StorageError
from hw_identity_sandbox.generator import ProfileGenerator
from hw_identity_sandbox.models import Lifetime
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
