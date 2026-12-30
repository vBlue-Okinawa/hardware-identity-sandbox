"""Passphrase encryption, safe cancellation and interrupted-restore recovery tests.

All tests use temporary fixture folders in the system temp directory, a fake
registry and an isolated cleaner boundary. No real game, registry, hardware or
personal files are touched.
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from hw_identity_sandbox import backup_crypto
from hw_identity_sandbox.cleaner import (
    GROUP_RUST,
    CleanerCancelled,
    CleanerError,
    CleanerService,
)
from hw_identity_sandbox.cleaner.models import RestoreResult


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


class CountingEvent:
    """Fake cancel event that becomes set after a number of checks."""

    def __init__(self, allow: int) -> None:
        self.allow = allow
        self.calls = 0

    def is_set(self) -> bool:
        self.calls += 1
        return self.calls > self.allow


class _FixtureCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-pass-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.env = _make_env(self.root)
        self.data_dir = self.root / "data"
        self.temp_rust = Path(self.env["TEMP"]) / "Rust"

    def make_cleaner(self):
        return CleanerService(self.data_dir, env=self.env, registry_reader=FakeRegistry())


class PassphraseCryptoTests(unittest.TestCase):
    @unittest.skipUnless(backup_crypto.passphrase_encryption_available(), "cryptography is not installed")
    def test_roundtrip_and_envelope_hides_plaintext(self):
        data = b"portable backup payload " * 20
        payload = backup_crypto.protect_bytes_with_passphrase(data, "correct horse battery")
        self.assertTrue(payload.startswith(backup_crypto.PASSPHRASE_MAGIC))
        self.assertFalse(backup_crypto.is_encrypted(payload))
        self.assertTrue(backup_crypto.is_passphrase_encrypted(payload))
        self.assertEqual(backup_crypto.encryption_kind(payload), "passphrase")
        self.assertNotIn(data, payload)
        self.assertEqual(
            backup_crypto.unprotect_bytes_with_passphrase(payload, "correct horse battery"), data
        )
        # A different nonce per call means two payloads differ.
        again = backup_crypto.protect_bytes_with_passphrase(data, "correct horse battery")
        self.assertNotEqual(payload, again)

    @unittest.skipUnless(backup_crypto.passphrase_encryption_available(), "cryptography is not installed")
    def test_wrong_passphrase_empty_passphrase_and_damage_fail_cleanly(self):
        payload = backup_crypto.protect_bytes_with_passphrase(b"secret", "passphrase-123")
        with self.assertRaises(backup_crypto.BackupCryptoError) as caught:
            backup_crypto.unprotect_bytes_with_passphrase(payload, "passphrase-124")
        self.assertIn("wrong", str(caught.exception).lower())
        for bad in ("", None, 123):
            with self.assertRaises(backup_crypto.BackupCryptoError):
                backup_crypto.unprotect_bytes_with_passphrase(payload, bad)  # type: ignore[arg-type]
        damaged = bytearray(payload)
        damaged[-1] ^= 0x5A
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.unprotect_bytes_with_passphrase(bytes(damaged), "passphrase-123")
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.unprotect_bytes_with_passphrase(payload[:-20], "passphrase-123")
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.unprotect_bytes_with_passphrase(b"HWIS-ENC2\nnot-json", "passphrase-123")
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.unprotect_bytes_with_passphrase(b"plain data", "passphrase-123")

    @unittest.skipUnless(backup_crypto.passphrase_encryption_available(), "cryptography is not installed")
    def test_tampered_header_parameters_are_rejected(self):
        payload = backup_crypto.protect_bytes_with_passphrase(b"secret", "passphrase-123")
        header_end = payload.index(b"\n", len(backup_crypto.PASSPHRASE_MAGIC))
        header = json.loads(payload[len(backup_crypto.PASSPHRASE_MAGIC) : header_end])
        header["n"] = 1 << 20  # would cost a lot of memory if trusted
        forged = backup_crypto.PASSPHRASE_MAGIC + json.dumps(header, separators=(",", ":")).encode() + payload[header_end:]
        with self.assertRaises(backup_crypto.BackupCryptoError) as caught:
            backup_crypto.unprotect_bytes_with_passphrase(forged, "passphrase-123")
        self.assertIn("damaged", str(caught.exception).lower())

    @unittest.skipUnless(backup_crypto.passphrase_encryption_available(), "cryptography is not installed")
    def test_short_or_invalid_creation_passphrase_is_rejected(self):
        with self.assertRaises(backup_crypto.BackupCryptoError) as caught:
            backup_crypto.protect_bytes_with_passphrase(b"data", "short")
        self.assertIn("at least 8", str(caught.exception))
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.protect_bytes_with_passphrase(b"data", None)  # type: ignore[arg-type]
        # Empty data encrypts and decrypts with a valid passphrase.
        empty = backup_crypto.protect_bytes_with_passphrase(b"", "long-enough-pass")
        self.assertEqual(backup_crypto.unprotect_bytes_with_passphrase(empty, "long-enough-pass"), b"")
        with self.assertRaises(backup_crypto.BackupCryptoError):
            backup_crypto.protect_bytes_with_passphrase(b"", "short")

    @unittest.skipUnless(backup_crypto.passphrase_encryption_available(), "cryptography is not installed")
    def test_self_test_passes_and_reports_ok(self):
        ok, state = backup_crypto.backup_encryption_self_test()
        self.assertTrue(ok)
        self.assertEqual(state, "ok")


@unittest.skipUnless(backup_crypto.passphrase_encryption_available(), "cryptography is not installed")
class PassphraseBackupTests(_FixtureCase):
    PASSPHRASE = "portable-secret-42"

    def test_passphrase_clean_verify_and_restore_roundtrip(self):
        source = write(self.temp_rust / "a.tmp", b"portable-payload")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST], passphrase=self.PASSPHRASE)
        self.assertTrue(result.backup_id)
        self.assertEqual(result.errors, ())
        self.assertFalse(source.exists())

        record = cleaner.list_backups()[0]
        self.assertEqual(record.encryption, "passphrase")
        self.assertTrue(record.encrypted)
        self.assertTrue(record.verified)
        manifest = json.loads((record.path / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["encryption"], "passphrase")
        self.assertTrue(manifest["items"][0]["encrypted"])
        backup_file = record.path / "files" / "00000-a.tmp"
        raw = backup_file.read_bytes()
        self.assertTrue(backup_crypto.is_passphrase_encrypted(raw))
        self.assertNotIn(b"portable-payload", raw)

        # Without a passphrase the backup is locked, not failed and not changed.
        locked = cleaner.verify_backups()
        self.assertEqual((locked.verified, locked.legacy, locked.locked, locked.failed), (0, 0, 1, 0))
        self.assertEqual(locked.issues, ())
        # A wrong passphrase fails verification but keeps the backup.
        wrong = cleaner.verify_backups(passphrase="wrong-passphrase")
        self.assertEqual(wrong.failed, 1)
        self.assertIn("cannot be decrypted", wrong.issues[0])
        self.assertTrue(backup_file.exists())
        # The correct passphrase verifies.
        report = cleaner.verify_backups(passphrase=self.PASSPHRASE)
        self.assertEqual((report.verified, report.failed, report.locked), (1, 0, 0))

        # Restore needs the right passphrase and never loses the backup on error.
        no_phrase = cleaner.restore_backup(result.backup_id)
        self.assertFalse(no_phrase.ok)
        self.assertEqual(no_phrase.restored_files, 0)
        self.assertEqual(no_phrase.remaining_files, 1)
        self.assertTrue(any("passphrase" in error.lower() for error in no_phrase.errors))
        self.assertFalse(source.exists())
        self.assertTrue(backup_file.exists())

        wrong_phrase = cleaner.restore_backup(result.backup_id, passphrase="wrong-passphrase")
        self.assertFalse(wrong_phrase.ok)
        self.assertEqual(wrong_phrase.restored_files, 0)
        self.assertFalse(source.exists())
        self.assertTrue(backup_file.exists())
        self.assertEqual(cleaner.list_backups()[0].file_count, 1)
        self.assertEqual(len(wrong_phrase.errors), 1)
        self.assertIn("passphrase is incorrect", wrong_phrase.errors[0])
        self.assertIn("was not changed", wrong_phrase.message)
        # The failed attempt leaves the manifest untouched and ready for a retry.
        retry_manifest = json.loads((record_path := cleaner.list_backups()[0].path / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(retry_manifest["state"], "completed")
        self.assertNotIn("restore_started_at", retry_manifest)
        self.assertNotIn("recovery_errors", retry_manifest)
        self.assertTrue(record_path.exists())

        restored = cleaner.restore_backup(result.backup_id, passphrase=self.PASSPHRASE)
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(source.read_bytes(), b"portable-payload")
        self.assertEqual(cleaner.list_backups(), [])

    def test_short_passphrase_rejected_before_any_file_moves(self):
        source = write(self.temp_rust / "a.tmp", b"stay-here")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        with self.assertRaises(CleanerError) as caught:
            cleaner.clean(plan, [GROUP_RUST], passphrase="short")
        self.assertIn("at least 8", str(caught.exception))
        self.assertTrue(source.exists())
        self.assertEqual(list(cleaner.transactions_dir.iterdir()), [])
        self.assertEqual(cleaner.list_backups(), [])

    def test_corrupted_passphrase_backup_is_kept_and_never_restored(self):
        source = write(self.temp_rust / "a.tmp", b"valuable-content")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST], passphrase=self.PASSPHRASE)
        record = cleaner.list_backups()[0]
        backup_file = record.path / "files" / "00000-a.tmp"
        data = bytearray(backup_file.read_bytes())
        data[-1] ^= 0xFF
        backup_file.write_bytes(bytes(data))
        self.assertFalse(source.exists())
        report = cleaner.verify_backups(passphrase=self.PASSPHRASE)
        self.assertEqual(report.failed, 1)
        restored = cleaner.restore_backup(result.backup_id, passphrase=self.PASSPHRASE)
        self.assertFalse(restored.ok)
        self.assertFalse(source.exists())
        self.assertTrue(backup_file.exists())
        self.assertEqual(cleaner.list_backups()[0].file_count, 1)
        # A damaged encrypted file that lost its header is still reported, not deleted.
        backup_file.write_bytes(b"HWIS-ENC2\n{\"cipher\":\"aes-256-gcm\"}\n" + b"\x00" * 40)
        truncated = cleaner.restore_backup(result.backup_id, passphrase=self.PASSPHRASE)
        self.assertFalse(truncated.ok)
        self.assertFalse(source.exists())
        self.assertTrue(backup_file.exists())

    def test_passphrase_backup_can_be_pruned_and_deleted_without_passphrase(self):
        write(self.temp_rust / "a.tmp", b"first")
        cleaner = self.make_cleaner()
        first = cleaner.clean(cleaner.scan(), [GROUP_RUST], passphrase=self.PASSPHRASE)
        write(self.temp_rust / "b.tmp", b"second")
        second = cleaner.clean(cleaner.scan(), [GROUP_RUST], passphrase=self.PASSPHRASE)
        self.assertTrue(cleaner.delete_backup(first.backup_id))
        self.assertEqual([r.backup_id for r in cleaner.list_backups()], [second.backup_id])
        self.assertEqual(cleaner.prune_backups(policy=None), 0)


class CleanCancellationTests(_FixtureCase):
    def test_cancel_before_start_changes_nothing(self):
        files = [write(self.temp_rust / name, f"data-{name}".encode()) for name in ("a.tmp", "b.tmp")]
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        event = threading.Event()
        event.set()
        with self.assertRaises(CleanerCancelled) as caught:
            cleaner.clean(plan, [GROUP_RUST], cancel_event=event)
        self.assertIn("No files were moved", str(caught.exception))
        for path in files:
            self.assertTrue(path.exists())
        self.assertEqual(list(cleaner.transactions_dir.iterdir()), [])

    def test_cancel_during_clean_restores_every_moved_file(self):
        payloads = {f"f{index}.tmp": f"content-{index}".encode() for index in range(6)}
        files = {name: write(self.temp_rust / name, data) for name, data in payloads.items()}
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        event = threading.Event()

        def progress(stage, done, total):
            if stage == "cleaning" and done >= 1:
                event.set()

        with self.assertRaises(CleanerCancelled) as caught:
            cleaner.clean(plan, [GROUP_RUST], progress=progress, cancel_event=event)
        self.assertIn("restored", str(caught.exception).lower())
        self.assertEqual(event.is_set(), True)
        for name, path in files.items():
            self.assertTrue(path.exists(), msg=f"not restored after cancel: {name}")
            self.assertEqual(path.read_bytes(), payloads[name])
        self.assertEqual(list(cleaner.transactions_dir.iterdir()), [])
        self.assertEqual(cleaner.list_backups(), [])

    def test_cancel_during_passphrase_clean_rolls_back_with_decryption(self):
        payloads = {f"p{index}.tmp": os.urandom(64) for index in range(4)}
        files = {name: write(self.temp_rust / name, data) for name, data in payloads.items()}
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        event = threading.Event()

        def progress(stage, done, total):
            if stage == "cleaning" and done >= 1:
                event.set()

        with self.assertRaises(CleanerCancelled):
            cleaner.clean(
                plan,
                [GROUP_RUST],
                progress=progress,
                cancel_event=event,
                passphrase="cancel-secret-99",
            )
        for name, path in files.items():
            self.assertTrue(path.exists(), msg=f"not restored after cancel: {name}")
            self.assertEqual(path.read_bytes(), payloads[name])
        self.assertEqual(list(cleaner.transactions_dir.iterdir()), [])


class RestoreCancellationTests(_FixtureCase):
    def _make_backup(self, count=3):
        payloads = {}
        for index in range(count):
            name = f"r{index}.tmp"
            payloads[name] = f"restore-content-{index}".encode() * 4
            write(self.temp_rust / name, payloads[name])
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(result.backup_id)
        return cleaner, result.backup_id, payloads

    def test_cancel_during_restore_stops_between_files_and_keeps_the_rest(self):
        cleaner, backup_id, payloads = self._make_backup(3)
        # Allow one item to restore, then request cancellation.
        event = CountingEvent(allow=1)
        result = cleaner.restore_backup(backup_id, cancel_event=event)
        self.assertIsInstance(result, RestoreResult)
        self.assertTrue(result.cancelled)
        self.assertTrue(result.ok, msg=result.message)
        self.assertEqual(result.restored_files, 1)
        self.assertEqual(result.remaining_files, 2)
        self.assertIn("cancelled", result.message.lower())
        restored = [name for name, data in payloads.items() if (self.temp_rust / name).exists()]
        self.assertEqual(len(restored), 1)
        self.assertEqual((self.temp_rust / restored[0]).read_bytes(), payloads[restored[0]])
        records = cleaner.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].backup_id, backup_id)
        self.assertEqual(records[0].file_count, 2)
        manifest = json.loads((records[0].path / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["state"], "completed")
        self.assertNotIn("restore_started_at", manifest)
        # A second restore finishes the remaining files exactly.
        finished = cleaner.restore_backup(backup_id)
        self.assertTrue(finished.ok, msg=finished.message)
        self.assertFalse(finished.cancelled)
        self.assertEqual(finished.restored_files, 2)
        self.assertEqual(finished.remaining_files, 0)
        for name, data in payloads.items():
            self.assertEqual((self.temp_rust / name).read_bytes(), data)
        self.assertEqual(cleaner.list_backups(), [])

    def test_cancel_before_first_restore_keeps_the_complete_backup(self):
        cleaner, backup_id, payloads = self._make_backup(2)
        event = CountingEvent(allow=0)
        result = cleaner.restore_backup(backup_id, cancel_event=event)
        self.assertTrue(result.cancelled)
        self.assertEqual(result.restored_files, 0)
        self.assertEqual(result.remaining_files, 2)
        for name in payloads:
            self.assertFalse((self.temp_rust / name).exists())
        self.assertEqual(cleaner.list_backups()[0].file_count, 2)

    def test_cancel_before_passphrase_and_wrong_passphrase_do_not_change_backup_state(self):
        payload = write(self.temp_rust / "enc.tmp", b"encrypted-restore")
        cleaner = self.make_cleaner()
        cleaned = cleaner.clean(cleaner.scan(), [GROUP_RUST], passphrase="restore-secret-7")
        self.assertTrue(cleaned.backup_id)
        wrong = cleaner.restore_backup(cleaned.backup_id, passphrase="not-the-passphrase")
        self.assertFalse(wrong.ok)
        self.assertTrue(cleaner.list_backups())
        event = CountingEvent(allow=0)
        cancelled = cleaner.restore_backup(cleaned.backup_id, passphrase="restore-secret-7", cancel_event=event)
        self.assertTrue(cancelled.cancelled)
        self.assertEqual(cleaner.list_backups()[0].file_count, 1)
        completed = cleaner.restore_backup(cleaned.backup_id, passphrase="restore-secret-7")
        self.assertTrue(completed.ok, msg=completed.message)
        self.assertEqual(payload.read_bytes(), b"encrypted-restore")

    def test_verify_can_be_cancelled_without_changes(self):
        cleaner, backup_id, _payloads = self._make_backup(2)
        backup_file = cleaner.list_backups()[0].path / "files" / "00000-r0.tmp"
        before = backup_file.read_bytes()
        event = threading.Event()
        event.set()
        with self.assertRaises(CleanerCancelled):
            cleaner.verify_backups(cancel_event=event)
        self.assertTrue(backup_file.exists())
        self.assertEqual(backup_file.read_bytes(), before)
        self.assertEqual(cleaner.verify_backups().verified, 1)


class InterruptedRestoreRecoveryTests(_FixtureCase):
    def _make_backup(self, count=2):
        payloads = {}
        for index in range(count):
            name = f"c{index}.tmp"
            payloads[name] = f"crash-content-{index}".encode()
            write(self.temp_rust / name, payloads[name])
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(result.backup_id)
        record = cleaner.list_backups()[0]
        return cleaner, record, payloads

    def _mark_restoring(self, record) -> dict:
        manifest_path = record.path / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["state"] = "restoring"
        manifest["restore_started_at"] = "2026-01-01T00:00:00Z"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        return manifest

    def _backup_file(self, record, relative: str) -> Path:
        manifest = json.loads((record.path / "manifest.json").read_text(encoding="utf-8"))
        item = next(entry for entry in manifest["items"] if entry["relative"] == relative)
        return record.path.joinpath(*Path(item["backup"]).parts)

    def test_interrupted_restore_reconciles_restored_and_remaining_files(self):
        cleaner, record, payloads = self._make_backup(2)
        self._mark_restoring(record)
        # Simulate one file already restored and its backup removed, then a crash.
        first_backup = self._backup_file(record, "c0.tmp")
        first_backup.unlink()
        write(self.temp_rust / "c0.tmp", payloads["c0.tmp"])
        self.assertTrue(self._backup_file(record, "c1.tmp").exists())

        messages = cleaner.recover_interrupted()
        self.assertTrue(any("Recovered an interrupted restore" in message for message in messages), messages)
        records = cleaner.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].file_count, 1)
        self.assertEqual((self.temp_rust / "c0.tmp").read_bytes(), payloads["c0.tmp"])
        manifest = json.loads((records[0].path / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["state"], "completed")
        self.assertEqual([item["relative"] for item in manifest["items"]], ["c1.tmp"])
        restored = cleaner.restore_backup(record.backup_id)
        self.assertTrue(restored.ok, msg=restored.message)
        for name, data in payloads.items():
            self.assertEqual((self.temp_rust / name).read_bytes(), data)
        self.assertEqual(cleaner.list_backups(), [])

    def test_interrupted_restore_removes_our_leftover_restore_part_file(self):
        cleaner, record, payloads = self._make_backup(1)
        self._mark_restoring(record)
        part = write(self.temp_rust / "c0.tmp.restore-part", b"half-written")
        messages = cleaner.recover_interrupted()
        self.assertTrue(any("Recovered an interrupted restore" in message for message in messages), messages)
        self.assertFalse(part.exists())
        self.assertFalse((self.temp_rust / "c0.tmp").exists())
        self.assertEqual(cleaner.list_backups()[0].file_count, 1)
        restored = cleaner.restore_backup(record.backup_id)
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual((self.temp_rust / "c0.tmp").read_bytes(), payloads["c0.tmp"])

    def test_interrupted_restore_with_backup_and_target_missing_needs_attention(self):
        cleaner, record, _payloads = self._make_backup(1)
        self._mark_restoring(record)
        backup_file = self._backup_file(record, "c0.tmp")
        backup_file.unlink()
        messages = cleaner.recover_interrupted()
        self.assertTrue(any("needs attention" in message for message in messages), messages)
        self.assertTrue(record.path.exists())
        self.assertEqual(cleaner.list_backups(), [])
        manifest = json.loads((record.path / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["state"], "needs_attention")
        self.assertTrue(manifest["recovery_errors"])
        with self.assertRaises(CleanerError):
            cleaner.restore_backup(record.backup_id)
        self.assertEqual(cleaner.prune_backups(), 0)
        self.assertTrue(record.path.exists())

    def test_interrupted_restore_that_finished_removes_its_backup_folder(self):
        cleaner, record, payloads = self._make_backup(2)
        self._mark_restoring(record)
        for name, data in payloads.items():
            self._backup_file(record, name).unlink()
            write(self.temp_rust / name, data)
        messages = cleaner.recover_interrupted()
        self.assertTrue(any("Recovered an interrupted restore" in message for message in messages), messages)
        self.assertFalse(record.path.exists())
        self.assertEqual(cleaner.list_backups(), [])
        for name, data in payloads.items():
            self.assertEqual((self.temp_rust / name).read_bytes(), data)

    def test_new_cleaner_instance_recovers_interrupted_restore_at_startup(self):
        cleaner, record, payloads = self._make_backup(2)
        self._mark_restoring(record)
        self._backup_file(record, "c0.tmp").unlink()
        write(self.temp_rust / "c0.tmp", payloads["c0.tmp"])
        second = self.make_cleaner()
        records = second.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].file_count, 1)
        self.assertTrue(any("interrupted restore" in note for note in second._startup_recovered))

    def test_restore_parts_are_cleaned_after_interrupted_cleanup_rollback(self):
        cleaner = self.make_cleaner()
        txn_id = "20260101T000000000002-crash002"
        txn = cleaner.transactions_dir / txn_id
        write(txn / "files" / "00000-a.tmp", b"backup-content")
        manifest = {
            "schema_version": 1,
            "transaction_id": txn_id,
            "created_at": "2026-01-01T00:00:00Z",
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
                    "size": 14,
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
        part = write(self.temp_rust / "a.tmp.restore-part", b"stale")
        messages = cleaner.recover_interrupted()
        self.assertTrue(any("interrupted cleanup" in message for message in messages), messages)
        self.assertFalse(part.exists())
        self.assertEqual((self.temp_rust / "a.tmp").read_bytes(), b"backup-content")
        self.assertFalse(txn.exists())


class InterruptedPassphraseCleanupTests(_FixtureCase):
    """A crash during a passphrase cleanup must leave a restorable backup."""

    def _prepare(self, *, with_journal: bool) -> str:
        moved_name, kept_name = "m0.tmp", "m1.tmp"
        write(self.temp_rust / moved_name, b"moved-encrypted-content")
        write(self.temp_rust / kept_name, b"not-moved-content")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST], passphrase="recover-pass-9")
        self.assertTrue(result.backup_id)
        txn = cleaner.list_backups()[0].path
        manifest = json.loads((txn / "manifest.json").read_text(encoding="utf-8"))
        moved_item = next(item for item in manifest["items"] if item["relative"] == moved_name)
        kept_item = next(item for item in manifest["items"] if item["relative"] == kept_name)
        # Simulate a crash after the first file moved: the second file was not
        # moved, so its backup does not exist and its original is still there.
        txn.joinpath(*Path(kept_item["backup"]).parts).unlink()
        write(self.temp_rust / kept_name, b"not-moved-content")
        manifest["state"] = "in_progress"
        manifest.pop("completed_at", None)
        manifest["moved_files"] = 0
        if with_journal:
            (txn / "journal.jsonl").write_text(json.dumps(moved_item) + "\n", encoding="utf-8")
        # A live crash manifest has planned items only, without file metadata.
        for item in manifest["items"]:
            for key in ("sha256", "encrypted", "backup_size"):
                item.pop(key, None)
        (txn / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return txn.name

    def _assert_recovered(self, *, with_journal: bool) -> None:
        txn_id = self._prepare(with_journal=with_journal)
        second = self.make_cleaner()
        records = second.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].backup_id, txn_id)
        self.assertEqual(records[0].file_count, 1)
        self.assertEqual(records[0].encryption, "passphrase")
        self.assertTrue(
            any("passphrase-encrypted cleanup" in message and "restorable backup" in message for message in second._startup_recovered),
            second._startup_recovered,
        )
        report = second.verify_backups(passphrase="recover-pass-9")
        if with_journal:
            self.assertEqual((report.verified, report.legacy, report.failed), (1, 0, 0), report.issues)
        else:
            self.assertEqual((report.verified, report.legacy, report.failed), (0, 1, 0), report.issues)
        wrong = second.restore_backup(txn_id, passphrase="wrong-passphrase")
        self.assertFalse(wrong.ok)
        self.assertEqual(second.list_backups()[0].file_count, 1)
        restored = second.restore_backup(txn_id, passphrase="recover-pass-9")
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(restored.restored_files, 1)
        self.assertEqual((self.temp_rust / "m0.tmp").read_bytes(), b"moved-encrypted-content")
        self.assertEqual((self.temp_rust / "m1.tmp").read_bytes(), b"not-moved-content")
        self.assertEqual(second.list_backups(), [])

    def test_interrupted_passphrase_cleanup_with_journal_becomes_restorable_backup(self):
        self._assert_recovered(with_journal=True)

    def test_interrupted_passphrase_cleanup_without_journal_is_still_restorable(self):
        self._assert_recovered(with_journal=False)

    def test_real_stop_during_passphrase_clean_promotes_journaled_files(self):
        """Stop clean() with KeyboardInterrupt mid-loop, as a hard stop would."""
        first = write(self.temp_rust / "z0.tmp", b"first-moved-content")
        second = write(self.temp_rust / "z1.tmp", b"second-not-moved")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        real_replace = os.replace
        calls = {"count": 0}

        def replace_then_interrupt(src, dst):
            if "transactions" in str(dst) and ".part" not in str(dst) and Path(dst).name != "manifest.json":
                calls["count"] += 1
                if calls["count"] == 2:
                    raise KeyboardInterrupt("Simulated forced stop")
            return real_replace(src, dst)

        with patch("hw_identity_sandbox.cleaner.service.os.replace", side_effect=replace_then_interrupt):
            with self.assertRaises(KeyboardInterrupt):
                cleaner.clean(plan, [GROUP_RUST], passphrase="crash-pass-77")
        self.assertFalse(first.exists())
        self.assertEqual(second.read_bytes(), b"second-not-moved")
        transactions = [p for p in cleaner.transactions_dir.iterdir() if p.is_dir()]
        self.assertEqual(len(transactions), 1)
        self.assertTrue((transactions[0] / "journal.jsonl").is_file())

        recovered = self.make_cleaner()
        records = recovered.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].file_count, 1)
        self.assertEqual(records[0].encryption, "passphrase")
        report = recovered.verify_backups(passphrase="crash-pass-77")
        self.assertEqual((report.verified, report.legacy, report.failed), (1, 0, 0), report.issues)
        done = recovered.restore_backup(records[0].backup_id, passphrase="crash-pass-77")
        self.assertTrue(done.ok, msg=done.message)
        self.assertEqual(first.read_bytes(), b"first-moved-content")
        self.assertEqual(second.read_bytes(), b"second-not-moved")
        self.assertEqual(recovered.list_backups(), [])

    def test_promotion_ignores_corrupt_journal_value_types(self):
        txn_id = self._prepare(with_journal=True)
        cleaner = self.make_cleaner()
        txn = cleaner.transactions_dir / txn_id
        manifest_path = txn / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["state"] = "in_progress"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        (txn / "journal.jsonl").write_text(
            json.dumps({"backup": "files/00000-m0.tmp", "size": "huge", "backup_size": None, "sha256": 5}) + "\n"
            + json.dumps({"backup": "files/00001-m1.tmp", "size": True}) + "\n",
            encoding="utf-8",
        )
        recovered = self.make_cleaner()
        records = recovered.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].file_count, 1)
        done = recovered.restore_backup(records[0].backup_id, passphrase="recover-pass-9")
        self.assertTrue(done.ok, msg=done.message)
        self.assertEqual((self.temp_rust / "m0.tmp").read_bytes(), b"moved-encrypted-content")


class EncryptedEmptyFileTests(_FixtureCase):
    """Empty files must clean, verify and restore with encryption on."""

    def _roundtrip(self, *, passphrase: str | None) -> None:
        write(self.temp_rust / "empty.log", b"")
        write(self.temp_rust / "full.log", b"payload-data")
        cleaner = self.make_cleaner()
        if passphrase is None:
            if not backup_crypto.encryption_available():
                self.skipTest("Windows DPAPI is not available")
            cleaner.update_backup_encryption(True)
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST], passphrase=passphrase)
        self.assertEqual(result.errors, ())
        self.assertEqual(result.file_count, 2)
        self.assertTrue(result.backup_id)
        self.assertFalse((self.temp_rust / "empty.log").exists())
        record = cleaner.list_backups()[0]
        self.assertEqual(record.encryption, "passphrase" if passphrase is not None else "dpapi")
        report = cleaner.verify_backups(passphrase=passphrase)
        self.assertEqual((report.verified, report.locked, report.failed), (1, 0, 0), report.issues)
        restored = cleaner.restore_backup(result.backup_id, passphrase=passphrase)
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual((self.temp_rust / "empty.log").read_bytes(), b"")
        self.assertEqual((self.temp_rust / "full.log").read_bytes(), b"payload-data")

    def test_passphrase_encrypted_empty_file_roundtrip(self):
        if not backup_crypto.passphrase_encryption_available():
            self.skipTest("cryptography is not installed")
        self._roundtrip(passphrase="empty-pass-99")

    def test_dpapi_encrypted_empty_file_roundtrip(self):
        self._roundtrip(passphrase=None)


if __name__ == "__main__":
    unittest.main()
