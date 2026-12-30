"""Targeted game detection and cleanup rule definitions.

Only well-known per-user application folders, Steam library metadata,
uninstall registry entries and their temp/cache/log/dump subfolders are read.
The whole disk is never scanned.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Protocol

from ..isolation import is_within_boundary
from .models import (
    GROUP_ROBRUN,
    GROUP_RUST,
    GROUP_SANDBOX,
    CleanupRule,
    DetectedInstallation,
    EnvironmentPaths,
)

ROBRUN_NAMES = ("Robrun", "ROB RUN", "Rob Run", "ROBRUN")
ROBRUN_FILE_PREFIXES = ("Robrun", "ROB RUN", "ROBRUN")
# Verified on a host with Robrun installed: Unity logs are under
# %USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN. Saves, settings, Sentry data
# and Media stay in the same folder and must not be scanned.
ROBRUN_LOCALLOW_DIRS = (
    ("Kefir", "ROB RUN"),
    ("Kefir", "Rob Run"),
    ("Kefir", "Robrun"),
    ("Kefir", "ROBRUN"),
)
ROBRUN_LOCALLOW_LOG_PATTERNS = ("Player.log", "Player-prev.log", "*.log", "*.log.*")

TEMP_PATTERNS = ("*.tmp", "*.temp", "*.log", "*.dmp", "*.mdmp", "*.old", "*.cache", "*.log.*")
CACHE_PATTERNS = ("*.cache", "*.tmp", "*.temp", "*.log", "*.dmp", "*.old")
LOG_PATTERNS = ("*.log", "*.log.*", "*.old", "output_log*.txt")
DUMP_PATTERNS = ("*.dmp", "*.mdmp")
RUST_DUMP_PATTERNS = ("RustClient*.dmp", "Rust*.dmp")
ROBRUN_DUMP_PATTERNS = tuple(f"{prefix}*.dmp" for prefix in ROBRUN_FILE_PREFIXES) + tuple(
    f"{prefix}*.mdmp" for prefix in ROBRUN_FILE_PREFIXES
)


def _env_value(env: Mapping[str, str], *names: str) -> str | None:
    lowered = {str(key).lower(): value for key, value in env.items()}
    for name in names:
        value = lowered.get(name.lower())
        if value:
            return str(value)
    return None


def environment_paths(env: Mapping[str, str] | None = None) -> EnvironmentPaths:
    """Extract only the environment roots the cleaner is allowed to use."""
    source: Mapping[str, str] = os.environ if env is None else env
    local = _env_value(source, "LOCALAPPDATA")
    roaming = _env_value(source, "APPDATA")
    temp = _env_value(source, "TEMP", "TMP")
    profile = _env_value(source, "USERPROFILE")
    program_dirs: list[Path] = []
    for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432"):
        value = _env_value(source, name)
        if value:
            candidate = Path(value)
            if candidate not in program_dirs:
                program_dirs.append(candidate)
    local_path = Path(local) if local else None
    temp_path = Path(temp) if temp else (local_path / "Temp" if local_path else None)
    profile_path = Path(profile) if profile else None
    if profile_path is not None:
        local_low_path = profile_path / "AppData" / "LocalLow"
    elif local_path is not None:
        local_low_path = local_path.parent / "LocalLow"
    else:
        local_low_path = None
    return EnvironmentPaths(
        local_appdata=local_path,
        appdata=Path(roaming) if roaming else None,
        temp=temp_path,
        program_files=tuple(program_dirs),
        user_profile=profile_path,
        local_low=local_low_path,
    )


class RegistryReader(Protocol):
    def read_uninstall_entries(self) -> list[dict[str, str]]:  # pragma: no cover - protocol
        ...


class WindowsRegistryReader:
    """Read-only lookup of uninstall registry entries and Steam roots."""

    _KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"

    def read_steam_roots(self) -> list[Path]:
        """Return Steam folder locations from documented Valve registry values."""
        if os.name != "nt":
            return []
        try:
            import winreg
        except ImportError:
            return []
        locations = (
            (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath", 0),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath", winreg.KEY_WOW64_32KEY),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath", winreg.KEY_WOW64_64KEY),
        )
        roots: list[Path] = []
        seen: set[str] = set()
        for hive, key_path, value_name, flag in locations:
            try:
                with winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | flag) as key:
                    value, _ = winreg.QueryValueEx(key, value_name)
            except OSError:
                continue
            if not isinstance(value, str) or not value.strip():
                continue
            candidate = Path(value.strip())
            key_text = os.path.normcase(os.path.abspath(str(candidate)))
            if key_text not in seen:
                seen.add(key_text)
                roots.append(candidate)
        return roots

    def read_uninstall_entries(self) -> list[dict[str, str]]:
        if os.name != "nt":
            return []
        try:
            import winreg
        except ImportError:
            return []
        entries: list[dict[str, str]] = []
        locations = (
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_64KEY),
            (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", winreg.KEY_WOW64_32KEY),
            (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall", 0),
        )
        for hive, key_path, flag in locations:
            try:
                with winreg.OpenKey(hive, key_path, 0, winreg.KEY_READ | flag) as root:
                    index = 0
                    while True:
                        try:
                            sub_name = winreg.EnumKey(root, index)
                        except OSError:
                            break
                        index += 1
                        try:
                            with winreg.OpenKey(root, sub_name) as sub:
                                item: dict[str, str] = {}
                                for field in ("DisplayName", "InstallLocation", "DisplayVersion", "Publisher"):
                                    try:
                                        value, _ = winreg.QueryValueEx(sub, field)
                                    except OSError:
                                        continue
                                    if isinstance(value, str):
                                        item[field.lower()] = value
                                if item.get("displayname"):
                                    entries.append(item)
                        except OSError:
                            continue
            except OSError:
                continue
        return entries


def _normal_game_name(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _entry_text(entry: object, key: str) -> str:
    """Read one registry-like entry field, ignoring non-dict entries and non-string values."""
    if not isinstance(entry, dict):
        return ""
    value = entry.get(key)
    return value if isinstance(value, str) else ""


def _existing_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _looks_like_rust_install(path: Path) -> bool:
    """Require a real Rust install marker before install-root/temp rules apply."""
    if not _existing_dir(path):
        return False
    try:
        return (path / "RustClient.exe").is_file() or (path / "RustClient_Data").is_dir()
    except OSError:
        return False


def _looks_like_robrun_install(path: Path) -> bool:
    """Require a Robrun executable or Unity data folder for custom paths."""
    if not _existing_dir(path):
        return False
    for variant in ROBRUN_NAMES:
        try:
            if (path / f"{variant}.exe").is_file() or (path / f"{variant}_Data").is_dir():
                return True
        except OSError:
            continue
    return False


def custom_path_error(group: str, path: Path | str) -> str | None:
    """Return a clear reason when a folder cannot be a custom game path."""
    candidate = Path(path).expanduser()
    if not candidate.is_absolute():
        return "Choose a full folder path. Relative paths are not supported."
    if not _existing_dir(candidate):
        return f"The folder '{candidate}' does not exist or cannot be read. Choose an existing game folder."
    if group == GROUP_RUST and not _looks_like_rust_install(candidate):
        return (
            "This folder does not look like a Rust installation. "
            "Choose the folder that contains RustClient.exe or RustClient_Data."
        )
    if group == GROUP_ROBRUN and not _looks_like_robrun_install(candidate):
        return (
            "This folder does not look like a Robrun installation. "
            "Choose the folder that contains Robrun.exe (or another ROB RUN name) or Robrun_Data."
        )
    return None


def _path_key(path: Path) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _read_steam_libraries(
    env: EnvironmentPaths,
    steam_roots: tuple[Path, ...] | list[Path] = (),
    isolation_root: Path | None = None,
) -> list[Path]:
    """Read Steam's library list and return candidate library root folders."""
    libraries: list[Path] = []
    seen_libraries: set[str] = set()
    roots: list[Path] = []
    seen_roots: set[str] = set()

    def add_root(candidate: Path) -> None:
        if isolation_root is not None and not is_within_boundary(candidate, isolation_root):
            return
        key = _path_key(candidate)
        if key not in seen_roots and _existing_dir(candidate):
            seen_roots.add(key)
            roots.append(candidate)

    for candidate in steam_roots:
        add_root(candidate)
    for program_dir in env.program_files:
        add_root(program_dir / "Steam")
    for steam_root in roots:
        key = _path_key(steam_root)
        if key not in seen_libraries:
            seen_libraries.add(key)
            libraries.append(steam_root)
        for metadata in (
            steam_root / "steamapps" / "libraryfolders.vdf",
            steam_root / "config" / "libraryfolders.vdf",
        ):
            try:
                text = metadata.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for match in re.finditer(r'"path"\s+"([^"]+)"', text, flags=re.IGNORECASE):
                raw = match.group(1).replace("\\\\", "\\")
                path = Path(raw)
                if isolation_root is not None and not is_within_boundary(path, isolation_root):
                    continue
                path_key = _path_key(path)
                if _existing_dir(path) and path_key not in seen_libraries:
                    seen_libraries.add(path_key)
                    libraries.append(path)
    return libraries


def _clean_location(value: object) -> str:
    if not isinstance(value, str):
        return ""
    return value.strip().strip('"').strip()


def detect_installations(
    env: EnvironmentPaths,
    registry_entries: list[dict[str, str]] | None = None,
    *,
    steam_roots: tuple[Path, ...] | list[Path] = (),
    custom_paths: Mapping[str, tuple[Path, ...] | list[Path]] | None = None,
    isolation_root: Path | None = None,
) -> tuple[DetectedInstallation, ...]:
    """Detect Rust and Robrun from known folders, uninstall entries and custom paths."""
    raw_entries = registry_entries if registry_entries is not None else WindowsRegistryReader().read_uninstall_entries()
    # A custom or damaged provider can return non-dict entries or non-string
    # values. Ignore those fields instead of failing the whole detection.
    entries = [entry for entry in (raw_entries or []) if isinstance(entry, dict)]
    custom = custom_paths or {}

    def in_boundary(path: Path) -> bool:
        return isolation_root is None or is_within_boundary(path, isolation_root)
    rust_installs: list[Path] = []
    rust_data: list[Path] = []
    rust_basis: list[str] = []
    seen_rust: set[str] = set()

    def add_rust_install(path: Path, basis: str) -> None:
        if not in_boundary(path):
            return
        key = _path_key(path)
        if _existing_dir(path) and key not in seen_rust:
            seen_rust.add(key)
            rust_installs.append(path)
            rust_basis.append(basis)

    for library in _read_steam_libraries(env, steam_roots, isolation_root):
        add_rust_install(library / "steamapps" / "common" / "Rust", "Steam library")
    for entry in entries:
        if _normal_game_name(_entry_text(entry, "displayname")) != "rust":
            continue
        location = _clean_location(_entry_text(entry, "installlocation"))
        if location:
            add_rust_install(Path(location), "Uninstall entry")
    for path in custom.get(GROUP_RUST, ()):
        candidate = Path(path)
        if _looks_like_rust_install(candidate):
            add_rust_install(candidate, "Custom path")
    if env.local_appdata is not None:
        data_dir = env.local_appdata / "Rust"
        if in_boundary(data_dir) and _existing_dir(data_dir):
            rust_data.append(data_dir)
            if not rust_installs:
                rust_basis.append("Local data folder")

    robrun_installs: list[Path] = []
    robrun_data: list[Path] = []
    robrun_basis: list[str] = []
    seen_robrun_installs: set[str] = set()
    seen_robrun_data: set[str] = set()

    def add_robrun_install(path: Path, basis: str) -> None:
        if not in_boundary(path):
            return
        key = _path_key(path)
        if _existing_dir(path) and key not in seen_robrun_installs:
            seen_robrun_installs.add(key)
            robrun_installs.append(path)
            robrun_basis.append(basis)

    def add_robrun_data(path: Path, basis: str) -> None:
        if not in_boundary(path):
            return
        key = _path_key(path)
        if _existing_dir(path) and key not in seen_robrun_data:
            seen_robrun_data.add(key)
            robrun_data.append(path)
            robrun_basis.append(basis)

    for entry in entries:
        if "robrun" not in _normal_game_name(_entry_text(entry, "displayname")):
            continue
        location = _clean_location(_entry_text(entry, "installlocation"))
        if location:
            add_robrun_install(Path(location), "Uninstall entry")
    for path in custom.get(GROUP_ROBRUN, ()):
        candidate = Path(path)
        if _looks_like_robrun_install(candidate):
            add_robrun_install(candidate, "Custom path")
    for variant in ROBRUN_NAMES:
        if env.local_appdata is not None:
            add_robrun_install(env.local_appdata / "Programs" / variant, "Local app folder")
            add_robrun_data(env.local_appdata / variant, "Local app folder")
        if env.appdata is not None:
            add_robrun_data(env.appdata / variant, "Roaming app folder")
        for program_dir in env.program_files:
            add_robrun_install(program_dir / variant, "Program folder")
    if env.local_low is not None:
        for parts in ROBRUN_LOCALLOW_DIRS:
            add_robrun_data(env.local_low.joinpath(*parts), "LocalLow data folder")

    def unique(items: list[str]) -> tuple[str, ...]:
        seen: list[str] = []
        for item in items:
            if item not in seen:
                seen.append(item)
        return tuple(seen)

    return (
        DetectedInstallation(
            group=GROUP_RUST,
            display_name="Rust",
            install_paths=tuple(rust_installs),
            data_paths=tuple(rust_data),
            detected_by=unique(rust_basis),
        ),
        DetectedInstallation(
            group=GROUP_ROBRUN,
            display_name="Robrun (ROB RUN)",
            install_paths=tuple(robrun_installs),
            data_paths=tuple(robrun_data),
            detected_by=unique(robrun_basis),
        ),
    )


def _unique_roots(roots: list[Path]) -> list[Path]:
    result: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = os.path.normcase(os.path.abspath(str(root)))
        if key not in seen:
            seen.add(key)
            result.append(root)
    return result


def build_rules(
    env: EnvironmentPaths,
    installations: tuple[DetectedInstallation, ...],
    data_dir: Path,
    *,
    isolation_root: Path | None = None,
) -> list[CleanupRule]:
    """Build the complete allow-list of cleanup roots for the given environment.

    When ``isolation_root`` is set, every rule root must be inside it.
    """
    rules: list[CleanupRule] = []
    seen_rule_roots: set[tuple[str, str]] = set()
    local = env.local_appdata
    roaming = env.appdata
    temp = env.temp

    def add(
        rule_id: str,
        group: str,
        title: str,
        category: str,
        root: Path,
        patterns: tuple[str, ...],
        *,
        recursive: bool = True,
        min_age_seconds: float = 0.0,
        max_depth: int = 6,
        apply_deny_words: bool = True,
    ) -> None:
        if isolation_root is not None and not is_within_boundary(root, isolation_root):
            return
        root_key = (rule_id, os.path.normcase(os.path.abspath(str(root))))
        if root_key in seen_rule_roots:
            return
        seen_rule_roots.add(root_key)
        rules.append(
            CleanupRule(
                rule_id=rule_id,
                group=group,
                title=title,
                category=category,
                root=root,
                patterns=patterns,
                recursive=recursive,
                max_depth=max_depth,
                min_age_seconds=min_age_seconds,
                apply_deny_words=apply_deny_words,
            )
        )

    # ---- Rust
    rust_temp_roots: list[Path] = []
    if temp is not None:
        rust_temp_roots.append(temp / "Rust")
    if local is not None:
        rust_temp_roots.append(local / "Temp" / "Rust")
    for root in _unique_roots(rust_temp_roots):
        add("rust_temp", GROUP_RUST, "Rust temporary files", "temp", root, TEMP_PATTERNS)
    if local is not None:
        add("rust_cache", GROUP_RUST, "Rust cache", "cache", local / "Rust" / "cache", CACHE_PATTERNS)
        add("rust_logs", GROUP_RUST, "Rust logs", "logs", local / "Rust" / "logs", LOG_PATTERNS)
        add("rust_crash_reports", GROUP_RUST, "Rust crash reports", "crash_dumps", local / "Rust" / "CrashReports", DUMP_PATTERNS)
        add(
            "rust_crash_dumps",
            GROUP_RUST,
            "Rust crash dumps",
            "crash_dumps",
            local / "CrashDumps",
            RUST_DUMP_PATTERNS,
            recursive=False,
        )
    rust_install = next((item for item in installations if item.group == GROUP_RUST), None)
    if rust_install is not None:
        for install_path in rust_install.install_paths:
            if not _looks_like_rust_install(install_path):
                # A registry or custom path can point at any folder. Only a
                # folder with Rust install markers gets install-root/temp rules.
                continue
            add(
                "rust_install_logs",
                GROUP_RUST,
                "Rust output logs",
                "logs",
                install_path / "RustClient_Data",
                ("output_log*.txt",),
                recursive=False,
            )
            # Host-verified layout: output_log.txt sits next to RustClient.exe.
            add(
                "rust_install_root_logs",
                GROUP_RUST,
                "Rust root output logs",
                "logs",
                install_path,
                ("output_log*.txt",),
                recursive=False,
            )
            # Host-verified layout: downloaded server images/video cache under temp.
            add(
                "rust_install_temp",
                GROUP_RUST,
                "Rust downloaded media cache",
                "temp",
                install_path / "temp",
                ("*.webm", "*.png", "*.jpg", "*.jpeg"),
                recursive=False,
            )

    # ---- Robrun (includes ROB RUN and ROBRUN folder names)
    robrun_temp_roots: list[Path] = []
    for variant in ROBRUN_NAMES:
        if temp is not None:
            robrun_temp_roots.append(temp / variant)
        if local is not None:
            robrun_temp_roots.append(local / "Temp" / variant)
    for root in _unique_roots(robrun_temp_roots):
        add("robrun_temp", GROUP_ROBRUN, "Robrun temporary files", "temp", root, TEMP_PATTERNS)
    robrun_data_bases: list[Path] = []
    if local is not None:
        robrun_data_bases.append(local)
    if roaming is not None:
        robrun_data_bases.append(roaming)
    for base in _unique_roots(robrun_data_bases):
        for variant in ROBRUN_NAMES:  # duplicates on case-insensitive disks are skipped by add()
            add("robrun_cache", GROUP_ROBRUN, "Robrun cache", "cache", base / variant / "cache", CACHE_PATTERNS)
            add("robrun_logs", GROUP_ROBRUN, "Robrun logs", "logs", base / variant / "logs", LOG_PATTERNS)
            add("robrun_temp", GROUP_ROBRUN, "Robrun temporary files", "temp", base / variant / "temp", TEMP_PATTERNS)
            add(
                "robrun_crash_reports",
                GROUP_ROBRUN,
                "Robrun crash reports",
                "crash_dumps",
                base / variant / "CrashReports",
                DUMP_PATTERNS,
            )
    if local is not None:
        add(
            "robrun_crash_dumps",
            GROUP_ROBRUN,
            "Robrun crash dumps",
            "crash_dumps",
            local / "CrashDumps",
            ROBRUN_DUMP_PATTERNS,
            recursive=False,
        )
    if env.local_low is not None:
        # Only direct log files in the shared Unity data root. Never recurse into
        # settings, player_prefs, Sentry, Media or other save/config subfolders.
        for parts in ROBRUN_LOCALLOW_DIRS:
            add(
                "robrun_locallow_logs",
                GROUP_ROBRUN,
                "Robrun Unity logs (LocalLow)",
                "logs",
                env.local_low.joinpath(*parts),
                ROBRUN_LOCALLOW_LOG_PATTERNS,
                recursive=False,
            )

    # ---- Sandbox leftovers. Saved profiles are never a cleanup target.
    for folder_name in ("session", "profiles"):
        folder = data_dir / folder_name
        add(
            "sandbox_quarantine",
            GROUP_SANDBOX,
            f"Sandbox quarantined files ({folder_name})",
            "sandbox_data",
            folder,
            ("*.corrupt-*",),
            recursive=False,
            apply_deny_words=False,
        )
        add(
            "sandbox_orphan_tmp",
            GROUP_SANDBOX,
            f"Sandbox incomplete writes ({folder_name})",
            "sandbox_data",
            folder,
            (".*.tmp",),
            recursive=False,
            min_age_seconds=600.0,
            apply_deny_words=False,
        )
    return rules


def build_installations(
    env: EnvironmentPaths,
    registry_reader: RegistryReader | None = None,
    custom_paths: Mapping[str, tuple[Path, ...] | list[Path]] | None = None,
    *,
    isolation_root: Path | None = None,
) -> tuple[DetectedInstallation, ...]:
    try:
        entries = registry_reader.read_uninstall_entries() if registry_reader is not None else None
    except Exception:
        entries = []
    steam_roots: list[Path] = []
    read_roots = getattr(registry_reader, "read_steam_roots", None) if registry_reader is not None else None
    if callable(read_roots):
        try:
            steam_roots = list(read_roots())
        except Exception:
            steam_roots = []
    try:
        return detect_installations(
            env, entries, steam_roots=steam_roots, custom_paths=custom_paths, isolation_root=isolation_root
        )
    except Exception:
        # Retry with no uninstall entries so one bad provider record cannot
        # break the whole scan; folder-based detection still runs.
        return detect_installations(
            env, [], steam_roots=steam_roots, custom_paths=custom_paths, isolation_root=isolation_root
        )
