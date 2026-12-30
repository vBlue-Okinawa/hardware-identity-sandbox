"""Safety, isolation, cleaner-backup integrity, encryption and retention tests.

Every test uses temporary fixture folders. No real game, registry, hardware or
personal files are touched.
"""

from __future__ import annotations

import json
import os
import random
import shutil
import tempfile
import threading
import unittest
from pathlib import Path, PurePosixPath

from hw_identity_sandbox import backup_crypto
from hw_identity_sandbox.cleaner import (
    GROUP_RUST,
    CleanerCancelled,
    CleanerError,
    CleanerService,
)
from hw_identity_sandbox.errors import ProfileFormatError, StorageError
from hw_identity_sandbox.generator import ProfileGenerator
from hw_identity_sandbox.isolation import IsolationError, compute_isolation_root
from hw_identity_sandbox.models import Lifetime, utc_now
from hw_identity_sandbox.settings import BackupPolicy, load_settings
from hw_identity_sandbox.store import ProfileStore
from hw_identity_sandbox.cleaner.models import ScanResult


class FakeRegistry:
    def __init__(self, entries=None):
        self.entries = list(entries or [])

    def read_uninstall_entries(self):
        return [dict(entry) for entry in self.entries]


def write(path: Path, data: bytes = b"fixture") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _make_env(root: Path) -> dict[str, str]:
    local = root / "Local"
    roaming = root / "Roaming"
    temp = root / "TempDir"
    programs = root / "ProgramFiles"
    programs_x86 = root / "ProgramFilesX86"
    profile = root / "Profile"
    for folder in (local, roaming, temp, programs, programs_x86, profile):
        folder.mkdir(parents=True, exist_ok=True)
    return {
        "LOCALAPPDATA": str(local),
        "APPDATA": str(roaming),
        "TEMP": str(temp),
        "PROGRAMFILES": str(programs),
        "PROGRAMFILES(X86)": str(programs_x86),
        "USERPROFILE": str(profile),
    }


class SafetyIsolationTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-safety-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.env = _make_env(self.root)
        self.data_dir = self.root / "data"
        self.registry = FakeRegistry()

    def test_custom_environment_without_registry_reader_is_rejected(self):
        with self.assertRaises(ValueError):
            CleanerService(self.data_dir, env=self.env)
        self.assertFalse(self.data_dir.exists())

    def test_outside_real_like_install_is_ignored_and_never_cleaned(self):
        # Reproduce the audit incident: a fixture environment plus a registry
        # entry that points to an installation outside the fixture boundary.
        _outside_temp = tempfile.TemporaryDirectory(prefix="hwis-outside-")
        self.addCleanup(_outside_temp.cleanup)
        outside = Path(_outside_temp.name)
        install = outside / "Rust"
        write(install / "RustClient.exe", b"MZ-real-like")
        log = write(install / "output_log.txt", b"real-like log")
        cache = write(install / "temp" / "media.webm", b"video-bytes")
        self.registry.entries = [{"displayname": "Rust", "installlocation": str(install)}]
        cleaner = CleanerService(
            self.data_dir, env=self.env, registry_reader=self.registry
        )
        self.assertIsNotNone(cleaner.isolation_root)
        plan = cleaner.scan()
        roots = {os.path.normcase(str(c.root)) for c in plan.candidates}
        self.assertFalse(any("hwis-outside" in root for root in roots))
        self.assertFalse(any(install in (i.install_paths or ()) for i in plan.installations if i.group == GROUP_RUST))
        # Clean any fixture items; outside files must remain untouched.
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertEqual(result.errors, ())
        self.assertTrue(log.exists())
        self.assertTrue(cache.exists())
        self.assertEqual(log.read_bytes(), b"real-like log")

    def test_manifest_with_mismatched_transaction_id_is_ignored(self):
        write(Path(self.env["TEMP"]) / "Rust" / "a.tmp", b"fixture-a")
        cleaner = CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        txn = cleaner.transactions_dir / result.backup_id
        manifest_path = txn / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["transaction_id"] = "some-other-folder"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(cleaner.list_backups(), [])
        with self.assertRaises(CleanerError):
            cleaner.restore_backup(result.backup_id)
        self.assertEqual(cleaner.prune_backups(BackupPolicy(0, 1, 0)), 0)
        self.assertTrue(txn.exists())

    def test_broad_or_mixed_temporary_roots_fail_closed_before_store_creation(self):
        other = tempfile.TemporaryDirectory(prefix="hwis-other-")
        self.addCleanup(other.cleanup)
        mixed = dict(self.env)
        mixed["TEMP"] = str(Path(other.name) / "Temp")
        (Path(other.name) / "Temp").mkdir(parents=True, exist_ok=True)
        with self.assertRaises(IsolationError):
            CleanerService(self.data_dir, env=mixed, registry_reader=FakeRegistry())
        self.assertFalse(self.data_dir.exists())

    def test_fixture_boundary_outside_system_temp_is_rejected(self):
        # A fixture pointed at a permanent folder (for example a real game or
        # Documents folder) must fail closed. Only path resolution happens here;
        # nothing is created or changed.
        base = Path.home() / "Documents" / "hwis-nonexistent-fixture-boundary"
        with self.assertRaises(IsolationError):
            compute_isolation_root(base / "data", [base / "Local", base / "Temp"])
        self.assertFalse(base.exists())

    def test_real_mode_clean_requires_explicit_confirmation(self):
        cleaner = CleanerService(self.data_dir, env=None, registry_reader=FakeRegistry())
        empty_plan = ScanResult(utc_now(), 0.0, (), ())
        with self.assertRaises(CleanerError) as caught:
            cleaner.clean(empty_plan, [GROUP_RUST])
        self.assertIn("explicit confirmation", str(caught.exception))
        # Even with confirmation, a real-mode backup folder inside the system
        # temp folder is refused so temporary cleanup cannot delete backups.
        with self.assertRaises(CleanerError) as caught:
            cleaner.clean(empty_plan, [GROUP_RUST], confirm_real_host=True)
        self.assertIn("temporary directory", str(caught.exception))
        self.assertEqual(cleaner.list_backups(), [])

    def test_backup_from_another_isolation_boundary_is_refused_and_kept(self):
        write(Path(self.env["TEMP"]) / "Rust" / "a.tmp", b"fixture-a")
        first = CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())
        result = first.clean(first.scan(), [GROUP_RUST])
        self.assertTrue(result.backup_id)
        source = self.data_dir / "cleaner" / "transactions" / result.backup_id
        self.assertTrue(source.exists())

        with tempfile.TemporaryDirectory(prefix="hwis-second-") as second_root:
            second = Path(second_root)
            env2 = _make_env(second)
            data2 = second / "data"
            cleaner2 = CleanerService(data2, env=env2, registry_reader=FakeRegistry())
            copied = cleaner2.transactions_dir / result.backup_id
            shutil.copytree(source, copied)
            self.assertEqual(cleaner2.list_backups(), [])
            self.assertEqual(cleaner2.prune_backups(BackupPolicy(0, 1, 0)), 0)
            self.assertTrue(copied.exists())
            messages = cleaner2.recover_interrupted()
            self.assertTrue(any("another environment" in message for message in messages))
            self.assertTrue(copied.exists())
            with self.assertRaises(CleanerError):
                cleaner2.restore_backup(result.backup_id)
            with self.assertRaises(CleanerError):
                cleaner2.delete_backup(result.backup_id)
            self.assertTrue(copied.exists())

    def test_tampered_manifest_outside_boundary_blocks_restore_and_prune(self):
        write(Path(self.env["TEMP"]) / "Rust" / "a.tmp", b"fixture-a")
        write(Path(self.env["TEMP"]) / "Rust" / "b.tmp", b"fixture-b")
        cleaner = CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        backup = cleaner.list_backups()[0]
        manifest_path = backup.path / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["items"][0]["root"] = str(self.root.parent)  # outside boundary
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertEqual(cleaner.list_backups(), [])
        with self.assertRaises(CleanerError):
            cleaner.restore_backup(result.backup_id)
        with self.assertRaises(CleanerError):
            cleaner.delete_backup(result.backup_id)
        self.assertEqual(cleaner.prune_backups(BackupPolicy(0, 1, 0)), 0)
        self.assertTrue(manifest_path.exists())

    def test_custom_folder_outside_boundary_or_without_markers_is_rejected(self):
        cleaner = CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())
        outside = tempfile.TemporaryDirectory(prefix="hwis-outside-")
        self.addCleanup(outside.cleanup)
        outside_rust = Path(outside.name)
        write(outside_rust / "RustClient.exe", b"MZ")
        with self.assertRaises(CleanerError) as caught:
            cleaner.add_custom_path(GROUP_RUST, outside_rust)
        self.assertIn("boundary", str(caught.exception))
        plain = self.root / "NotAGame"
        plain.mkdir()
        with self.assertRaises(CleanerError) as caught:
            cleaner.add_custom_path(GROUP_RUST, plain)
        self.assertIn("RustClient.exe", str(caught.exception))
        self.assertEqual(cleaner.custom_paths()["rust"], ())
        rust = self.root / "PortableRust"
        write(rust / "RustClient.exe", b"MZ")
        added = cleaner.add_custom_path(GROUP_RUST, rust)
        self.assertEqual(added, (rust,))
        self.assertEqual(load_settings(self.data_dir)[0].custom_rust_paths, (rust,))
        self.assertEqual(cleaner.remove_custom_path(GROUP_RUST, rust), ())
        self.assertTrue((rust / "RustClient.exe").exists())

    def test_cleaner_scan_can_be_cancelled_without_changes(self):
        file_path = write(Path(self.env["TEMP"]) / "Rust" / "a.tmp", b"a")
        cleaner = CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())
        event = threading.Event()
        event.set()
        with self.assertRaises(CleanerCancelled):
            cleaner.scan(cancel_event=event)
        self.assertTrue(file_path.exists())
        self.assertEqual(cleaner.list_backups(), [])


class BackupIntegrityTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-bk-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.env = _make_env(self.root)
        self.data_dir = self.root / "data"
        self.registry = FakeRegistry()
        self.temp_rust = Path(self.env["TEMP"]) / "Rust"

    def make_cleaner(self):
        return CleanerService(self.data_dir, env=self.env, registry_reader=self.registry)

    def test_cleaner_backup_has_sha256_metadata_and_verifies(self):
        write(self.temp_rust / "a.tmp", b"alpha")
        write(self.temp_rust / "b.tmp", b"beta-beta")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(result.backup_id)
        records = cleaner.list_backups()
        self.assertEqual(len(records), 1)
        record = records[0]
        self.assertTrue(record.verified)
        self.assertFalse(record.encrypted)
        self.assertGreater(record.stored_bytes, 0)
        self.assertEqual(record.stored_bytes, record.size_bytes)
        self.assertIn(str(self.temp_rust), record.locations)
        manifest = json.loads((record.path / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["checksum_algorithm"], "sha256")
        self.assertEqual(manifest["encryption"], "none")
        self.assertEqual(len(manifest["items"]), 2)
        for item in manifest["items"]:
            self.assertEqual(len(item["sha256"]), 64)
        report = cleaner.verify_backups()
        self.assertEqual((report.verified, report.legacy, report.failed), (1, 0, 0))
        self.assertEqual(report.total_files, 2)
        self.assertEqual(report.total_bytes, len(b"alpha") + len(b"beta-beta"))

    def test_tampered_cleaner_backup_fails_sha256_and_is_kept(self):
        path = write(self.temp_rust / "a.tmp", b"original-data")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        backup = cleaner.list_backups()[0]
        manifest = json.loads((backup.path / "manifest.json").read_text(encoding="utf-8"))
        backup_file = backup.path.joinpath(*PurePosixPath(manifest["items"][0]["backup"]).parts)
        data = bytearray(backup_file.read_bytes())
        data[0] ^= 0xFF  # same size, different SHA-256
        backup_file.write_bytes(bytes(data))
        restored = cleaner.restore_backup(result.backup_id)
        self.assertFalse(restored.ok)
        self.assertEqual(restored.restored_files, 0)
        self.assertEqual(restored.remaining_files, 1)
        self.assertFalse(path.exists())
        self.assertTrue(backup_file.exists())
        self.assertTrue(any("SHA-256" in error for error in restored.errors))
        report = cleaner.verify_backups()
        self.assertEqual(report.failed, 1)
        self.assertEqual(report.verified, 0)

    def test_legacy_cleaner_backup_without_checksums_is_restored_by_size(self):
        path = write(self.temp_rust / "legacy.tmp", b"legacy-data")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        record = cleaner.list_backups()[0]
        manifest_path = record.path / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest.pop("checksum_algorithm", None)
        for item in manifest["items"]:
            item.pop("sha256", None)
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertFalse(cleaner.list_backups()[0].verified)
        report = cleaner.verify_backups()
        self.assertEqual((report.verified, report.legacy, report.failed), (0, 1, 0))
        restored = cleaner.restore_backup(result.backup_id)
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(path.read_bytes(), b"legacy-data")

    def test_missing_backup_file_is_reported_and_backup_is_kept(self):
        path_a = write(self.temp_rust / "a.tmp", b"first-data")
        path_b = write(self.temp_rust / "b.tmp", b"second-data")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        record = cleaner.list_backups()[0]
        manifest = json.loads((record.path / "manifest.json").read_text(encoding="utf-8"))
        missing = next(item for item in manifest["items"] if item["relative"] == "b.tmp")
        missing_file = record.path.joinpath(*PurePosixPath(missing["backup"]).parts)
        missing_file.unlink()
        restored = cleaner.restore_backup(result.backup_id)
        self.assertFalse(restored.ok)
        self.assertEqual(restored.restored_files, 1)
        self.assertEqual(restored.remaining_files, 1)
        self.assertTrue(path_a.exists())
        self.assertFalse(path_b.exists())
        self.assertTrue(any("missing" in error.lower() for error in restored.errors))
        self.assertTrue(record.path.exists())
        kept = cleaner.list_backups()
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].file_count, 1)
        # A second attempt must not silently mark the backup restored either.
        again = cleaner.restore_backup(result.backup_id)
        self.assertFalse(again.ok)
        self.assertTrue(record.path.exists())
        self.assertEqual(cleaner.list_backups()[0].backup_id, result.backup_id)

    def test_clean_records_size_of_file_that_grew_after_scan_and_restores(self):
        path = write(self.temp_rust / "grow.tmp", b"short")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        grown = b"short-plus-content-added-before-clean"
        path.write_bytes(grown)
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.backup_id)
        self.assertEqual(result.errors, ())
        record = cleaner.list_backups()[0]
        self.assertEqual(record.size_bytes, len(grown))
        self.assertEqual((cleaner.verify_backups().verified, cleaner.verify_backups().failed), (1, 0))
        restored = cleaner.restore_backup(result.backup_id)
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(path.read_bytes(), grown)

    def test_interrupted_cleanup_restores_file_that_grew_after_scan(self):
        cleaner = self.make_cleaner()
        txn_id = "20260101T000000000001-crash001"
        txn = cleaner.transactions_dir / txn_id
        write(txn / "files" / "00000-a.tmp", b"grown-after-the-scan-longer-content")
        manifest = {
            "schema_version": 1,
            "transaction_id": txn_id,
            "created_at": utc_now(),
            "state": "in_progress",
            "groups": ["rust"],
            "isolation_root": str(cleaner.isolation_root),
            "encryption": "none",
            "checksum_algorithm": "sha256",
            "items": [
                {
                    "root": str(self.temp_rust),
                    "relative": "a.tmp",
                    "backup": "files/00000-a.tmp",
                    "size": 5,  # stale size recorded before the log grew
                    "group": "rust",
                    "rule_id": "rust_install_temp",
                    "title": "Rust temp",
                }
            ],
            "moved_files": 0,
            "removed_bytes": 0,
            "stored_bytes": 0,
        }
        (txn / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        messages = cleaner.recover_interrupted()
        self.assertTrue(any("Recovered an interrupted cleanup" in message for message in messages), messages)
        self.assertEqual((self.temp_rust / "a.tmp").read_bytes(), b"grown-after-the-scan-longer-content")
        self.assertFalse(txn.exists())

    def test_retention_size_limit_counts_stored_backup_storage(self):
        cleaner = self.make_cleaner()
        write(self.temp_rust / "old.tmp", b"old")
        old = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        write(self.temp_rust / "new.tmp", b"new")
        new = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        newest_path = cleaner.transactions_dir / new.backup_id
        newest = json.loads((newest_path / "manifest.json").read_text(encoding="utf-8"))
        newest["removed_bytes"] = 1
        newest["stored_bytes"] = 2_000_000
        (newest_path / "manifest.json").write_text(json.dumps(newest), encoding="utf-8")
        removed = cleaner.prune_backups(BackupPolicy(max_age_days=0, max_backups=0, max_total_mb=1_000_000 / (1024 * 1024)))
        self.assertEqual(removed, 1)
        self.assertEqual([r.backup_id for r in cleaner.list_backups()], [new.backup_id])
        self.assertFalse((cleaner.transactions_dir / old.backup_id).exists())

    def test_selected_backup_restore_and_delete(self):
        write(self.temp_rust / "a.tmp", b"first")
        cleaner = self.make_cleaner()
        first = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        write(self.temp_rust / "b.tmp", b"second")
        second = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertNotEqual(first.backup_id, second.backup_id)
        restored = cleaner.restore_backup(first.backup_id)
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertTrue((self.temp_rust / "a.tmp").exists())
        self.assertEqual([r.backup_id for r in cleaner.list_backups()], [second.backup_id])
        self.assertTrue(cleaner.delete_backup(second.backup_id))
        self.assertFalse(cleaner.delete_backup(second.backup_id))
        self.assertEqual(cleaner.list_backups(), [])

    def test_retention_extreme_limits_always_keep_newest_and_zero_disables(self):
        cleaner = self.make_cleaner()
        ids = []
        for index in range(3):
            write(self.temp_rust / f"{index}.tmp", b"x" * (index + 1))
            result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
            self.assertTrue(result.backup_id)
            ids.append(result.backup_id)
        # Zero disables every limit.
        self.assertEqual(cleaner.prune_backups(BackupPolicy(0, 0, 0)), 0)
        self.assertEqual(len(cleaner.list_backups()), 3)
        # Extremely restrictive limits remove every older backup but keep newest.
        removed = cleaner.prune_backups(BackupPolicy(max_age_days=0.0000001, max_backups=1, max_total_mb=0.0000001))
        self.assertEqual(removed, 2)
        self.assertEqual([r.backup_id for r in cleaner.list_backups()], [ids[-1]])
        self.assertTrue((cleaner.transactions_dir / ids[-1]).exists())
        # A single newest backup is kept even when the size limit is tiny.
        self.assertEqual(cleaner.prune_backups(BackupPolicy(max_age_days=0.0000001, max_backups=1, max_total_mb=0.0000001)), 0)
        self.assertEqual(len(cleaner.list_backups()), 1)


@unittest.skipUnless(backup_crypto.encryption_available(), "Windows DPAPI is not available")
class BackupEncryptionTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-enc-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.env = _make_env(self.root)
        self.data_dir = self.root / "data"
        self.temp_rust = Path(self.env["TEMP"]) / "Rust"

    def test_dpapi_roundtrip_and_damaged_payload_errors(self):
        payload = b"sensitive backup data"
        encrypted = backup_crypto.protect_bytes(payload)
        self.assertTrue(backup_crypto.is_encrypted(encrypted))
        self.assertNotIn(payload, encrypted)
        self.assertEqual(backup_crypto.unprotect_bytes(encrypted), payload)
        damaged = bytearray(encrypted)
        damaged[-4] ^= 0x01
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.unprotect_bytes(bytes(damaged))
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.unprotect_bytes(b"not encrypted")

    def test_encrypted_cleaner_backup_verify_and_restore(self):
        source = write(self.temp_rust / "payload.tmp", b"top-secret-cleaner-content")
        cleaner = CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())
        cleaner.update_backup_encryption(True)
        self.assertTrue(load_settings(self.data_dir)[0].encrypt_backups)
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(result.backup_id)
        record = cleaner.list_backups()[0]
        self.assertTrue(record.encrypted)
        self.assertTrue(record.verified)
        backup_file = next(p for p in (record.path / "files").iterdir() if p.is_file())
        raw = backup_file.read_bytes()
        self.assertTrue(backup_crypto.is_encrypted(raw))
        self.assertNotIn(b"top-secret-cleaner-content", raw)
        report = cleaner.verify_backups()
        self.assertEqual((report.verified, report.legacy, report.failed), (1, 0, 0))
        restored = cleaner.restore_backup(result.backup_id)
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(source.read_bytes(), b"top-secret-cleaner-content")
        self.assertEqual(cleaner.list_backups(), [])

    def test_encrypted_cleaner_backup_rejects_tampering(self):
        source = write(self.temp_rust / "payload.tmp", b"secret-two")
        cleaner = CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())
        cleaner.update_backup_encryption(True)
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        record = cleaner.list_backups()[0]
        backup_file = next(p for p in (record.path / "files").iterdir() if p.is_file())
        backup_file.write_bytes(backup_file.read_bytes()[:-8] + b"AAAAAAA=")
        restored = cleaner.restore_backup(result.backup_id)
        self.assertFalse(restored.ok)
        self.assertFalse(source.exists())
        self.assertTrue(backup_file.exists())
        self.assertEqual(cleaner.verify_backups().failed, 1)

    def test_encrypted_saved_profile_backup_and_restore(self):
        store = ProfileStore(self.data_dir)
        store.update_backup_encryption(True)
        profile = ProfileGenerator(rng=random.Random(10)).generate(lifetime=Lifetime.SAVED)
        store.save_saved(profile)
        backup = store.backup_saved(profile.profile_id, reason="edit")
        self.assertIsNotNone(backup)
        raw = backup.path.read_bytes()
        self.assertTrue(backup_crypto.is_encrypted(raw))
        self.assertNotIn(profile.profile_id.encode(), raw)
        records = store.list_profile_backups()
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0].verified)
        store.delete_saved(profile.profile_id)
        store.restore_profile_backup(backup.backup_id)
        self.assertEqual(store.list_saved()[0].name, profile.name)
        report = store.verify_profile_backups()
        self.assertEqual((report.verified, report.failed), (0, 0))
        # A second backup created after encryption is verified on read.
        store.backup_saved(profile.profile_id, reason="delete")
        self.assertEqual(store.verify_profile_backups().verified, 1)
        # Damaged encrypted file is reported, not silently accepted.
        damaged_path = store.list_profile_backups()[0].path
        damaged_path.write_bytes(b"HWIS-ENC1\nAAAA")
        self.assertEqual(store.verify_profile_backups().failed, 1)
        with self.assertRaises((ProfileFormatError, StorageError)):
            store.restore_profile_backup()

    def test_encryption_setting_rejects_bad_values_and_persists(self):
        store = ProfileStore(self.data_dir)
        store.update_backup_encryption(True)
        self.assertTrue(load_settings(self.data_dir)[0].encrypt_backups)
        store.update_backup_encryption(False)
        self.assertFalse(load_settings(self.data_dir)[0].encrypt_backups)
        with self.assertRaises(TypeError):
            store.update_backup_encryption("yes")  # type: ignore[arg-type]

    def test_profile_retention_extreme_limits_and_zero_disables(self):
        store = ProfileStore(self.data_dir)
        profile = ProfileGenerator(rng=random.Random(11)).generate(lifetime=Lifetime.SAVED)
        store.save_saved(profile)
        for _ in range(3):
            store.backup_saved(profile.profile_id, reason="edit", prune=False)
        self.assertEqual(len(store.list_profile_backups()), 3)
        self.assertEqual(store.prune_profile_backups(BackupPolicy(0, 0, 0)), 0)
        self.assertEqual(len(store.list_profile_backups()), 3)
        removed = store.prune_profile_backups(BackupPolicy(max_age_days=0.0000001, max_backups=1, max_total_mb=0.0000001))
        self.assertEqual(removed, 2)
        self.assertEqual(len(store.list_profile_backups()), 1)


if __name__ == "__main__":
    unittest.main()
