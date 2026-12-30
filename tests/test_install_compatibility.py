"""Game installation-layout compatibility tests with strictly isolated fixtures.

Every CleanerService in this module runs in isolated mode: the data folder and
all environment roots live inside one unique temporary folder under the system
temp directory, and a fake registry reader is always passed. No real registry,
real game installation, personal folder, hardware or data outside the temporary
fixture is read, cleaned or restored.
"""

from __future__ import annotations

import errno
import json
import os
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path, PurePosixPath
from unittest.mock import patch

from hw_identity_sandbox.cleaner import (
    GROUP_ROBRUN,
    GROUP_RUST,
    CleanerError,
    CleanerService,
)
from hw_identity_sandbox.settings import load_settings


class FakeRegistry:
    def __init__(self, entries=None, steam_roots=None):
        self.entries = list(entries or [])
        self.steam_roots = list(steam_roots or [])

    def read_uninstall_entries(self):
        return [dict(entry) for entry in self.entries]

    def read_steam_roots(self):
        return list(self.steam_roots)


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


def _norm(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _candidate_paths(plan, group: str) -> set[str]:
    result: set[str] = set()
    for candidate in plan.candidates:
        if candidate.group != group or candidate.kind != "files":
            continue
        for relative in candidate.files:
            result.add(_norm(candidate.root.joinpath(*PurePosixPath(relative).parts)))
    return result


class _CompatCase(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-compat-")
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.env = _make_env(self.root)
        self.local = Path(self.env["LOCALAPPDATA"])
        self.roaming = Path(self.env["APPDATA"])
        self.temp = Path(self.env["TEMP"])
        self.programs = Path(self.env["PROGRAMFILES"])
        self.programs_x86 = Path(self.env["PROGRAMFILES(X86)"])
        self.profile = Path(self.env["USERPROFILE"])
        self.data_dir = self.root / "data"
        self.registry = FakeRegistry()

    def make_cleaner(self, *, data_dir: Path | None = None, env: dict[str, str] | None = None,
                     registry: FakeRegistry | None = None) -> CleanerService:
        return CleanerService(
            data_dir or self.data_dir,
            env=self.env if env is None else env,
            registry_reader=self.registry if registry is None else registry,
        )

    def outside_directory(self, prefix: str = "hwis-compat-outside-") -> Path:
        """A second temporary fixture folder outside the cleaner boundary."""
        temp = tempfile.TemporaryDirectory(prefix=prefix)
        self.addCleanup(temp.cleanup)
        return Path(temp.name)


class CustomInstallLayoutTests(_CompatCase):
    def _make_install(self, base: Path) -> tuple[Path, dict[Path, bytes], dict[Path, bytes]]:
        install = base / "Games & Apps" / "Rüst Tëst 游戏" / "Rust Install"
        expected: dict[Path, bytes] = {}
        kept: dict[Path, bytes] = {}

        def expect(relative: str, data: bytes) -> None:
            path = install.joinpath(*PurePosixPath(relative).parts)
            write(path, data)
            expected[path] = data

        def keep(relative: str, data: bytes) -> None:
            path = install.joinpath(*PurePosixPath(relative).parts)
            write(path, data)
            kept[path] = data

        expect("output_log.txt", b"root-log")
        expect("output_log_old.txt", b"root-old-log")
        expect("RustClient_Data/output_log_1.txt", b"data-log-one")
        expect("RustClient_Data/output_log_2.txt", b"data-log-two")
        expect("temp/map.webm", b"server-video")
        expect("temp/poster.PNG", b"server-image")
        expect("temp/photo.JPEG", b"server-photo")
        keep("RustClient.exe", b"MZ-binary")
        keep("RustClient_Data/important.dat", b"unity-data")
        keep("temp/readme.txt", b"kept-note")
        keep("temp/sub/nested.webm", b"nested-not-cleaned")
        keep("nested/output_log_nested.txt", b"nested-root-log")
        keep("RustClient_Data/nested/output_log_nested.txt", b"nested-data-log")
        keep("EasyAntiCheat/EasyAntiCheat_EOS.exe", b"anti-cheat")
        return install, expected, kept

    def _assert_layout_clean_restore(self, cleaner: CleanerService, install: Path,
                                     expected: dict[Path, bytes], kept: dict[Path, bytes],
                                     basis: str) -> None:
        plan = cleaner.scan()
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        self.assertIn(basis, rust.detected_by)
        self.assertIn(install, rust.install_paths)
        self.assertEqual(_candidate_paths(plan, GROUP_RUST), {_norm(p) for p in expected})
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, len(expected))
        for path in expected:
            self.assertFalse(path.exists(), msg=f"not cleaned: {path}")
        for path, data in kept.items():
            self.assertTrue(path.exists(), msg=f"protected file removed: {path}")
            self.assertEqual(path.read_bytes(), data)
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message + " " + " ".join(restored.errors))
        for path, data in expected.items():
            self.assertEqual(path.read_bytes(), data)
        for path, data in kept.items():
            self.assertEqual(path.read_bytes(), data)

    def test_unicode_spaced_install_via_registry_and_via_settings(self):
        install_reg, expected_reg, kept_reg = self._make_install(self.root / "RegistryApps")
        quoted = f'  "{install_reg}"  '
        registry = FakeRegistry([{"displayname": "Rust", "installlocation": quoted}])
        cleaner_reg = self.make_cleaner(registry=registry)
        self._assert_layout_clean_restore(cleaner_reg, install_reg, expected_reg, kept_reg, "Uninstall entry")

        install_set, expected_set, kept_set = self._make_install(self.root / "SettingsApps")
        data_set = self.root / "data-settings"
        data_set.mkdir(parents=True, exist_ok=True)
        (data_set / "settings.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "custom_game_paths": {"rust": [str(install_set)], "robrun": []},
                }
            ),
            encoding="utf-8",
        )
        cleaner_set = self.make_cleaner(data_dir=data_set, registry=FakeRegistry())
        self._assert_layout_clean_restore(cleaner_set, install_set, expected_set, kept_set, "Custom path")

    def test_registry_install_missing_folder_or_markers_gets_no_cleanup_rules(self):
        missing = self.root / "NoSuchGame" / "Rust"
        plain = self.root / "NotReallyRust"
        logs = write(plain / "output_log.txt", b"personal-log")
        photo = write(plain / "temp" / "holiday.jpg", b"personal-photo")
        masked = self.root / "RustClient_Data"
        masked.mkdir(parents=True)
        write(masked / "saves" / "slot.dat", b"save-data")
        registry = FakeRegistry(
            [
                {"displayname": "Rust", "installlocation": str(missing)},
                {"displayname": "Rust", "installlocation": str(plain)},
                {"displayname": "Rust", "installlocation": str(masked)},
            ]
        )
        cleaner = self.make_cleaner(env={}, registry=registry)
        plan = cleaner.scan()
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        # An existing folder from a registry entry can be listed as a detected
        # path, but without install markers it never gets cleanup rules.
        self.assertNotIn(missing, rust.install_paths)
        self.assertEqual(_candidate_paths(plan, GROUP_RUST), set())
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, 0)
        self.assertEqual(logs.read_bytes(), b"personal-log")
        self.assertEqual(photo.read_bytes(), b"personal-photo")
        self.assertEqual((masked / "saves" / "slot.dat").read_bytes(), b"save-data")

    def test_custom_path_with_only_data_marker_is_accepted_but_no_marker_is_refused(self):
        # RustClient_Data alone is a valid install marker for a custom path.
        install = self.root / "Portable Rust" / "游戏 data"
        write(install / "RustClient_Data" / "output_log_1.txt", b"log-one")
        write(install / "temp" / "clip.webm", b"clip")
        keep = write(install / "temp" / "readme.txt", b"keep")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps({"schema_version": 1, "custom_game_paths": {"rust": [str(install)]}}),
            encoding="utf-8",
        )
        cleaner = self.make_cleaner(registry=FakeRegistry())
        plan = cleaner.scan()
        self.assertEqual(
            _candidate_paths(plan, GROUP_RUST),
            {_norm(install / "RustClient_Data" / "output_log_1.txt"), _norm(install / "temp" / "clip.webm")},
        )
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertTrue(keep.exists())

    def test_alternative_drive_letter_paths_are_refused_or_ignored(self):
        cleaner = self.make_cleaner(registry=FakeRegistry([{"displayname": "Rust", "installlocation": "Z:\\SteamLibrary\\steamapps\\common\\Rust"}]))
        # Adding a custom folder on another drive is refused before any marker check.
        with self.assertRaises(CleanerError) as caught:
            cleaner.add_custom_path(GROUP_RUST, "Z:/SteamLibrary/steamapps/common/Rust")
        self.assertIn("boundary", str(caught.exception))
        # A settings entry on another drive is ignored without a crash.
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps({"schema_version": 1, "custom_game_paths": {"rust": ["Z:\\SteamLibrary\\Rust"]}}),
            encoding="utf-8",
        )
        plan = cleaner.scan()
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        self.assertEqual(rust.install_paths, ())
        self.assertEqual(_candidate_paths(plan, GROUP_RUST), set())
        self.assertEqual(cleaner.custom_paths()["rust"], (Path("Z:\\SteamLibrary\\Rust"),))


class CrossVolumeTests(_CompatCase):
    def _cross_volume_replace(self, transactions_dir: Path):
        real_replace = os.replace
        prefix = os.path.normcase(str(transactions_dir.resolve())) + os.sep

        def inside(path) -> bool:
            return os.path.normcase(os.path.abspath(str(path))).startswith(prefix)

        def replace_with_exdev(src, dst):
            src_path, dst_path = Path(src), Path(dst)
            if (
                src_path.suffix not in (".part",)
                and not dst_path.name.endswith(".part")
                and inside(src_path) != inside(dst_path)
            ):
                raise OSError(errno.EXDEV, "Simulated cross-volume move", str(src))
            return real_replace(src, dst)

        return replace_with_exdev

    def test_clean_and_restore_fall_back_to_copy_on_cross_volume_moves(self):
        first = write(self.temp / "Rust" / "cross-a.tmp", b"cross-volume-a")
        second = write(self.temp / "Rust" / "cross-b.tmp", b"cross-volume-b")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        replace_with_exdev = self._cross_volume_replace(cleaner.transactions_dir)
        with patch("hw_identity_sandbox.cleaner.service.os.replace", side_effect=replace_with_exdev) as patched:
            result = cleaner.clean(plan, [GROUP_RUST])
        self.assertGreater(patched.call_count, 0)
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, 2)
        self.assertFalse(first.exists())
        self.assertFalse(second.exists())
        records = cleaner.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].file_count, 2)
        self.assertTrue((records[0].path / "files" / "00000-cross-a.tmp").is_file())
        self.assertTrue((records[0].path / "files" / "00001-cross-b.tmp").is_file())
        self.assertEqual(cleaner.verify_backups().verified, 1)

        with patch("hw_identity_sandbox.cleaner.service.os.replace", side_effect=replace_with_exdev) as patched:
            restored = cleaner.restore_backup()
        self.assertGreater(patched.call_count, 0)
        self.assertTrue(restored.ok, msg=restored.message + " " + " ".join(restored.errors))
        self.assertEqual(restored.restored_files, 2)
        self.assertEqual(first.read_bytes(), b"cross-volume-a")
        self.assertEqual(second.read_bytes(), b"cross-volume-b")
        self.assertEqual(cleaner.list_backups(), [])

    def test_no_leftover_part_files_after_cross_volume_restore(self):
        source = write(self.temp / "Rust" / "part-check.tmp", b"part-content")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(result.backup_id)
        replace_with_exdev = self._cross_volume_replace(cleaner.transactions_dir)
        with patch("hw_identity_sandbox.cleaner.service.os.replace", side_effect=replace_with_exdev):
            restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(source.read_bytes(), b"part-content")
        leftovers = [p.name for p in (self.temp / "Rust").iterdir() if p.name != "part-check.tmp"]
        self.assertEqual(leftovers, [])


class DirectoryStructureTests(_CompatCase):
    def test_recursive_rule_depth_limit_spaces_and_unicode(self):
        rust_temp = self.temp / "Rust"
        allowed = [
            write(rust_temp / "café résumé.tmp", b"unicode-name"),
            write(rust_temp / "folder with space" / "log file.log", b"space-name"),
            write(rust_temp / "a" / "b" / "c" / "d" / "e" / "f" / "deep-ok.tmp", b"depth-6"),
        ]
        too_deep = write(rust_temp / "a" / "b" / "c" / "d" / "e" / "f" / "g" / "too-deep.tmp", b"depth-7")
        kept = [
            write(rust_temp / "folder with space" / "notes.txt", b"unrelated"),
            write(rust_temp / "data.bin", b"binary"),
        ]
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        self.assertEqual(_candidate_paths(plan, GROUP_RUST), {_norm(path) for path in allowed})
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        for path in allowed:
            self.assertFalse(path.exists(), msg=f"not cleaned: {path}")
        self.assertEqual(too_deep.read_bytes(), b"depth-7")
        for path in kept:
            self.assertTrue(path.exists())
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        for path in allowed:
            self.assertTrue(path.exists(), msg=f"not restored: {path}")

    def test_deny_words_skip_protected_folders_and_file_names(self):
        rust_temp = self.temp / "Rust"
        denied = [
            write(rust_temp / "EasyAntiCheat" / "ac.tmp", b"anticheat"),
            write(rust_temp / "config" / "settings.tmp", b"config-folder"),
            write(rust_temp / "saves" / "slot.tmp", b"saves-folder"),
            write(rust_temp / "credentials" / "token.log", b"credentials-folder"),
            write(rust_temp / "my_config.tmp", b"config-file"),
            write(rust_temp / "login.log", b"login-file"),
            write(rust_temp / "secret.tmp", b"secret-file"),
        ]
        allowed = write(rust_temp / "ordinary.tmp", b"ordinary")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        self.assertEqual(_candidate_paths(plan, GROUP_RUST), {_norm(allowed)})
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertFalse(allowed.exists())
        for path in denied:
            self.assertTrue(path.exists(), msg=f"deny-word file was cleaned: {path}")

    def test_directory_named_like_a_removable_file_is_never_moved(self):
        # Non-recursive install temp rule: a folder named like a media file is
        # not a file candidate and its children are not scanned.
        install = self.root / "InstallDir"
        write(install / "RustClient.exe", b"MZ")
        trap_dir = install / "temp" / "clip.webm"
        inner = write(trap_dir / "inside.webm", b"inside-folder")
        # Non-recursive LocalLow log rule: a folder named Player.log stays.
        low = self.profile / "AppData" / "LocalLow" / "Kefir" / "ROB RUN"
        low_dir = low / "Player.log"
        low_inner = write(low_dir / "nested.log", b"inside-low-folder")
        # Recursive temp rule: the folder itself is never cleaned; matching
        # files inside it are ordinary recursive-rule files.
        recursive_dir = self.temp / "Rust" / "archive.tmp"
        recursive_inner = write(recursive_dir / "inner.tmp", b"recursive-inner")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps({"schema_version": 1, "custom_game_paths": {"rust": [str(install)]}}),
            encoding="utf-8",
        )
        cleaner = self.make_cleaner(registry=FakeRegistry())
        plan = cleaner.scan()
        paths = _candidate_paths(plan, GROUP_RUST)
        self.assertNotIn(_norm(install / "temp" / "clip.webm"), paths)
        self.assertNotIn(_norm(low / "Player.log"), paths)
        self.assertNotIn(_norm(recursive_dir), paths)
        self.assertIn(_norm(recursive_inner), paths)
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertTrue(trap_dir.is_dir())
        self.assertEqual(inner.read_bytes(), b"inside-folder")
        self.assertTrue(low_dir.is_dir())
        self.assertEqual(low_inner.read_bytes(), b"inside-low-folder")
        self.assertTrue(recursive_dir.is_dir(), "the archive.tmp directory itself must remain")
        self.assertFalse(recursive_inner.exists())

    @staticmethod
    def _create_directory_link(link: Path, target: Path) -> bool:
        """Create a directory symlink, or a junction when symlinks need privileges."""
        try:
            os.symlink(target, link, target_is_directory=True)
            return True
        except (OSError, NotImplementedError):
            pass
        if os.name != "nt":
            return False
        completed = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(link), str(target)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        return completed.returncode == 0 and os.path.lexists(link)

    def test_links_in_cleanup_roots_are_skipped(self):
        target = write(self.root / "outside-target.tmp", b"target-must-survive")
        link = self.temp / "Rust" / "link.tmp"
        link.parent.mkdir(parents=True, exist_ok=True)
        file_link_created = False
        try:
            os.symlink(target, link)
            file_link_created = True
        except (OSError, NotImplementedError):
            file_link_created = False
        if file_link_created:
            self.addCleanup(lambda: link.unlink(missing_ok=True))

        linked_dir_target = self.root / "linked-target"
        write(linked_dir_target / "linked-inner.tmp", b"linked-dir-file")
        dir_link = self.temp / "Rust" / "linked-dir"
        dir_link_created = self._create_directory_link(dir_link, linked_dir_target)
        if dir_link_created:
            self.addCleanup(self._remove_link, dir_link)
        if not file_link_created and not dir_link_created:
            self.skipTest("This environment cannot create file symlinks or directory junctions in temp")

        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        paths = _candidate_paths(plan, GROUP_RUST)
        if file_link_created:
            self.assertNotIn(_norm(link), paths)
        if dir_link_created:
            self.assertNotIn(_norm(dir_link / "linked-inner.tmp"), paths)
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, 0)
        self.assertEqual(target.read_bytes(), b"target-must-survive")
        self.assertEqual((linked_dir_target / "linked-inner.tmp").read_bytes(), b"linked-dir-file")

    @staticmethod
    def _remove_link(link: Path) -> None:
        try:
            link.rmdir()
        except OSError:
            try:
                link.unlink(missing_ok=True)
            except OSError:
                pass


class MissingFileTests(_CompatCase):
    def test_removed_source_folder_is_skipped_and_other_locations_still_clean(self):
        volatile = write(self.temp / "Rust" / "gone.tmp", b"volatile")
        stable = write(self.local / "Rust" / "cache" / "stable.cache", b"stable-cache")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        self.assertGreaterEqual(len(plan.candidates), 2)
        import shutil

        shutil.rmtree(self.temp / "Rust")
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, 1)
        self.assertTrue(any("no longer available" in item for item in result.skipped), result.skipped)
        self.assertFalse(stable.exists())
        self.assertFalse(volatile.parent.exists())
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(stable.read_bytes(), b"stable-cache")

    def test_restore_recreates_destination_folders_removed_after_clean(self):
        import shutil

        source = write(self.temp / "Rust" / "nested" / "café.tmp", b"nested-content")
        cleaner = self.make_cleaner()
        result = cleaner.clean(cleaner.scan(), [GROUP_RUST])
        self.assertTrue(result.backup_id)
        shutil.rmtree(self.temp / "Rust")
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message + " " + " ".join(restored.errors))
        self.assertEqual(source.read_bytes(), b"nested-content")

    def test_plan_with_candidate_whose_root_disappeared_before_clean_is_skipped(self):
        source = write(self.temp / "Rust" / "x.tmp", b"x" * 10)
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        source.unlink()
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, 0)
        self.assertIsNone(result.backup_id)
        self.assertTrue(result.skipped)


def _lock_exclusive(path: Path):
    """Open a Windows file with share mode 0 so other opens fail until closed."""
    if os.name != "nt":
        return None
    import ctypes
    import ctypes.wintypes as wt

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateFileW.argtypes = [
        wt.LPCWSTR,
        wt.DWORD,
        wt.DWORD,
        ctypes.c_void_p,
        wt.DWORD,
        wt.DWORD,
        wt.HANDLE,
    ]
    kernel32.CreateFileW.restype = wt.HANDLE
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.restype = wt.BOOL
    generic_read = 0x80000000
    open_existing = 3
    file_attribute_normal = 0x80
    handle = kernel32.CreateFileW(
        str(path), generic_read, 0, None, open_existing, file_attribute_normal, None
    )
    if not handle or handle == ctypes.c_void_p(-1).value:
        return None

    def release() -> None:
        kernel32.CloseHandle(handle)

    return release


class PermissionRestrictionTests(_CompatCase):
    @unittest.skipUnless(os.name == "nt", "exclusive file lock test needs Windows")
    def test_exclusively_locked_file_is_reported_and_other_files_still_backed_up(self):
        locked = write(self.temp / "Rust" / "locked.tmp", b"locked-content")
        other = write(self.temp / "Rust" / "other.tmp", b"other-content")
        release = _lock_exclusive(locked)
        if release is None:
            self.skipTest("Could not acquire an exclusive Windows file lock in this environment")
        try:
            cleaner = self.make_cleaner()
            plan = cleaner.scan()
            self.assertEqual({_norm(p) for p in (locked, other)}, _candidate_paths(plan, GROUP_RUST))
            result = cleaner.clean(plan, [GROUP_RUST])
            self.assertFalse(result.ok)
            self.assertEqual(result.file_count, 1)
            self.assertTrue(any("Could not clean" in error for error in result.errors), result.errors)
            self.assertTrue(any("locked.tmp" in error for error in result.errors), result.errors)
            self.assertTrue(result.backup_id)
            self.assertTrue(locked.exists())
            self.assertFalse(other.exists())
        finally:
            release()
        # After closing the handle the untouched file has its original content.
        self.assertEqual(locked.read_bytes(), b"locked-content")
        records = cleaner.list_backups()
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].file_count, 1)
        self.assertEqual(cleaner.verify_backups().verified, 1)
        # The locked file was never moved, so it is not part of the backup. A
        # restore returns the backed-up file without touching the locked one.
        restored = cleaner.restore_backup()
        self.assertTrue(restored.ok, msg=restored.message)
        self.assertEqual(restored.restored_files, 1)
        self.assertEqual(restored.conflicts, ())
        self.assertEqual(other.read_bytes(), b"other-content")
        self.assertEqual(locked.read_bytes(), b"locked-content")

    def test_read_only_file_attribute_is_handled_without_data_loss(self):
        source = write(self.temp / "Rust" / "readonly.tmp", b"read-only-content")
        os.chmod(source, stat.S_IREAD)
        self.addCleanup(self._restore_write_access, source)
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        self.assertIn(_norm(source), _candidate_paths(plan, GROUP_RUST))
        result = cleaner.clean(plan, [GROUP_RUST])
        # On Windows moving a read-only file can succeed or fail depending on
        # attributes; either outcome must be safe and reported accurately.
        if result.ok and result.file_count == 1:
            records = cleaner.list_backups()
            self.assertEqual(len(records), 1)
            report = cleaner.verify_backups()
            self.assertEqual(report.verified, 1)
            self.assertEqual(report.issues, ())
            restored = cleaner.restore_backup()
            self.assertTrue(restored.ok, msg=restored.message)
            self.assertEqual(source.read_bytes(), b"read-only-content")
        else:
            self.assertTrue(source.exists())
            self.assertEqual(source.read_bytes(), b"read-only-content")
            self.assertTrue(any("Could not clean" in error for error in result.errors), result.errors)

    @staticmethod
    def _restore_write_access(path: Path) -> None:
        try:
            os.chmod(path, stat.S_IREAD | stat.S_IWRITE)
        except OSError:
            pass


class CorruptConfigurationTests(_CompatCase):
    def test_invalid_json_settings_falls_back_with_warning_and_scan_still_works(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text("{ this is not json", encoding="utf-8")
        source = write(self.temp / "Rust" / "a.tmp", b"a")
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        self.assertTrue(any("Could not read settings file" in warning for warning in plan.warnings), plan.warnings)
        self.assertIn(_norm(source), _candidate_paths(plan, GROUP_RUST))
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertFalse(source.exists())

    def test_settings_with_invalid_types_warns_and_ignores_outside_custom_path(self):
        outside = self.outside_directory()
        outside_install = outside / "RealLikeRust"
        write(outside_install / "RustClient.exe", b"MZ-outside")
        outside_log = write(outside_install / "output_log.txt", b"outside-log")
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_bytes(
            b"\xff\xfe" + json.dumps(
                {
                    "schema_version": 1,
                    "backups": {"max_age_days": "abc", "max_backups": 1.5, "max_total_mb": -4},
                    "backup_security": {"encrypt_backups": "yes"},
                    "custom_game_paths": {
                        "rust": [123, "relative/folder", str(outside_install)],
                        "robrun": 42,
                    },
                }
            ).encode("utf-8")
        )
        settings, warnings = load_settings(self.data_dir)
        self.assertEqual(settings.backup_policy.max_age_days, 30.0)
        self.assertEqual(settings.backup_policy.max_backups, 100)
        self.assertEqual(settings.backup_policy.max_total_mb, 200.0)
        self.assertFalse(settings.encrypt_backups)
        self.assertTrue(any("Could not read settings file" in warning for warning in warnings), warnings)

        (self.data_dir / "settings.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "backups": {"max_age_days": "abc", "max_backups": 1.5, "max_total_mb": -4},
                    "backup_security": {"encrypt_backups": "yes"},
                    "custom_game_paths": {
                        "rust": [123, "relative/folder", str(outside_install)],
                        "robrun": 42,
                    },
                }
            ),
            encoding="utf-8",
        )
        settings, warnings = load_settings(self.data_dir)
        self.assertEqual(settings.backup_policy.max_age_days, 30.0)
        self.assertEqual(settings.backup_policy.max_backups, 100)
        self.assertEqual(settings.backup_policy.max_total_mb, 200.0)
        self.assertTrue(any("max_age_days" in warning for warning in warnings), warnings)
        self.assertTrue(any("encrypt_backups" in warning for warning in warnings), warnings)
        self.assertTrue(any("robrun" in warning for warning in warnings), warnings)

        cleaner = self.make_cleaner(registry=FakeRegistry())
        plan = cleaner.scan()
        self.assertTrue(any("max_age_days" in warning for warning in plan.warnings), plan.warnings)
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        self.assertNotIn("Custom path", rust.detected_by)
        self.assertEqual(rust.install_paths, ())
        self.assertEqual(_candidate_paths(plan, GROUP_RUST), set())
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(outside_log.read_bytes(), b"outside-log")
        self.assertTrue((outside_install / "RustClient.exe").exists())

    def test_wrong_settings_schema_version_uses_defaults_with_warning(self):
        self.data_dir.mkdir(parents=True, exist_ok=True)
        (self.data_dir / "settings.json").write_text(
            json.dumps({"schema_version": 999, "custom_game_paths": {"rust": ["relative"]}}),
            encoding="utf-8",
        )
        settings, warnings = load_settings(self.data_dir)
        self.assertEqual(settings.custom_rust_paths, ())
        self.assertTrue(any("schema version" in warning.lower() for warning in warnings), warnings)
        cleaner = self.make_cleaner()
        plan = cleaner.scan()
        self.assertTrue(any("schema version" in warning.lower() for warning in plan.warnings), plan.warnings)

    def test_corrupt_vdf_and_outside_or_missing_library_paths_are_safe(self):
        steam = self.root / "CustomSteam"
        (steam / "steamapps").mkdir(parents=True, exist_ok=True)
        (steam / "config").mkdir(parents=True, exist_ok=True)
        inside_library = self.root / "SteamLib"
        inside_install = inside_library / "steamapps" / "common" / "Rust"
        write(inside_install / "RustClient.exe", b"MZ-inside")
        inside_log = write(inside_install / "output_log.txt", b"inside-log")
        inside_media = write(inside_install / "temp" / "a.webm", b"inside-media")
        outside = self.outside_directory()
        outside_library = outside / "OutsideLib"
        outside_install = outside_library / "steamapps" / "common" / "Rust"
        write(outside_install / "RustClient.exe", b"MZ-outside")
        outside_log = write(outside_install / "output_log.txt", b"outside-log")
        outside_media = write(outside_install / "temp" / "b.webm", b"outside-media")

        def escaped(path: Path) -> str:
            return str(path).replace("\\", "\\\\")

        corrupt = (
            b"\xff\xfe\x00 garbage text without valid tokens {{ [[ unbalanced\n"
            + ('"path"  "' + escaped(inside_library) + '"\n').encode("ascii")
            + ('"path"  "' + escaped(outside_library) + '"\n').encode("ascii")
            + b'"path"  "Z:\\\\NoSuchDrive\\\\SteamLibrary"\n'
            + b'"path"  "\x00\x01\x02"\n'
        )
        (steam / "steamapps" / "libraryfolders.vdf").write_bytes(corrupt)
        (steam / "config" / "libraryfolders.vdf").write_bytes(b"\x00\xff\xfe not a vdf at all")
        registry = FakeRegistry(steam_roots=[steam])
        cleaner = self.make_cleaner(env={}, registry=registry)
        plan = cleaner.scan()
        rust = next(item for item in plan.installations if item.group == GROUP_RUST)
        self.assertEqual(rust.install_paths, (inside_install,))
        self.assertIn("Steam library", rust.detected_by)
        paths = _candidate_paths(plan, GROUP_RUST)
        self.assertIn(_norm(inside_log), paths)
        self.assertIn(_norm(inside_media), paths)
        self.assertFalse(any("hwis-compat-outside" in path for path in paths))
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertEqual(result.file_count, 2)
        self.assertFalse(inside_log.exists())
        self.assertEqual(outside_log.read_bytes(), b"outside-log")
        self.assertEqual(outside_media.read_bytes(), b"outside-media")
        self.assertTrue((outside_install / "RustClient.exe").exists())

    def test_uninstall_entries_with_missing_fields_and_odd_paths_do_not_crash(self):
        rust_install = self.root / "Quoted Rust Install"
        write(rust_install / "RustClient.exe", b"MZ")
        log = write(rust_install / "output_log.txt", b"log")
        robrun_install = self.root / "Fake Robrun Folder"
        robrun_install.mkdir(parents=True)
        entries = [
            {},
            {"displayname": ""},
            {"displayname": "Rust"},
            {"displayname": "Rust", "installlocation": "   "},
            {"installlocation": str(rust_install)},
            {"displayname": "  rUsT  ", "installlocation": f'  "{rust_install}"  ', "unknown": "x"},
            {"displayname": "ROB RUN", "installlocation": f'"{robrun_install}"'},
            {"displayname": "Some Other Game", "installlocation": "Z:\\Elsewhere"},
        ]
        registry = FakeRegistry(entries=entries)
        cleaner = self.make_cleaner(env={}, registry=registry)
        plan = cleaner.scan()
        installations = {item.group: item for item in plan.installations}
        self.assertIn(rust_install, installations[GROUP_RUST].install_paths)
        self.assertIn("Uninstall entry", installations[GROUP_RUST].detected_by)
        self.assertIn(robrun_install, installations[GROUP_ROBRUN].install_paths)
        self.assertEqual(_candidate_paths(plan, GROUP_RUST), {_norm(log)})
        result = cleaner.clean(plan, [GROUP_RUST])
        self.assertTrue(result.ok, msg=result.errors)
        self.assertFalse(log.exists())
        self.assertTrue((rust_install / "RustClient.exe").exists())


if __name__ == "__main__":
    unittest.main()
