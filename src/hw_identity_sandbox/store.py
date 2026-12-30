"""Local storage for saved profiles, temporary session profiles and diagnostics.

Layout under the data directory::

    profiles/<uuid>.json        Durable saved profiles
    profile-backups/<id>.json   Automatic backups before saved edits, deletes and restores
    session/session.json        Temporary profiles for the running test environment
    logs/app.log                Rotating diagnostic log
    .instance.lock              Prevents two running instances sharing a data directory
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import uuid
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .errors import ProfileFormatError, StorageError
from .models import (
    SCHEMA_VERSION,
    HardwareProfile,
    Lifetime,
    utc_now,
)

_PROFILE_BACKUP_SCHEMA = 1
_PROFILE_BACKUP_REASONS = frozenset({"edit", "delete", "restore"})


@dataclass(frozen=True)
class ProfileBackupRecord:
    """Metadata for one automatic saved-profile backup."""

    backup_id: str
    profile_id: str
    profile_name: str
    created_at: str
    reason: str
    path: Path


def atomic_write_text(path: Path, text: str) -> None:
    """Write text to a file atomically (same directory, then os.replace)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=str(path.parent),
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temp_name = handle.name
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_name, path)
        temp_name = None
    except OSError as exc:
        raise StorageError(f"Could not write '{path.name}': {exc}") from exc
    finally:
        if temp_name is not None:
            try:
                os.unlink(temp_name)
            except OSError:
                pass


def atomic_write_json(path: Path, data: Any) -> None:
    """Write JSON with stable formatting and an atomic replace."""
    try:
        text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    except (TypeError, ValueError) as exc:
        raise StorageError(f"Could not encode '{path.name}' as JSON: {exc}") from exc
    atomic_write_text(path, text)


@dataclass
class SessionState:
    """Temporary state for one run of the test environment."""

    session_id: str
    started_at: str
    temporary_profiles: list[HardwareProfile] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": SCHEMA_VERSION,
            "session_id": self.session_id,
            "started_at": self.started_at,
            "temporary_profiles": [profile.to_dict() for profile in self.temporary_profiles],
        }

    @classmethod
    def from_dict(cls, data: Any) -> "SessionState":
        if not isinstance(data, dict):
            raise ProfileFormatError("Session data must be an object.")
        if data.get("schema_version") != SCHEMA_VERSION:
            raise ProfileFormatError("Unsupported session schema version.")
        session_id = data.get("session_id")
        started_at = data.get("started_at")
        raw_profiles = data.get("temporary_profiles")
        if not isinstance(session_id, str) or not isinstance(started_at, str):
            raise ProfileFormatError("Session metadata is invalid.")
        try:
            uuid.UUID(session_id)
        except ValueError as exc:
            raise ProfileFormatError("Session ID is not a UUID.") from exc
        if not isinstance(raw_profiles, list):
            raise ProfileFormatError("Session temporary profile list is invalid.")
        profiles: list[HardwareProfile] = []
        for raw in raw_profiles:
            profile = HardwareProfile.from_dict(raw)
            if profile.lifetime is not Lifetime.TEMPORARY:
                raise ProfileFormatError("Session data contains a non-temporary profile.")
            profiles.append(profile)
        return cls(session_id=session_id, started_at=started_at, temporary_profiles=profiles)

    def find(self, profile_id: str) -> HardwareProfile | None:
        for profile in self.temporary_profiles:
            if profile.profile_id == profile_id:
                return profile
        return None


@dataclass(frozen=True)
class SessionOpenResult:
    session: SessionState
    discarded: int
    warnings: tuple[str, ...] = ()


class InstanceLock:
    """Advisory per-data-directory lock so two instances cannot share session state."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._handle: Any = None

    def acquire(self) -> None:
        if self._handle is not None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle = open(self.path, "a+b")
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
        except OSError as exc:
            raise StorageError(f"Could not open the instance lock file: {exc}") from exc

        locked = False
        try:
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                locked = True
            else:  # pragma: no cover - the app targets Windows
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                locked = True
        except OSError as exc:
            handle.close()
            raise StorageError(
                "Another Hardware Identity Sandbox instance is already using this data directory."
            ) from exc
        if locked:
            self._handle = handle

    def release(self) -> None:
        handle = self._handle
        self._handle = None
        if handle is None:
            return
        try:
            handle.seek(0)
            if os.name == "nt":
                import msvcrt

                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:  # pragma: no cover - the app targets Windows
                import fcntl

                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        except OSError:
            pass
        finally:
            try:
                handle.close()
            except OSError:
                pass


class ProfileStore:
    """File-backed storage with atomic writes and quarantine of corrupt files."""

    def __init__(self, data_dir: Path | str) -> None:
        self.data_dir = Path(data_dir).expanduser()
        self.profiles_dir = self.data_dir / "profiles"
        self.profile_backups_dir = self.data_dir / "profile-backups"
        self.session_dir = self.data_dir / "session"
        self.logs_dir = self.data_dir / "logs"
        self.session_path = self.session_dir / "session.json"
        try:
            for directory in (self.data_dir, self.profiles_dir, self.profile_backups_dir, self.session_dir, self.logs_dir):
                directory.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise StorageError(f"Could not create the data directory '{self.data_dir}': {exc}") from exc
        self.warnings: list[str] = []

    # ------------------------------------------------------------------ warnings
    def take_warnings(self) -> list[str]:
        warnings = list(self.warnings)
        self.warnings.clear()
        return warnings

    def _warn(self, message: str) -> None:
        self.warnings.append(message)

    def _quarantine(self, path: Path, reason: str) -> None:
        """Rename a corrupt file so the app can continue without deleting data."""
        stamp = f"{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}-{time.time_ns() % 1_000_000_000:09d}"
        target = path.with_name(f"{path.name}.corrupt-{stamp}")
        try:
            os.replace(path, target)
            self._warn(f"Moved unreadable file '{path.name}' to '{target.name}': {reason}")
        except OSError:
            self._warn(f"Could not read '{path.name}': {reason}")

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _canonical_id(profile_id: str) -> str:
        try:
            return str(uuid.UUID(str(profile_id)))
        except (ValueError, AttributeError, TypeError) as exc:
            raise ProfileFormatError("Profile ID is not a valid UUID.") from exc

    def _profile_path(self, profile_id: str) -> Path:
        return self.profiles_dir / f"{self._canonical_id(profile_id)}.json"

    # ------------------------------------------------------------------ sessions
    def _load_session(self, *, quarantine: bool = True) -> SessionState | None:
        if not self.session_path.exists():
            return None
        try:
            raw = self.session_path.read_text(encoding="utf-8")
            data = json.loads(raw)
            return SessionState.from_dict(data)
        except (OSError, json.JSONDecodeError, ProfileFormatError, UnicodeDecodeError) as exc:
            if quarantine:
                self._quarantine(self.session_path, str(exc))
            return None

    def load_session(self) -> SessionState | None:
        """Read the active session from disk. Corrupt state is quarantined."""
        return self._load_session(quarantine=True)

    def _write_session(self, state: SessionState) -> None:
        atomic_write_json(self.session_path, state.to_dict())

    def open_session(self) -> SessionOpenResult:
        """Start a new environment session and expire all previous temporary profiles."""
        previous = self._load_session(quarantine=True)
        discarded = len(previous.temporary_profiles) if previous is not None else 0
        session = SessionState(session_id=str(uuid.uuid4()), started_at=utc_now())
        self._write_session(session)
        return SessionOpenResult(session=session, discarded=discarded, warnings=tuple(self.take_warnings()))

    def close_session(self) -> int:
        """Expire all temporary profiles and remove the session marker.

        Returns the number of temporary profiles that were discarded.
        """
        previous = self._load_session(quarantine=True)
        discarded = len(previous.temporary_profiles) if previous is not None else 0
        try:
            if self.session_path.exists():
                self.session_path.unlink()
        except OSError as exc:
            raise StorageError(f"Could not close the test environment: {exc}") from exc
        return discarded

    def save_temporary(self, profile: HardwareProfile, *, replace_all: bool = False) -> SessionState:
        """Insert or replace a temporary profile and return the updated session.

        With replace_all=True the session holds only this temporary profile.
        The new session is written in one atomic operation.
        """
        if profile.lifetime is not Lifetime.TEMPORARY:
            raise ProfileFormatError("Only temporary profiles can be stored in session state.")
        state = self._load_session(quarantine=True)
        if state is None:
            raise StorageError("No active test environment session exists.")
        if replace_all:
            state.temporary_profiles = [replace(profile)]
        else:
            replaced = False
            updated: list[HardwareProfile] = []
            for item in state.temporary_profiles:
                if item.profile_id == profile.profile_id:
                    updated.append(replace(profile))
                    replaced = True
                else:
                    updated.append(item)
            if not replaced:
                updated.append(profile)
            state.temporary_profiles = updated
        self._write_session(state)
        return state

    def clear_temporary(self) -> int:
        """Expire all temporary profiles in the session state. Returns the count."""
        state = self._load_session(quarantine=True)
        if state is None or not state.temporary_profiles:
            return 0
        count = len(state.temporary_profiles)
        state.temporary_profiles = []
        self._write_session(state)
        return count

    def remove_temporary(self, profile_id: str) -> bool:
        """Remove one temporary profile from the active session."""
        state = self._load_session(quarantine=True)
        if state is None:
            return False
        kept = [profile for profile in state.temporary_profiles if profile.profile_id != profile_id]
        if len(kept) == len(state.temporary_profiles):
            return False
        state.temporary_profiles = kept
        self._write_session(state)
        return True

    # ------------------------------------------------------------------ saved profiles
    def _load_saved_file(self, path: Path) -> HardwareProfile:
        try:
            raw = path.read_text(encoding="utf-8")
            data = json.loads(raw)
            profile = HardwareProfile.from_dict(data)
        except (OSError, json.JSONDecodeError, UnicodeDecodeError, ProfileFormatError) as exc:
            self._quarantine(path, str(exc))
            raise ProfileFormatError(f"Profile '{path.name}' is unreadable: {exc}") from exc
        if profile.lifetime is not Lifetime.SAVED:
            raise ProfileFormatError(f"Profile '{path.name}' is not marked as saved.")
        return profile

    def save_saved(self, profile: HardwareProfile) -> None:
        """Create or replace a durable saved profile."""
        if profile.lifetime is not Lifetime.SAVED:
            raise ProfileFormatError("Only saved profiles can be written to the profile library.")
        errors = [issue.message for issue in _profile_validation_errors(profile)]
        if errors:
            raise ProfileFormatError("Profile data is invalid: " + " ".join(errors))
        atomic_write_json(self._profile_path(profile.profile_id), profile.to_dict())

    def load_saved(self, profile_id: str) -> HardwareProfile:
        path = self._profile_path(profile_id)
        if not path.exists():
            raise StorageError("The saved profile no longer exists.")
        return self._load_saved_file(path)

    def saved_exists(self, profile_id: str) -> bool:
        try:
            return self._profile_path(profile_id).exists()
        except ProfileFormatError:
            return False

    def list_saved(self) -> list[HardwareProfile]:
        profiles: list[HardwareProfile] = []
        try:
            paths = sorted(self.profiles_dir.glob("*.json"))
        except OSError as exc:
            raise StorageError(f"Could not list saved profiles: {exc}") from exc
        for path in paths:
            try:
                profiles.append(self._load_saved_file(path))
            except ProfileFormatError:
                continue  # Already quarantined and recorded as a warning.
        profiles.sort(key=lambda item: (item.updated_at, item.name.lower()), reverse=True)
        return profiles

    def delete_saved(self, profile_id: str) -> bool:
        path = self._profile_path(profile_id)
        try:
            if not path.exists():
                return False
            path.unlink()
            return True
        except OSError as exc:
            raise StorageError(f"Could not delete the saved profile: {exc}") from exc

    # ------------------------------------------------------------------ saved-profile backups
    def backup_saved(self, profile_id: str, *, reason: str) -> ProfileBackupRecord | None:
        """Copy the current saved profile into the backup folder before a change."""
        if reason not in _PROFILE_BACKUP_REASONS:
            raise ValueError(f"Unsupported profile backup reason: {reason!r}")
        path = self._profile_path(profile_id)
        if not path.exists():
            return None
        profile = self._load_saved_file(path)
        created_at = utc_now()
        backup_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:8]
        payload = {
            "schema_version": _PROFILE_BACKUP_SCHEMA,
            "backup_id": backup_id,
            "created_at": created_at,
            "reason": reason,
            "profile_id": profile.profile_id,
            "profile": profile.to_dict(),
        }
        backup_path = self.profile_backups_dir / f"{backup_id}.json"
        atomic_write_json(backup_path, payload)
        return ProfileBackupRecord(
            backup_id=backup_id,
            profile_id=profile.profile_id,
            profile_name=profile.name,
            created_at=created_at,
            reason=reason,
            path=backup_path,
        )

    def _parse_profile_backup(self, path: Path) -> tuple[ProfileBackupRecord, HardwareProfile]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ProfileFormatError(f"Profile backup '{path.name}' is unreadable: {exc}") from exc
        if not isinstance(data, dict) or data.get("schema_version") != _PROFILE_BACKUP_SCHEMA:
            raise ProfileFormatError(f"Profile backup '{path.name}' has an unsupported format.")
        raw_profile = data.get("profile")
        if not isinstance(raw_profile, dict):
            raise ProfileFormatError(f"Profile backup '{path.name}' has no profile data.")
        try:
            profile = HardwareProfile.from_dict(raw_profile)
        except (ProfileFormatError, ValueError, TypeError) as exc:
            raise ProfileFormatError(f"Profile backup '{path.name}' is invalid: {exc}") from exc
        if profile.lifetime is not Lifetime.SAVED:
            raise ProfileFormatError(f"Profile backup '{path.name}' is not a saved profile.")
        profile_id = self._canonical_id(str(data.get("profile_id", "")))
        if profile.profile_id != profile_id:
            raise ProfileFormatError(f"Profile backup '{path.name}' has a mismatched profile ID.")
        backup_id = data.get("backup_id")
        created_at = data.get("created_at")
        reason = data.get("reason")
        if (
            not isinstance(backup_id, str)
            or not backup_id
            or not isinstance(created_at, str)
            or not created_at
            or reason not in _PROFILE_BACKUP_REASONS
        ):
            raise ProfileFormatError(f"Profile backup '{path.name}' has invalid metadata.")
        record = ProfileBackupRecord(
            backup_id=backup_id,
            profile_id=profile.profile_id,
            profile_name=profile.name,
            created_at=created_at,
            reason=str(reason),
            path=path,
        )
        return record, profile

    def list_profile_backups(self) -> list[ProfileBackupRecord]:
        """Return readable saved-profile backups, newest first."""
        records: list[ProfileBackupRecord] = []
        try:
            paths = sorted(self.profile_backups_dir.glob("*.json"))
        except OSError as exc:
            raise StorageError(f"Could not list saved-profile backups: {exc}") from exc
        for path in paths:
            try:
                record, _profile = self._parse_profile_backup(path)
            except ProfileFormatError as exc:
                self._warn(f"Skipped unreadable saved-profile backup '{path.name}': {exc}")
                continue
            records.append(record)
        records.sort(key=lambda item: (item.created_at, item.backup_id), reverse=True)
        return records

    def restore_profile_backup(self, backup_id: str | None = None) -> HardwareProfile:
        """Restore the newest saved-profile backup, or a selected one.

        If the profile exists now, its current version is backed up first, so
        the restore itself can be undone. The used backup file is removed only
        after the restored profile is written.
        """
        records = self.list_profile_backups()
        if not records:
            raise StorageError("No saved-profile backup is available to restore.")
        if backup_id is None:
            selected = records[0]
        else:
            selected = next((record for record in records if record.backup_id == backup_id), None)
            if selected is None:
                raise StorageError("The selected saved-profile backup was not found.")
        _record, profile = self._parse_profile_backup(selected.path)
        target = self._profile_path(profile.profile_id)
        if target.exists():
            self.backup_saved(profile.profile_id, reason="restore")
        atomic_write_json(target, profile.to_dict())
        try:
            selected.path.unlink()
        except OSError as exc:
            self._warn(
                f"Restored saved profile '{profile.name}' from backup '{selected.backup_id}', "
                f"but could not remove the used backup file: {exc}"
            )
        return profile


def _profile_validation_errors(profile: HardwareProfile) -> list:
    from .models import validate_profile

    return [issue for issue in validate_profile(profile) if issue.severity == "error"]
