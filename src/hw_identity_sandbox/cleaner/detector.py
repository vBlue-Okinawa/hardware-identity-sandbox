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
    """Read-only lookup of uninstall registry entries."""

    _KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"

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


def _normal_game_name(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", value.lower())


def _existing_dir(path: Path) -> bool:
    try:
        return path.is_dir()
    except OSError:
        return False


def _read_steam_libraries(env: EnvironmentPaths) -> list[Path]:
    """Read Steam's library list and return candidate library root folders."""
    libraries: list[Path] = []
    steam_roots: list[Path] = []
    for program_dir in env.program_files:
        candidate = program_dir / "Steam"
        if _existing_dir(candidate) and candidate not in steam_roots:
            steam_roots.append(candidate)
    for steam_root in steam_roots:
        if steam_root not in libraries:
            libraries.append(steam_root)
        metadata = steam_root / "steamapps" / "libraryfolders.vdf"
        try:
            text = metadata.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        for match in re.finditer(r'"path"\s+"([^"]+)"', text, flags=re.IGNORECASE):
            raw = match.group(1).replace("\\\\", "\\")
            path = Path(raw)
            if _existing_dir(path) and path not in libraries:
                libraries.append(path)
    return libraries


def detect_installations(
    env: EnvironmentPaths,
    registry_entries: list[dict[str, str]] | None = None,
) -> tuple[DetectedInstallation, ...]:
    """Detect Rust and Robrun from known folders and uninstall entries only."""
    entries = registry_entries if registry_entries is not None else WindowsRegistryReader().read_uninstall_entries()
    rust_installs: list[Path] = []
    rust_data: list[Path] = []
    rust_basis: list[str] = []

    for library in _read_steam_libraries(env):
        candidate = library / "steamapps" / "common" / "Rust"
        if _existing_dir(candidate) and candidate not in rust_installs:
            rust_installs.append(candidate)
            rust_basis.append("Steam library")
    for entry in entries:
        if _normal_game_name(entry.get("displayname", "")) != "rust":
            continue
        location = entry.get("installlocation", "").strip()
        if location:
            path = Path(location)
            if _existing_dir(path) and path not in rust_installs:
                rust_installs.append(path)
                rust_basis.append("Uninstall entry")
    if env.local_appdata is not None:
        data_dir = env.local_appdata / "Rust"
        if _existing_dir(data_dir):
            rust_data.append(data_dir)
            if not rust_installs:
                rust_basis.append("Local data folder")

    robrun_installs: list[Path] = []
    robrun_data: list[Path] = []
    robrun_basis: list[str] = []

    for entry in entries:
        if "robrun" not in _normal_game_name(entry.get("displayname", "")):
            continue
        location = entry.get("installlocation", "").strip()
        if location:
            path = Path(location)
            if _existing_dir(path) and path not in robrun_installs:
                robrun_installs.append(path)
                robrun_basis.append("Uninstall entry")
    for variant in ROBRUN_NAMES:
        if env.local_appdata is not None:
            candidate = env.local_appdata / "Programs" / variant
            if _existing_dir(candidate) and candidate not in robrun_installs:
                robrun_installs.append(candidate)
                robrun_basis.append("Local app folder")
            candidate = env.local_appdata / variant
            if _existing_dir(candidate) and candidate not in robrun_data:
                robrun_data.append(candidate)
                robrun_basis.append("Local app folder")
        if env.appdata is not None:
            candidate = env.appdata / variant
            if _existing_dir(candidate) and candidate not in robrun_data:
                robrun_data.append(candidate)
                robrun_basis.append("Roaming app folder")
        for program_dir in env.program_files:
            candidate = program_dir / variant
            if _existing_dir(candidate) and candidate not in robrun_installs:
                robrun_installs.append(candidate)
                robrun_basis.append("Program folder")
    if env.local_low is not None:
        for parts in ROBRUN_LOCALLOW_DIRS:
            candidate = env.local_low.joinpath(*parts)
            if _existing_dir(candidate) and candidate not in robrun_data:
                robrun_data.append(candidate)
                robrun_basis.append("LocalLow data folder")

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
) -> list[CleanupRule]:
    """Build the complete allow-list of cleanup roots for the given environment."""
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
            add(
                "rust_install_logs",
                GROUP_RUST,
                "Rust output logs",
                "logs",
                install_path / "RustClient_Data",
                ("output_log*.txt",),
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
) -> tuple[DetectedInstallation, ...]:
    try:
        entries = registry_reader.read_uninstall_entries() if registry_reader is not None else None
    except Exception:
        entries = []
    return detect_installations(env, entries)
