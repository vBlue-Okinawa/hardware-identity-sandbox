"""Game Cleaner tests. All fixtures live in temporary folders; no real game data is used."""

from __future__ import annotations

import json
import os
import tempfile
import time
import unittest
from dataclasses import replace
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from hw_identity_sandbox.capabilities import MockCapabilityProvider
from hw_identity_sandbox.cleaner import (
    GROUP_ROBRUN,
    GROUP_RUST,
    GROUP_SANDBOX,
    CleanerError,
    CleanerService,
    CleanupCandidate,
)
from hw_identity_sandbox.inventory import MockInventoryProvider
from hw_identity_sandbox.service import SandboxService
from hw_identity_sandbox.settings import BackupPolicy


class FakeRegistry:
    def __init__(self, entries=None):
        self.entries = list(entries or [])

    def read_uninstall_entries(self):
        return [dict(entry) for entry in self.entries]


def write(path: Path, data: bytes = b"x") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


class CleanerTestBase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-cleaner-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.local = self.root / "Local"
        self.roaming = self.root / "Roaming"
        self.temp = self.root / "TempDir"
        self.programs = self.root / "ProgramFiles"
        self.programs_x86 = self.root / "ProgramFilesX86"
        self.profile = self.root / "Profile"
        for folder in (self.local, self.roaming, self.temp, self.programs, self.programs_x86, self.profile):
            folder.mkdir(parents=True, exist_ok=True)
        self.env = {
            "LOCALAPPDATA": str(self.local),
            "APPDATA": str(self.roaming),
            "TEMP": str(self.temp),
            "PROGRAMFILES": str(self.programs),
            "PROGRAMFILES(X86)": str(self.programs_x86),
            "USERPROFILE": str(self.profile),
        }
        self.data_dir = self.root / "data"
        self.registry = FakeRegistry()
        self.expected_rust: dict[Path, bytes] = {}
        self.expected_robrun: dict[Path, bytes] = {}
        self.kept: dict[Path, bytes] = {}

    def make_cleaner(self, *, sandbox_service=None, env=None, registry=None) -> CleanerService:
        return CleanerService(
            self.data_dir,
            sandbox_service=sandbox_service,
            env=self.env if env is None else env,
            registry_reader=self.registry if registry is None else registry,
        )

    def make_sandbox_service(self) -> SandboxService:
        service = SandboxService(
            self.data_dir,
            inventory_provider=MockInventoryProvider(),
            capability_provider=MockCapabilityProvider(),
        )
        self.addCleanup(service.close)
        return service

    def add_game_fixture(self) -> None:
        # ---- Rust install (default Steam library) and output logs
        rust_install = self.programs / "Steam" / "steamapps" / "common" / "Rust"
        write(rust_install / "RustClient.exe", b"MZ-binary-kept")
        self.kept[rust_install / "RustClient.exe"] = b"MZ-binary-kept"
        output = rust_install / "RustClient_Data"
        self.add_expected_rust(output / "output_log_1.txt", b"log-one")
        self.add_expected_rust(output / "output_log_2.txt", b"log-two")
        self.add_kept(output / "important.dat", b"data-kept")

        # ---- Rust cache, logs, temp and crash dumps
        cache = self.local / "Rust" / "cache"
        self.add_expected_rust(cache / "shader.cache", b"cache" * 20)
        self.add_kept(cache / "keep.ini", b"config-kept")
        self.add_kept(cache / "EasyAntiCheat" / "ac.cache", b"anticheat-kept")
        self.add_kept(cache / "saved_settings.log", b"saved-kept")
        self.add_kept(cache / "notes.txt", b"unrelated-kept")
        logs = self.local / "Rust" / "logs"
        self.add_expected_rust(logs / "client.log", b"log" * 10)
        self.add_expected_rust(logs / "old.log.1", b"old-log")
        self.add_kept(logs / "keep.cfg", b"cfg-kept")
        temp_rust = self.temp / "Rust"
        self.add_expected_rust(temp_rust / "a.tmp", b"tmp-a")
        self.add_expected_rust(temp_rust / "nested" / "b.log", b"tmp-b")
        self.add_kept(temp_rust / "nested" / "keep.bin", b"keep-bin")
        self.add_kept(temp_rust / "nested" / "config.tmp", b"config-tmp-kept")
        crash = self.local / "CrashDumps"
        self.add_expected_rust(crash / "RustClient_1.dmp", b"dump-one")
        self.add_expected_rust(crash / "Rust.dmp", b"dump-two")
        self.add_kept(crash / "other_app.dmp", b"other-dump-kept")

        # ---- Robrun custom install found through an uninstall entry
        custom_install = self.root / "CustomApps" / "Robrun"
        write(custom_install / "Robrun.exe", b"MZ-robrun-kept")
        self.kept[custom_install / "Robrun.exe"] = b"MZ-robrun-kept"
        self.registry.entries = [{"displayname": "Robrun", "installlocation": str(custom_install)}]
        rob = self.local / "Robrun"
        self.add_expected_robrun(rob / "cache" / "asset.cache", b"rob-cache" * 8)
        self.add_kept(rob / "cache" / "settings.ini", b"rob-settings")
        self.add_kept(rob / "cache" / "credential_cache.cache", b"rob-cred")
        self.add_expected_robrun(rob / "logs" / "run.log", b"rob-log" * 8)
        self.add_expected_robrun(rob / "logs" / "run.log.1", b"rob-old")
        self.add_kept(rob / "logs" / "prefs.json", b"rob-prefs")
        self.add_kept(rob / "config.json", b"rob-config")
        self.add_kept(rob / "saves" / "slot.dat", b"rob-save")
        self.add_expected_robrun(self.temp / "ROB RUN" / "t.tmp", b"rob-tmp")
        self.add_expected_robrun(self.local / "Temp" / "ROB RUN" / "x.log", b"rob-local-log")
        self.add_expected_robrun(crash / "Robrun_1.dmp", b"rob-dump")
        self.add_expected_robrun(crash / "ROB RUN crash.dmp", b"rob-dump-2")
        self.add_kept(crash / "Roblox.dmp", b"unrelated-kept")

        # ---- Robrun Unity user-data layout observed on the host (read-only)
        real_data = self.profile / "AppData" / "LocalLow" / "Kefir" / "ROB RUN"
        self.add_expected_robrun(real_data / "Player.log", b"player-log" * 8)
        self.add_expected_robrun(real_data / "Player-prev.log", b"player-prev" * 8)
        self.add_kept(real_data / "settings" / "settings_steam_4262460.dat", b"settings-kept")
        self.add_kept(real_data / "player_prefs" / "player_prefs_steam.dat", b"prefs-kept")
        self.add_kept(real_data / "Sentry" / "queue" / ".session", b"sentry-kept")
        self.add_kept(real_data / "Media" / "1002229167.wem", b"media-kept")
        self.add_kept(real_data / "sentry-unity.lock", b"lock-kept")

    def add_expected_rust(self, path: Path, data: bytes) -> None:
        write(path, data)
        self.expected_rust[path] = data

    def add_expected_robrun(self, path: Path, data: bytes) -> None:
        write(path, data)
        self.expected_robrun[path] = data

    def add_kept(self, path: Path, data: bytes) -> None:
        write(path, data)
        self.kept[path] = data

    @staticmethod
    def _candidate_paths(plan, group: str) -> set[str]:
        result: set[str] = set()
        for candidate in plan.candidates:
            if candidate.group != group or candidate.kind != "files":
                continue
            for relative in candidate.files:
                result.add(os.path.normcase(os.path.abspath(str(candidate.root.joinpath(*PurePosixPath(relative).parts)))))
        return result


class DetectionTests(CleanerTestBase):
    def test_detects_rust_robrun_and_variant_folders(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        installations = {item.group: item for item in plan.installations}
        self.assertTrue(installations[GROUP_RUST].detected)
        self.assertIn("Steam library", installations[GROUP_RUST].detected_by)
        self.assertEqual(installations[GROUP_RUST].install_paths[0].name, "Rust")
        self.assertTrue(installations[GROUP_ROBRUN].detected)
        self.assertIn("Uninstall entry", installations[GROUP_ROBRUN].detected_by)
        self.assertTrue(any(path.name == "Robrun" for path in installations[GROUP_ROBRUN].install_paths))
        self.assertTrue(any(path.name == "Robrun" for path in installations[GROUP_ROBRUN].data_paths))

    def test_custom_steam_library_is_detected(self):
        steam = self.programs_x86 / "Steam"
        steam.mkdir(parents=True, exist_ok=True)
        extra_library = self.root / "SteamLibrary"
        rust_install = extra_library / "steamapps" / "common" / "Rust"
        rust_install.mkdir(parents=True, exist_ok=True)
        (steam / "steamapps").mkdir(parents=True, exist_ok=True)
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n  "0"\n  {\n    "path"  "' + str(extra_library).replace("\\", "\\\\") + '"\n  }\n}\n',
            encoding="utf-8",
        )
        plan = self.make_cleaner().scan()
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        self.assertTrue(rust.detected)
        self.assertEqual(rust.install_paths[0], rust_install)

    def test_missing_installations_are_safe_and_empty(self):
        plan = self.make_cleaner().scan()
        self.assertEqual(plan.installations[0].detected, False)
        self.assertEqual(plan.installations[1].detected, False)
        self.assertEqual(plan.candidates, ())
        result = self.make_cleaner().clean(plan, [GROUP_RUST, GROUP_ROBRUN])
        self.assertEqual(result.file_count, 0)
        self.assertEqual(result.removed_bytes, 0)
        self.assertIsNone(result.backup_id)
        self.assertTrue(result.ok)

    def test_robrun_data_only_variant_is_detected(self):
        write(self.local / "ROB RUN" / "cache" / "asset.cache", b"x" * 10)
        plan = self.make_cleaner().scan()
        robrun = next(item for item in plan.installations if item.group == GROUP_ROBRUN)
        self.assertTrue(robrun.detected)
        self.assertTrue(any(path.name == "ROB RUN" for path in robrun.data_paths))
        self.assertTrue(any(c.group == GROUP_ROBRUN for c in plan.candidates))

    def test_host_verified_robrun_layout_uses_only_local_low_logs(self):
        install = self.programs_x86 / "Steam" / "steamapps" / "common" / "Rob Run"
        self.add_kept(install / "ROB RUN.exe", b"MZ-game-kept")
        self.add_kept(install / "EasyAntiCheat" / "EasyAntiCheat_EOS.exe", b"anticheat-kept")
        self.add_kept(install / "ROB RUN_Data" / "Cache" / "cache_keep.tmp", b"install-cache-kept")
        self.add_kept(install / "ROB RUN_Data" / "globalgamemanagers", b"unity-data-kept")
        self.registry.entries = [
            {"displayname": "ROB RUN", "publisher": "Kefir", "installlocation": str(install)}
        ]
        real_data = self.profile / "AppData" / "LocalLow" / "Kefir" / "ROB RUN"
        self.add_expected_robrun(real_data / "Player.log", b"player-log")
        self.add_expected_robrun(real_data / "Player-prev.log", b"player-prev")
        self.add_kept(real_data / "settings" / "settings_steam_1.dat", b"settings-kept")
        self.add_kept(real_data / "player_prefs" / "player_prefs_steam.dat", b"prefs-kept")
        self.add_kept(real_data / "Sentry" / "queue" / ".session", b"sentry-kept")
        self.add_kept(real_data / "Media" / "1002229167.wem", b"media-kept")
        self.add_kept(real_data / "sentry-unity.lock", b"lock-kept")

        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        robrun = next(item for item in plan.installations if item.group == GROUP_ROBRUN)
        self.assertTrue(robrun.detected)
        self.assertEqual(robrun.detected_by, ("Uninstall entry", "LocalLow data folder"))
        self.assertEqual(robrun.install_paths, (install,))
        self.assertIn(real_data, robrun.data_paths)

        candidates = [c for c in plan.candidates if c.group == GROUP_ROBRUN and c.kind == "files"]
        self.assertTrue(candidates)
        self.assertEqual(
            self._candidate_paths(plan, GROUP_ROBRUN),
            {os.path.normcase(os.path.abspath(str(p))) for p in self.expected_robrun},
        )
        for candidate in candidates:
            self.assertEqual(candidate.root, real_data)
            self.assertEqual(candidate.rule_id, "robrun_locallow_logs")

        result = cleaner.clean(plan, [GROUP_ROBRUN])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, len(self.expected_robrun))
        for path in self.expected_robrun:
            self.assertFalse(path.exists(), msg=f"Expected removed: {path}")
        for path, data in self.kept.items():
            self.assertTrue(path.exists(), msg=f"Protected file was removed: {path}")
            self.assertEqual(path.read_bytes(), data)

        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.errors)
        for path, data in self.expected_robrun.items():
            self.assertTrue(path.exists(), msg=f"Expected restored: {path}")
            self.assertEqual(path.read_bytes(), data)


class DetectionValidationTests(CleanerTestBase):
    def test_steam_registry_root_detects_custom_library(self):
        steam = self.root / "CustomSteam"
        extra_library = self.root / "ExtraLibrary"
        rust_install = extra_library / "steamapps" / "common" / "Rust"
        rust_install.mkdir(parents=True, exist_ok=True)
        (steam / "steamapps").mkdir(parents=True, exist_ok=True)
        (steam / "steamapps" / "libraryfolders.vdf").write_text(
            '"libraryfolders"\n{\n  "1"\n  {\n    "path"  "'
            + str(extra_library).replace("\\", "\\\\")
            + '"\n  }\n}\n',
            encoding="utf-8",
        )

        class SteamRegistry(FakeRegistry):
            def read_steam_roots(self):
                return [steam]

        cleaner = self.make_cleaner(env={}, registry=SteamRegistry())
        plan = cleaner.scan()
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        self.assertTrue(rust.detected)
        self.assertEqual(rust.install_paths, (rust_install,))
        self.assertIn("Steam library", rust.detected_by)

    def test_custom_installation_path_from_settings_is_used(self):
        custom_rust = self.root / "PortableRust"
        custom_robrun = self.root / "PortableRobrun"
        self.add_expected_rust(custom_rust / "output_log.txt", b"root-log")
        self.add_expected_rust(custom_rust / "temp" / "map.webm", b"video")
        self.add_expected_rust(custom_rust / "temp" / "icon.png", b"image")
        self.add_kept(custom_rust / "RustClient.exe", b"MZ-binary")
        self.add_kept(custom_rust / "temp" / "notes.txt", b"kept-note")
        self.add_kept(custom_rust / "cfg" / "client.cfg", b"kept-cfg")
        self.add_kept(custom_robrun / "ROB RUN.exe", b"MZ-robrun")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "backups": {"max_age_days": 30, "max_backups": 100, "max_total_mb": 200},
                    "custom_game_paths": {
                        "rust": [str(custom_rust)],
                        "robrun": [str(custom_robrun)],
                    },
                }
            ),
            encoding="utf-8",
        )
        cleaner = self.make_cleaner(env={}, registry=FakeRegistry())
        plan = cleaner.scan()
        installations = {item.group: item for item in plan.installations}
        self.assertIn("Custom path", installations[GROUP_RUST].detected_by)
        self.assertIn("Custom path", installations[GROUP_ROBRUN].detected_by)
        self.assertEqual(installations[GROUP_RUST].install_paths, (custom_rust,))
        paths = self._candidate_paths(plan, GROUP_RUST)
        self.assertEqual(
            paths,
            {
                os.path.normcase(os.path.abspath(str(custom_rust / "output_log.txt"))),
                os.path.normcase(os.path.abspath(str(custom_rust / "temp" / "map.webm"))),
                os.path.normcase(os.path.abspath(str(custom_rust / "temp" / "icon.png"))),
            },
        )
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        for path in list(self.expected_rust):
            self.assertFalse(path.exists())
        for path, data in self.kept.items():
            self.assertEqual(path.read_bytes(), data)
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        for path, data in self.expected_rust.items():
            self.assertEqual(path.read_bytes(), data)

    def test_custom_rust_path_without_install_markers_is_ignored(self):
        fake = self.root / "NotRust"
        self.add_kept(fake / "temp" / "holiday.jpg", b"personal-photo")
        self.add_kept(fake / "output_log.txt", b"not-a-rust-log")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "custom_game_paths": {"rust": [str(fake)], "robrun": []},
                }
            ),
            encoding="utf-8",
        )
        cleaner = self.make_cleaner(env={}, registry=FakeRegistry())
        plan = cleaner.scan()
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        self.assertNotIn("Custom path", rust.detected_by)
        self.assertEqual(self._candidate_paths(plan, GROUP_RUST), set())
        for path, data in self.kept.items():
            self.assertEqual(path.read_bytes(), data)

    def test_custom_environment_requires_explicit_registry_reader(self):
        with self.assertRaises(ValueError):
            CleanerService(self.data_dir, env={"TEMP": str(self.temp)})

    def test_host_verified_rust_root_logs_and_temp_cache_only(self):
        install = self.programs_x86 / "Steam" / "steamapps" / "common" / "Rust"
        self.add_expected_rust(install / "output_log.txt", b"root-log")
        self.add_expected_rust(install / "temp" / "media.webm", b"video-data")
        self.add_expected_rust(install / "temp" / "preview.jpg", b"image-data")
        self.add_expected_rust(install / "RustClient_Data" / "output_log_1.txt", b"data-log")
        self.add_kept(install / "RustClient.exe", b"MZ-game")
        self.add_kept(install / "temp" / "readme.txt", b"kept-temp-file")
        self.add_kept(install / "RustClient_Data" / "globalgamemanagers", b"unity-data")
        self.add_kept(install / "EasyAntiCheat" / "EasyAntiCheat_EOS.exe", b"anticheat")
        robrun_install = self.programs_x86 / "Steam" / "steamapps" / "common" / "Rob Run"
        self.add_kept(robrun_install / "ROB RUN.exe", b"MZ-robrun")
        self.add_kept(robrun_install / "ROB RUN_Data" / "Cache" / "__info", b"unity-cache-info")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        self.assertEqual(
            self._candidate_paths(plan, GROUP_RUST),
            {os.path.normcase(os.path.abspath(str(path))) for path in self.expected_rust},
        )
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        for path, data in self.kept.items():
            self.assertEqual(path.read_bytes(), data)
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        for path, data in self.expected_rust.items():
            self.assertEqual(path.read_bytes(), data)


class ScanAccuracyTests(CleanerTestBase):
    def test_preview_contains_only_allowed_files(self):
        self.add_game_fixture()
        plan = self.make_cleaner().scan()
        rust_paths = self._candidate_paths(plan, GROUP_RUST)
        rob_paths = self._candidate_paths(plan, GROUP_ROBRUN)
        expected_rust = {os.path.normcase(os.path.abspath(str(p))) for p in self.expected_rust}
        expected_rob = {os.path.normcase(os.path.abspath(str(p))) for p in self.expected_robrun}
        self.assertEqual(rust_paths, expected_rust)
        self.assertEqual(rob_paths, expected_rob)
        all_paths = rust_paths | rob_paths
        for kept in self.kept:
            self.assertNotIn(os.path.normcase(os.path.abspath(str(kept))), all_paths)
        files, size = plan.totals(list(plan.candidates))
        self.assertEqual(files, len(self.expected_rust) + len(self.expected_robrun))
        self.assertEqual(size, sum(len(v) for v in self.expected_rust.values()) + sum(len(v) for v in self.expected_robrun.values()))
        self.assertEqual(plan.warnings, ())
        self.assertFalse(plan.truncated)

    def test_clean_removes_expected_files_and_keeps_protected_files(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        result = cleaner.clean(plan, [GROUP_RUST, GROUP_ROBRUN])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, len(self.expected_rust) + len(self.expected_robrun))
        self.assertEqual(result.removed_bytes, sum(len(v) for v in self.expected_rust.values()) + sum(len(v) for v in self.expected_robrun.values()))
        for path in list(self.expected_rust) + list(self.expected_robrun):
            self.assertFalse(path.exists(), msg=f"Expected removed: {path}")
        for path, data in self.kept.items():
            self.assertTrue(path.exists(), msg=f"Protected file was removed: {path}")
            self.assertEqual(path.read_bytes(), data)
        backups = cleaner.list_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].file_count, result.file_count)
        self.assertEqual(backups[0].size_bytes, result.removed_bytes)
        backup_files = [p for p in backups[0].path.rglob("*") if p.is_file() and p.name != "manifest.json"]
        self.assertEqual(len(backup_files), result.file_count)

    def test_clean_handles_file_that_disappeared_after_scan(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        missing = self.temp / "Rust" / "a.tmp"
        missing.unlink()
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok)
        self.assertTrue(any("a.tmp" in item for item in result.skipped))
        self.assertEqual(result.file_count, len(self.expected_rust) - 1)

    def test_permission_failure_keeps_failed_file_and_rest_is_backed_up(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        real_replace = os.replace
        failed_name = "a.tmp"

        def replace_with_failure(src, dst):
            if Path(src).name == failed_name and "transactions" in str(dst) and ".part" not in str(dst):
                raise PermissionError(13, "Simulated locked file", str(src))
            return real_replace(src, dst)

        with patch("hw_identity_sandbox.cleaner.service.os.replace", side_effect=replace_with_failure):
            result = cleaner.clean(plan, [GROUP_RUST])
        self.assertFalse(result.ok)
        self.assertTrue(any("Could not clean" in error for error in result.errors))
        failed = self.temp / "Rust" / failed_name
        self.assertTrue(failed.exists())
        self.assertEqual(failed.read_bytes(), self.expected_rust[failed])
        self.assertEqual(result.file_count, len(self.expected_rust) - 1)
        self.assertTrue(result.backup_id)
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message + " " + " ".join(restored.errors))
        self.assertEqual(restored.restored_files, len(self.expected_rust) - 1)
        self.assertTrue(failed.exists())

    def test_tampered_plan_cannot_leave_approved_locations(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        secret = write(self.root / "secret.tmp", b"do-not-touch")
        bad_root_candidate = CleanupCandidate(
            candidate_id="bad-root",
            group=GROUP_RUST,
            rule_id="rust_temp",
            title="Bad root",
            category="temp",
            root=self.root,
            files=("secret.tmp",),
            file_count=1,
            size_bytes=len(b"do-not-touch"),
        )
        traversal_candidate = CleanupCandidate(
            candidate_id="bad-relative",
            group=GROUP_RUST,
            rule_id="rust_temp",
            title="Traversal",
            category="temp",
            root=self.temp / "Rust",
            files=("../outside.tmp",),
            file_count=1,
            size_bytes=3,
        )
        outside = write(self.root / "outside.tmp", b"outside")
        tampered = replace(plan, candidates=(bad_root_candidate, traversal_candidate))
        result = cleaner.clean(tampered, [GROUP_RUST])
        self.assertFalse(result.ok)
        self.assertEqual(result.file_count, 0)
        self.assertIsNone(result.backup_id)
        self.assertEqual(secret.read_bytes(), b"do-not-touch")
        self.assertEqual(outside.read_bytes(), b"outside")
        self.assertTrue(any("outside approved" in error for error in result.errors))

    def test_tampered_plan_cannot_clean_disallowed_file_in_approved_root(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        kept_config = self.temp / "Rust" / "nested" / "config.tmp"
        wrong_rule_candidate = CleanupCandidate(
            candidate_id="wrong-rule",
            group=GROUP_RUST,
            rule_id="robrun_temp",
            title="Wrong rule",
            category="temp",
            root=self.temp / "Rust",
            files=("a.tmp",),
            file_count=1,
            size_bytes=len(self.expected_rust[self.temp / "Rust" / "a.tmp"]),
        )
        disallowed_candidate = CleanupCandidate(
            candidate_id="disallowed-file",
            group=GROUP_RUST,
            rule_id="rust_temp",
            title="Disallowed file",
            category="temp",
            root=self.temp / "Rust",
            files=("nested/config.tmp",),
            file_count=1,
            size_bytes=len(b"config-tmp-kept"),
        )
        tampered = replace(plan, candidates=(wrong_rule_candidate, disallowed_candidate))
        result = cleaner.clean(tampered, [GROUP_RUST])
        self.assertFalse(result.ok)
        self.assertEqual(result.file_count, 0)
        self.assertIsNone(result.backup_id)
        self.assertTrue(any("outside approved" in error for error in result.errors))
        self.assertTrue(any("unsafe path" in error for error in result.errors))
        self.assertTrue((self.temp / "Rust" / "a.tmp").exists())
        self.assertEqual(kept_config.read_bytes(), b"config-tmp-kept")

    def test_backup_manifest_is_not_trusted_for_restore_paths(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        result = cleaner.clean(plan, [GROUP_RUST])
        backup = cleaner.list_backups()[0]
        manifest_path = backup.path / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        victim = self.root / "victim.tmp"
        manifest["items"][0]["root"] = str(self.root)
        manifest["items"][0]["relative"] = "victim.tmp"
        manifest["items"][0]["backup"] = "files/00000/victim.tmp"
        write(backup.path / "files" / "00000" / "victim.tmp", b"evil")
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        restored = cleaner.restore_backup()
        self.assertFalse(restored.ok)
        self.assertFalse(victim.exists())
        self.assertTrue(any("outside approved" in error for error in restored.errors))
        self.assertEqual(restored.restored_files, result.file_count - 1)


class BackupRestoreTests(CleanerTestBase):
    def test_restore_round_trip_and_backup_is_removed_from_active_list(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        result = cleaner.clean(plan, [GROUP_RUST, GROUP_ROBRUN])
        backup_id = result.backup_id
        self.assertIsNotNone(backup_id)
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message + " " + " ".join(restored.errors))
        self.assertEqual(restored.backup_id, backup_id)
        self.assertEqual(restored.restored_files, result.file_count)
        self.assertEqual(restored.restored_bytes, result.removed_bytes)
        self.assertEqual(restored.remaining_files, 0)
        for path, data in {**self.expected_rust, **self.expected_robrun}.items():
            self.assertTrue(path.exists())
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(cleaner.list_backups(), [])
        with self.assertRaises(CleanerError):
            cleaner.restore_backup()

    def test_restore_never_overwrites_existing_file(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        cleaner.clean(plan, [GROUP_RUST])
        conflict_path = self.temp / "Rust" / "a.tmp"
        write(conflict_path, b"new-user-file")
        restored = cleaner.restore_backup()
        self.assertFalse(restored.ok)
        self.assertEqual(restored.restored_files, len(self.expected_rust) - 1)
        self.assertEqual(restored.remaining_files, 1)
        self.assertEqual(conflict_path.read_bytes(), b"new-user-file")
        self.assertIn(os.path.normcase(str(conflict_path)), {os.path.normcase(c) for c in restored.conflicts})
        backups = cleaner.list_backups()
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].file_count, 1)
        conflict_path.unlink()
        second = cleaner.restore_backup()
        self.assertTrue(second.ok)
        self.assertEqual(second.restored_files, 1)
        self.assertEqual(conflict_path.read_bytes(), self.expected_rust[self.temp / "Rust" / "a.tmp"])
        self.assertEqual(cleaner.list_backups(), [])

    def test_cleaner_backup_retention_and_restored_folder_cleanup(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        first = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(first.backup_id)
        first_path = cleaner.transactions_dir / first.backup_id
        self.assertTrue(first_path.exists())
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "backups": {"max_age_days": 30, "max_backups": 1, "max_total_mb": 200},
                    "custom_game_paths": {"rust": [], "robrun": []},
                }
            ),
            encoding="utf-8",
        )
        write(self.temp / "Rust" / "second.tmp", b"second")
        second_plan = cleaner.scan()
        second = cleaner.clean(second_plan, [GROUP_RUST])
        self.assertTrue(second.backup_id)
        self.assertNotEqual(first.backup_id, second.backup_id)
        self.assertFalse(first_path.exists())
        backups = cleaner.list_backups()
        self.assertEqual([record.backup_id for record in backups], [second.backup_id])
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(list(cleaner.transactions_dir.iterdir()), [])

    def test_restore_prunes_older_cleaner_backups_after_full_restore(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        first = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(first.backup_id)
        write(self.temp / "Rust" / "second.tmp", b"second")
        second = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(second.backup_id)
        write(self.temp / "Rust" / "third.tmp", b"third")
        third = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(third.backup_id)
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "backups": {"max_age_days": 30, "max_backups": 1, "max_total_mb": 200},
                    "custom_game_paths": {"rust": [], "robrun": []},
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual(len(cleaner.list_backups()), 3)
        restored = cleaner.restore_backup(third.backup_id)
        self.assertTrue(restored.ok, msg=restored.message)
        backups = cleaner.list_backups()
        self.assertEqual([record.backup_id for record in backups], [second.backup_id])

    def test_service_policy_update_prunes_attached_cleaner_backups(self):
        self.add_game_fixture()
        service = self.make_sandbox_service()
        service.start()
        cleaner = self.make_cleaner(sandbox_service=service)
        service.cleaner = cleaner
        first = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(first.backup_id)
        write(self.temp / "Rust" / "second.tmp", b"second")
        second = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(second.backup_id)
        self.assertEqual(len(cleaner.list_backups()), 2)
        removed = service.update_backup_policy(max_age_days=30, max_backups=1, max_total_mb=200)
        self.assertEqual(removed, 1)
        self.assertEqual([record.backup_id for record in cleaner.list_backups()], [second.backup_id])

    def test_cleaner_prune_never_removes_unfinished_transactions(self):
        cleaner = self.make_cleaner()
        for name, state in (("in-progress", "in_progress"), ("needs-attention", "needs_attention")):
            txn = cleaner.transactions_dir / name
            txn.mkdir(parents=True, exist_ok=True)
            (txn / "manifest.json").write_text(
                json.dumps(
                    {
                        "schema_version": 1,
                        "transaction_id": name,
                        "created_at": "2020-01-01T00:00:00Z",
                        "state": state,
                        "items": [],
                        "moved_files": 0,
                        "removed_bytes": 0,
                    }
                ),
                encoding="utf-8",
            )
        removed = cleaner.prune_backups(BackupPolicy(max_age_days=0.000001, max_backups=1, max_total_mb=0.001))
        self.assertEqual(removed, 0)
        self.assertTrue((cleaner.transactions_dir / "in-progress").exists())
        self.assertTrue((cleaner.transactions_dir / "needs-attention").exists())

    def test_restore_rejects_size_mismatched_backup_file(self):
        self.add_game_fixture()
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        result = cleaner.clean(plan, [GROUP_RUST])
        backup = cleaner.list_backups()[0]
        manifest = json.loads((backup.path / "manifest.json").read_text(encoding="utf-8"))
        victim_item = manifest["items"][0]
        backup_file = backup.path.joinpath(*PurePosixPath(victim_item["backup"]).parts)
        backup_file.write_bytes(backup_file.read_bytes() + b"extra-bytes")
        restored = cleaner.restore_backup()
        self.assertFalse(restored.ok)
        self.assertEqual(restored.restored_files, result.file_count - 1)
        self.assertEqual(restored.remaining_files, 1)
        self.assertTrue(any("size mismatch" in error for error in restored.errors))
        self.assertFalse(Path(victim_item["root"], PurePosixPath(victim_item["relative"])).exists())
        self.assertEqual(len(cleaner.list_backups()), 1)

    def test_corrupt_transaction_folder_is_left_alone_with_warning(self):
        cleaner = self.make_cleaner()
        orphan = cleaner.transactions_dir / "20260101T000000Z-deadbeef"
        orphan.mkdir(parents=True, exist_ok=True)
        (orphan / "note.txt").write_text("unknown", encoding="utf-8")
        plan = cleaner.scan()
        self.assertTrue(any("has no manifest" in warning for warning in plan.warnings))
        self.assertTrue(orphan.exists())

    def test_malformed_manifest_is_ignored_and_warned(self):
        cleaner = self.make_cleaner()
        bad_items = (
            ("bad-size", {"root": str(self.data_dir), "relative": "x.tmp", "backup": "files/00000/x.tmp", "size": "bad"}),
            ("bad-backup", {"root": str(self.data_dir), "relative": "x.tmp", "backup": "manifest.json", "size": 1}),
        )
        for name, item in bad_items:
            txn = cleaner.transactions_dir / name
            txn.mkdir(parents=True, exist_ok=True)
            (txn / "manifest.json").write_text(
                json.dumps({"schema_version": 1, "state": "in_progress", "items": [item]}),
                encoding="utf-8",
            )
        plan = cleaner.scan()
        warnings = [warning for warning in plan.warnings if "unreadable manifest" in warning]
        self.assertEqual(len(warnings), 2)
        self.assertEqual(cleaner.list_backups(), [])


class InterruptedRecoveryTests(CleanerTestBase):
    def test_interrupted_cleanup_is_rolled_back_automatically(self):
        self.add_game_fixture()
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
                cleaner.clean(plan, [GROUP_RUST])
        transactions = [p for p in cleaner.transactions_dir.iterdir() if p.is_dir()]
        self.assertEqual(len(transactions), 1)
        manifest = json.loads((transactions[0] / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["state"], "in_progress")
        moved = [
            p
            for p in transactions[0].rglob("*")
            if p.is_file() and p.name not in ("manifest.json", "journal.jsonl")
        ]
        self.assertEqual(len(moved), 1)
        self.assertFalse((self.temp / "Rust" / "a.tmp").exists())

        # A new CleanerService start equals restarting the application after a crash.
        recovered_cleaner = self.make_cleaner()
        plan_after = recovered_cleaner.scan()
        self.assertTrue(
            any("Recovered an interrupted cleanup" in message for message in plan_after.recovered),
            msg=f"recovered={plan_after.recovered} warnings={plan_after.warnings}",
        )
        self.assertFalse(any(p.exists() for p in recovered_cleaner.transactions_dir.iterdir()))
        for path, data in self.expected_rust.items():
            self.assertTrue(path.exists(), msg=f"Not restored: {path}")
            self.assertEqual(path.read_bytes(), data)
        self.assertEqual(recovered_cleaner.list_backups(), [])

    def test_interrupted_cleanup_conflict_keeps_backup_and_reports_it(self):
        self.add_game_fixture()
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
                cleaner.clean(plan, [GROUP_RUST])
        (self.temp / "Rust" / "a.tmp").write_bytes(b"replacement")
        recovered_cleaner = self.make_cleaner()
        plan_after = recovered_cleaner.scan()
        self.assertTrue(any("needs attention" in warning for warning in plan_after.warnings))
        self.assertEqual((self.temp / "Rust" / "a.tmp").read_bytes(), b"replacement")
        txn = next(p for p in recovered_cleaner.transactions_dir.iterdir() if p.is_dir())
        manifest = json.loads((txn / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["state"], "needs_attention")
        self.assertTrue(any(p.is_file() and p.name != "manifest.json" for p in txn.rglob("*")))
        # Later scans keep warning about the unresolved backup instead of hiding it.
        later = recovered_cleaner.scan()
        self.assertTrue(any("needs attention" in warning for warning in later.warnings))

    def test_scan_recovers_before_building_preview(self):
        self.add_game_fixture()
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
                cleaner.clean(plan, [GROUP_RUST])
        plan_after = cleaner.scan()
        self.assertTrue(
            any("Recovered an interrupted cleanup" in message for message in plan_after.recovered),
            msg=f"recovered={plan_after.recovered} warnings={plan_after.warnings}",
        )
        self.assertEqual(
            self._candidate_paths(plan_after, GROUP_RUST),
            {os.path.normcase(os.path.abspath(str(path))) for path in self.expected_rust},
        )


class SandboxCleanupTests(CleanerTestBase):
    def _make_sandbox_fixture(self):
        service = self.make_sandbox_service()
        service.start()
        service.generate_profile()
        service.save_current()
        saved = service.current_profile
        service.generate_profile()
        self.assertEqual(service.temporary_count, 1)
        self.assertEqual(len(service.saved_profiles), 1)
        session_dir = service.store.session_dir
        profiles_dir = service.store.profiles_dir
        corrupt_session = write(session_dir / "session.json.corrupt-test", b"{bad")
        corrupt_profile = write(profiles_dir / "bad.corrupt-test", b"{bad")
        old_tmp = write(profiles_dir / ".old.json.abc.tmp", b"old-temp")
        fresh_tmp = write(profiles_dir / ".fresh.json.abc.tmp", b"fresh-temp")
        old_time = time.time() - 3600
        os.utime(old_tmp, (old_time, old_time))
        saved_path = profiles_dir / f"{saved.profile_id}.json"
        return service, saved, saved_path, (corrupt_session, corrupt_profile, old_tmp), fresh_tmp

    def test_sandbox_cleanup_and_restore_keeps_saved_profiles(self):
        service, saved, saved_path, sandbox_leftovers, fresh_tmp = self._make_sandbox_fixture()
        cleaner = self.make_cleaner(sandbox_service=service, env={}, registry=FakeRegistry())
        plan = cleaner.scan()
        sandbox_candidates = [c for c in plan.candidates if c.group == GROUP_SANDBOX]
        session_candidate = next(c for c in sandbox_candidates if c.kind == "sandbox_session")
        self.assertEqual(session_candidate.file_count, 1)
        sandbox_paths = self._candidate_paths(plan, GROUP_SANDBOX)
        for path in sandbox_leftovers:
            self.assertIn(os.path.normcase(os.path.abspath(str(path))), sandbox_paths)
        self.assertNotIn(os.path.normcase(os.path.abspath(str(fresh_tmp))), sandbox_paths)

        result = cleaner.clean(plan, [GROUP_SANDBOX])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.sandbox_temp_removed, 1)
        self.assertEqual(result.file_count, 3)
        self.assertIsNone(service.current_profile)
        self.assertEqual(service.temporary_count, 0)
        self.assertEqual(len(service.saved_profiles), 1)
        self.assertEqual(service.saved_profiles[0].profile_id, saved.profile_id)
        self.assertTrue(saved_path.exists())
        for path in sandbox_leftovers:
            self.assertFalse(path.exists())
        self.assertTrue(fresh_tmp.exists())

        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(restored.restored_files, 3)
        for path in sandbox_leftovers:
            self.assertTrue(path.exists())
        self.assertTrue(fresh_tmp.exists())
        self.assertTrue(saved_path.exists())
        # Temporary profiles expired permanently; they are not restored from backup.
        self.assertEqual(service.temporary_count, 0)

    def test_stale_session_temp_profiles_are_found_without_active_environment(self):
        service = self.make_sandbox_service()
        # Simulate a session left behind while the environment service was not active.
        service.store.open_session()
        from hw_identity_sandbox.generator import ProfileGenerator
        import random

        service.store.save_temporary(ProfileGenerator(rng=random.Random(3)).generate())
        cleaner = self.make_cleaner(sandbox_service=service, env={}, registry=FakeRegistry())
        plan = cleaner.scan()
        candidate = next(c for c in plan.candidates if c.kind == "sandbox_session")
        self.assertEqual(candidate.file_count, 1)
        result = cleaner.clean(plan, [GROUP_SANDBOX])
        self.assertEqual(result.sandbox_temp_removed, 1)
        self.assertEqual(service.store.load_session().temporary_profiles, [])


class CleanerPerformanceTests(CleanerTestBase):
    def test_many_small_files_scan_clean_restore(self):
        temp_rust = self.temp / "Rust"
        for index in range(900):
            write(temp_rust / f"group-{index % 12}" / f"file-{index}.tmp", b"x" * 32)
        cleaner = self.make_cleaner()
        started = time.perf_counter()
        plan = cleaner.scan()
        scan_seconds = time.perf_counter() - started
        self.assertGreaterEqual(len(plan.candidates), 1)
        files, _size = plan.totals(list(plan.candidates))
        self.assertEqual(files, 900)
        started = time.perf_counter()
        result = cleaner.clean(plan, [GROUP_RUST])
        clean_seconds = time.perf_counter() - started
        self.assertTrue(result.ok)
        self.assertEqual(result.file_count, 900)
        self.assertLess(scan_seconds, 5.0)
        self.assertLess(clean_seconds, 15.0)
        started = time.perf_counter()
        restored = cleaner.restore_backup()
        restore_seconds = time.perf_counter() - started
        self.assertTrue(restored.ok)
        self.assertEqual(restored.restored_files, 900)
        self.assertLess(restore_seconds, 15.0)


class ServiceRegressionTests(CleanerTestBase):
    def test_failed_load_keeps_temporary_draft_consistent(self):
        from hw_identity_sandbox.errors import StorageError

        service = self.make_sandbox_service()
        service.start()
        service.generate_profile()
        saved = service.save_current()
        draft = service.generate_profile()
        self.assertEqual(service.temporary_count, 1)
        (service.store.profiles_dir / f"{saved.profile_id}.json").unlink()
        with self.assertRaises(StorageError):
            service.load_saved(saved.profile_id)
        self.assertEqual(service.current_profile.profile_id, draft.profile_id)
        self.assertEqual(service.temporary_count, 1)
        raw = json.loads(service.store.session_path.read_text(encoding="utf-8"))
        self.assertEqual([p["profile_id"] for p in raw["temporary_profiles"]], [draft.profile_id])

    def test_failed_generate_keeps_previous_draft_consistent(self):
        from hw_identity_sandbox.generator import ProfileGenerator

        class FlakyGenerator(ProfileGenerator):
            def __init__(self):
                super().__init__()
                self.calls = 0

            def generate(self, **kwargs):
                self.calls += 1
                if self.calls == 2:
                    raise RuntimeError("Simulated generator failure")
                return super().generate(**kwargs)

        service = SandboxService(
            self.data_dir,
            inventory_provider=MockInventoryProvider(),
            capability_provider=MockCapabilityProvider(),
            generator=FlakyGenerator(),
        )
        self.addCleanup(service.close)
        service.start()
        first = service.generate_profile()
        with self.assertRaises(RuntimeError):
            service.generate_profile()
        self.assertEqual(service.current_profile.profile_id, first.profile_id)
        self.assertEqual(service.temporary_count, 1)
        raw = json.loads(service.store.session_path.read_text(encoding="utf-8"))
        self.assertEqual([p["profile_id"] for p in raw["temporary_profiles"]], [first.profile_id])

    def test_failed_restart_keeps_environment_and_draft(self):
        from hw_identity_sandbox.errors import StorageError

        service = self.make_sandbox_service()
        service.start()
        draft = service.generate_profile()
        session_id = service.session_id
        with patch.object(service.store, "open_session", side_effect=StorageError("Simulated disk error")):
            with self.assertRaises(StorageError):
                service.restart_environment()
        self.assertTrue(service.environment_active)
        self.assertEqual(service.session_id, session_id)
        self.assertEqual(service.current_profile.profile_id, draft.profile_id)
        self.assertEqual(service.temporary_count, 1)


class MockCleanerFixtureTests(unittest.TestCase):
    """The --mock-cleaner fixture stays inside the data folder."""

    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-mock-cleaner-")
        self.addCleanup(self._temp.cleanup)
        self.data_dir = Path(self._temp.name) / "data"

    def test_cli_flag_defaults_off_and_parses(self):
        from hw_identity_sandbox.cli import build_parser

        parser = build_parser()
        self.assertFalse(parser.parse_args([]).mock_cleaner)
        self.assertTrue(parser.parse_args(["--mock-cleaner"]).mock_cleaner)

    def test_fixture_scan_clean_verify_and_restore(self):
        from hw_identity_sandbox.cleaner import (
            create_mock_cleaner,
            mock_cleaner_data_dir_problem,
            mock_cleaner_paths,
        )

        self.assertIsNone(mock_cleaner_data_dir_problem(self.data_dir))
        self.assertIsNotNone(mock_cleaner_data_dir_problem(Path(tempfile.gettempdir())))
        self.assertIsNotNone(mock_cleaner_data_dir_problem(Path.home() / "hw-identity-sandbox"))
        # The fixture helper itself refuses a folder outside a unique temp
        # folder before it creates any directory.
        with self.assertRaises(CleanerError):
            mock_cleaner_paths(Path(tempfile.gettempdir()))
        with self.assertRaises(CleanerError):
            mock_cleaner_paths(Path.home() / "hw-identity-sandbox-refused")
        self.assertFalse((Path.home() / "hw-identity-sandbox-refused").exists())

        cleaner = create_mock_cleaner(self.data_dir)
        self.assertTrue(cleaner.isolated)
        self.assertEqual(Path(cleaner.isolation_root).resolve(), self.data_dir.parent.resolve())
        plan = cleaner.scan()
        self.assertEqual({c.group for c in plan.candidates}, {GROUP_RUST, GROUP_ROBRUN})
        boundary = (self.data_dir / "fixture-env").resolve()
        file_total = 0
        for candidate in plan.candidates:
            for relative in candidate.files:
                path = candidate.root.joinpath(*PurePosixPath(relative).parts).resolve()
                self.assertTrue(str(path).lower().startswith(str(boundary).lower()), path)
                file_total += 1
        self.assertEqual(file_total, 14)

        root, env = mock_cleaner_paths(self.data_dir)
        for key in ("LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "PROGRAMFILES", "PROGRAMFILES(X86)", "USERPROFILE"):
            self.assertTrue(str(Path(env[key]).resolve()).lower().startswith(str(root.resolve()).lower()), key)

        result = cleaner.clean(plan, {GROUP_RUST, GROUP_ROBRUN}, passphrase="fixture-pass-123")
        self.assertEqual(result.file_count, 14)
        self.assertEqual(result.errors, ())
        self.assertTrue(result.backup_id)
        records = cleaner.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].encryption, "passphrase")
        report = cleaner.verify_backups()
        self.assertEqual((report.verified, report.locked, report.failed), (0, 1, 0))
        restore = cleaner.restore_backup(result.backup_id, passphrase="fixture-pass-123")
        self.assertEqual(restore.restored_files, 14)
        self.assertEqual(tuple(restore.errors), ())
        self.assertEqual(restore.remaining_files, 0)
        self.assertFalse(restore.cancelled)

        # Seeding runs once and does not overwrite an existing fixture.
        marker = root / ".seeded"
        marker.write_text("custom", encoding="utf-8")
        create_mock_cleaner(self.data_dir)
        self.assertEqual(marker.read_text(encoding="utf-8"), "custom")


if __name__ == "__main__":
    unittest.main()
