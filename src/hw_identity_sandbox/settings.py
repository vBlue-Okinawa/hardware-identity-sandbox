"""User-configurable settings stored in ``<data_dir>/settings.json``.

Only two areas are configurable today:

* backup retention and storage limits for saved-profile and cleaner backups;
* optional custom installation folders for Rust and Robrun detection.

A missing settings file means default values. Invalid values fall back to the
default for that field and produce a warning. Nothing here touches the host
outside the application data folder.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SETTINGS_SCHEMA = 1
SETTINGS_FILENAME = "settings.json"


def _positive_number(value: Any, default: float, *, integer: bool = False) -> tuple[float | int, bool]:
    """Return a validated non-negative number and whether the input was valid."""
    if isinstance(value, bool) or value is None:
        return default, False
    if integer:
        if isinstance(value, int):
            number: float | int = value
        elif isinstance(value, float):
            if not math.isfinite(value) or not value.is_integer():
                return default, False
            number = int(value)
        elif isinstance(value, str):
            try:
                number = int(value.strip())
            except ValueError:
                return default, False
        else:
            return default, False
    else:
        try:
            number = float(value)
        except (TypeError, ValueError):
            return default, False
    if isinstance(number, float) and not math.isfinite(number):
        return default, False
    if number < 0:
        return default, False
    return number, True


@dataclass(frozen=True)
class BackupPolicy:
    """Retention policy shared by saved-profile and cleaner backups.

    Zero disables that limit. The newest backup is always kept so the last
    action can still be undone.
    """

    max_age_days: float = 30.0
    max_backups: int = 100
    max_total_mb: float = 200.0

    def __post_init__(self) -> None:
        for name, value, integer in (
            ("max_age_days", self.max_age_days, False),
            ("max_backups", self.max_backups, True),
            ("max_total_mb", self.max_total_mb, False),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{name} must be a number.")
            if isinstance(value, float) and not math.isfinite(value):
                raise ValueError(f"{name} must be a finite number.")
            if value < 0:
                raise ValueError(f"{name} cannot be negative.")
            if integer and int(value) != value:
                raise ValueError(f"{name} must be a whole number.")

    @property
    def max_total_bytes(self) -> int:
        return int(self.max_total_mb * 1024 * 1024)

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_age_days": self.max_age_days,
            "max_backups": int(self.max_backups),
            "max_total_mb": self.max_total_mb,
        }

    @classmethod
    def from_dict(cls, data: Any) -> tuple["BackupPolicy", list[str]]:
        warnings: list[str] = []
        if not isinstance(data, dict):
            return cls(), ["Backup settings must be an object; default values are used."]
        defaults = cls()
        values: dict[str, Any] = {}
        for name, default, integer in (
            ("max_age_days", defaults.max_age_days, False),
            ("max_backups", defaults.max_backups, True),
            ("max_total_mb", defaults.max_total_mb, False),
        ):
            raw = data.get(name, default)
            number, valid = _positive_number(raw, default, integer=integer)
            if not valid:
                warnings.append(f"Backup setting '{name}' is invalid; default {default} is used.")
            values[name] = int(number) if integer else float(number)
        return cls(**values), warnings


@dataclass(frozen=True)
class AppSettings:
    backup_policy: BackupPolicy = field(default_factory=BackupPolicy)
    custom_rust_paths: tuple[Path, ...] = ()
    custom_robrun_paths: tuple[Path, ...] = ()
    encrypt_backups: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SETTINGS_SCHEMA,
            "backups": self.backup_policy.to_dict(),
            "backup_security": {"encrypt_backups": bool(self.encrypt_backups)},
            "custom_game_paths": {
                "rust": [str(path) for path in self.custom_rust_paths],
                "robrun": [str(path) for path in self.custom_robrun_paths],
            },
        }

    @classmethod
    def from_dict(cls, data: Any) -> tuple["AppSettings", list[str]]:
        if not isinstance(data, dict):
            return cls(), ["Settings file must contain a JSON object; default values are used."]
        warnings: list[str] = []
        if data.get("schema_version", SETTINGS_SCHEMA) != SETTINGS_SCHEMA:
            warnings.append("Settings schema version is not supported; default values are used.")
            return cls(), warnings
        policy, policy_warnings = BackupPolicy.from_dict(data.get("backups", {}))
        warnings.extend(policy_warnings)
        raw_paths = data.get("custom_game_paths", {})
        if not isinstance(raw_paths, dict):
            warnings.append("Custom game paths must be an object; none are used.")
            raw_paths = {}

        def parse_paths(key: str) -> tuple[Path, ...]:
            values = raw_paths.get(key, [])
            if isinstance(values, str):
                values = [values]
            if not isinstance(values, list):
                warnings.append(f"Custom {key} paths must be a list; none are used.")
                return ()
            paths: list[Path] = []
            seen: set[str] = set()
            for item in values:
                if not isinstance(item, str) or not item.strip():
                    continue
                candidate = Path(item.strip()).expanduser()
                if not candidate.is_absolute():
                    warnings.append(f"Custom {key} path '{item}' is not absolute and was ignored.")
                    continue
                key_text = str(candidate).casefold()
                if key_text not in seen:
                    seen.add(key_text)
                    paths.append(candidate)
            return tuple(paths)

        raw_security = data.get("backup_security", {})
        if not isinstance(raw_security, dict):
            warnings.append("Backup security settings must be an object; backup encryption is off.")
            raw_security = {}
        encrypt_backups = raw_security.get("encrypt_backups", False)
        if not isinstance(encrypt_backups, bool):
            warnings.append("Backup setting 'encrypt_backups' must be true or false; encryption is off.")
            encrypt_backups = False

        return (
            cls(
                backup_policy=policy,
                custom_rust_paths=parse_paths("rust"),
                custom_robrun_paths=parse_paths("robrun"),
                encrypt_backups=encrypt_backups,
            ),
            warnings,
        )


def settings_path(data_dir: Path | str) -> Path:
    return Path(data_dir).expanduser() / SETTINGS_FILENAME


def load_settings(data_dir: Path | str) -> tuple[AppSettings, tuple[str, ...]]:
    """Read settings without creating or changing files."""
    path = settings_path(data_dir)
    if not path.exists():
        return AppSettings(), ()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        return AppSettings(), (f"Could not read settings file '{path.name}': {exc}. Default values are used.",)
    settings, warnings = AppSettings.from_dict(data)
    return settings, tuple(warnings)


def save_settings(data_dir: Path | str, settings: AppSettings) -> None:
    """Write settings atomically. Imports the store helper lazily to avoid a cycle."""
    from .store import atomic_write_json

    atomic_write_json(settings_path(data_dir), settings.to_dict())
