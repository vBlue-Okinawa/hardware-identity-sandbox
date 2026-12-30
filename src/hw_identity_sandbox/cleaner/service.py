"""Cleaner service: targeted scan, crash-safe backup cleanup and restore.

All deletions are performed by moving files into a transaction backup folder.
A manifest is written before any file moves. An interrupted transaction stays
``in_progress`` on disk and is rolled back automatically on the next start.
Only paths below the rule roots built by :mod:`detector` are accepted.
"""

from __future__ import annotations

import errno
import fnmatch
import hashlib
import json
import os
import shutil
import stat
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

from .. import APP_NAME, __version__
from ..backup_crypto import (
    MAGIC as ENCRYPTED_MAGIC,
    PASSPHRASE_MAGIC,
    BackupCryptoError,
    encryption_available,
    is_encrypted,
    is_passphrase_encrypted,
    passphrase_encryption_available,
    protect_bytes,
    protect_bytes_with_passphrase,
    unprotect_bytes,
    unprotect_bytes_with_passphrase,
    validate_passphrase_for_creation,
)
from ..isolation import (
    compute_isolation_root,
    is_boundary_root,
    is_under_system_temp,
    is_within_boundary,
)
from ..models import parse_utc, utc_now
from ..settings import BackupPolicy, load_settings, save_settings
from ..store import ProfileStore, atomic_write_json
from .detector import build_installations, build_rules, custom_path_error, environment_paths
from .models import (
    ALL_GROUPS,
    GROUP_ROBRUN,
    GROUP_RUST,
    GROUP_SANDBOX,
    BackupRecord,
    CleanerBackupIntegrityReport,
    CleanerCancelled,
    CleanerError,
    CleanupCandidate,
    CleanupResult,
    CleanupRule,
    DetectedInstallation,
    EnvironmentPaths,
    RestoreResult,
    ScanResult,
    format_bytes,
)

MAX_FILES_PER_RULE = 20_000
_DENY_SEGMENTS = frozenset(
    {
        "easyanticheat",
        "battleye",
        "anticheat",
        "anti-cheat",
        "security",
        "credentials",
        "credential",
        "tokens",
        "cookies",
        "accounts",
        "login",
        "saved",
        "saves",
        "savegames",
        "config",
        "configs",
        "settings",
        "userdata",
        "certificates",
        "secrets",
    }
)
_DENY_FILE_WORDS = (
    "config",
    "save",
    "credential",
    "account",
    "login",
    "token",
    "cookie",
    "secret",
    "security",
    "anticheat",
    "battleye",
    "easyanticheat",
)


def _norm(path: Path | str) -> str:
    return os.path.normcase(os.path.abspath(str(path)))


def _is_link(path: Path) -> bool:
    try:
        if path.is_symlink():
            return True
        is_junction = getattr(os.path, "isjunction", None)
        return bool(is_junction and is_junction(path))
    except OSError:
        return True


def _is_within(child: Path, parent: Path) -> bool:
    try:
        child_key = _norm(child)
        parent_key = _norm(parent)
        return os.path.commonpath([child_key, parent_key]) == parent_key
    except (ValueError, OSError):
        return False


class _CleanCancelled(Exception):
    """Internal signal: stop a cleanup and roll back moved files."""


def _check_cancel(
    cancel_event: threading.Event | None,
    message: str = "Cleaner scan was cancelled. No files were changed.",
) -> None:
    if cancel_event is not None and cancel_event.is_set():
        raise CleanerCancelled(message)


def _clean_encryption_mode(passphrase: str | None, encrypt_setting: bool) -> str:
    """Choose and validate the backup encryption mode before any file moves."""
    if passphrase is not None and passphrase != "":
        if not passphrase_encryption_available():
            raise CleanerError(
                "Passphrase backup encryption is not available on this system "
                "(the cryptography package is missing). No files were changed."
            )
        try:
            validate_passphrase_for_creation(passphrase)
        except BackupCryptoError as exc:
            raise CleanerError(str(exc)) from exc
        return "passphrase"
    if encrypt_setting:
        if not encryption_available():
            raise CleanerError(
                "Backup encryption is enabled in settings, but Windows DPAPI is not available. "
                "Turn off backup encryption in Backups, or run on Windows, before cleaning."
            )
        return "dpapi"
    return "none"


def _sha256_file(path: Path) -> str:
    with open(path, "rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _safe_join(root: Path, relative: str) -> Path | None:
    """Resolve a manifest or scan relative path without allowing traversal."""
    try:
        rel = PurePosixPath(relative)
    except (TypeError, ValueError):
        return None
    if not relative or rel.is_absolute() or not rel.parts:
        return None
    if any(part in ("", ".", "..") for part in rel.parts):
        return None
    candidate = root.joinpath(*rel.parts)
    if not _is_within(candidate, root):
        return None
    return candidate


def _parent_dirs_safe(root: Path, target: Path, cache: dict[str, bool] | None = None) -> bool:
    """Reject a symlink/junction root or any linked parent between root and target.

    The target itself is checked by the caller with a single no-follow stat.
    An optional per-operation cache stores each parent folder result, which
    avoids thousands of repeated checks on large cleanups and restores.
    """
    root_key = _norm(root)
    if cache is not None:
        cached_root = cache.get(root_key)
        if cached_root is None:
            cached_root = not _is_link(root)
            cache[root_key] = cached_root
        if not cached_root:
            return False
    elif _is_link(root):
        return False
    try:
        current = target.parent
        while _norm(current) != root_key:
            key = _norm(current)
            if cache is not None and key in cache:
                if not cache[key]:
                    return False
            else:
                safe = not _is_link(current)
                if cache is not None:
                    cache[key] = safe
                if not safe:
                    return False
            parent = current.parent
            if parent == current:
                return False
            current = parent
    except OSError:
        return False
    return True


def _parent_links_safe(root: Path, target: Path, cache: dict[str, bool] | None = None) -> bool:
    """Full safety check including the target path itself."""
    if _is_link(target):
        return False
    return _parent_dirs_safe(root, target, cache)


def _relative_allowed(rule: CleanupRule, relative: str) -> bool:
    """Apply one rule's allow-list to a relative path."""
    try:
        rel = PurePosixPath(relative)
    except (TypeError, ValueError):
        return False
    if not relative or rel.is_absolute() or not rel.parts:
        return False
    if any(part in ("", ".", "..") for part in rel.parts):
        return False
    max_parts = rule.max_depth + 1 if rule.recursive else 1
    if len(rel.parts) > max_parts:
        return False
    if rule.apply_deny_words:
        if any(part.lower() in _DENY_SEGMENTS for part in rel.parts[:-1]):
            return False
        if any(word in rel.name.lower() for word in _DENY_FILE_WORDS):
            return False
    lower_name = rel.name.lower()
    return any(fnmatch.fnmatch(lower_name, pattern.lower()) for pattern in rule.patterns)


class CleanerService:
    """Thread-safe cleaner used by the GUI and the automated tests."""

    def __init__(
        self,
        data_dir: Path | str,
        *,
        sandbox_service=None,
        env: Mapping[str, str] | None = None,
        registry_reader=None,
        logger=None,
    ) -> None:
        if env is not None and registry_reader is None:
            raise ValueError(
                "A custom environment must also pass registry_reader (for example an empty fake). "
                "Passing env alone does not isolate fixture scans from the real Windows registry."
            )
        self.data_dir = Path(data_dir).expanduser()
        self.isolated = env is not None
        self.isolation_root: Path | None = None
        self.env: EnvironmentPaths = environment_paths(env if env is not None else os.environ)
        if self.isolated:
            roots = [
                self.env.local_appdata,
                self.env.appdata,
                self.env.temp,
                self.env.user_profile,
                self.env.local_low,
                *self.env.program_files,
            ]
            # Fail closed: a broad or inconsistent fixture environment raises
            # IsolationError (a ValueError) before the store is touched.
            self.isolation_root = compute_isolation_root(self.data_dir, roots)
            if sandbox_service is not None:
                sandbox_data = Path(getattr(sandbox_service, "data_dir", self.data_dir)).expanduser()
                if not is_within_boundary(sandbox_data, self.isolation_root):
                    raise ValueError(
                        "The sandbox service data folder is outside the isolated fixture boundary. "
                        "Use the same temporary root for fixture data and fixture environment paths."
                    )
        self.sandbox_service = sandbox_service
        self.logger = logger or getattr(sandbox_service, "logger", None)
        self.store = sandbox_service.store if sandbox_service is not None else ProfileStore(self.data_dir)
        self.registry_reader = registry_reader
        self.transactions_dir = self.data_dir / "cleaner" / "transactions"
        if self.isolation_root is not None and not is_within_boundary(self.transactions_dir, self.isolation_root):
            raise ValueError("The cleaner backup folder is outside the isolated fixture boundary.")
        self._lock = threading.RLock()
        self._last_plan: ScanResult | None = None
        self._last_result: CleanupResult | None = None
        self._last_restore: RestoreResult | None = None
        self._startup_warning: str | None = None
        self._settings_warnings: list[str] = []
        try:
            self.transactions_dir.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            self._startup_warning = f"Could not create the cleaner backup folder: {exc}"
        with self._lock:
            startup_messages, startup_warnings = self._recover_interrupted_locked()
            self._startup_recovered = list(startup_messages)
            self._startup_warnings = list(startup_warnings)

    # ------------------------------------------------------------------ helpers
    def _log(self, level: str, message: str, *args) -> None:
        if self.logger is None:
            return
        try:
            getattr(self.logger, level)(message, *args)
        except Exception:
            pass

    def _current_rules(self) -> tuple[tuple[DetectedInstallation, ...], list[CleanupRule]]:
        settings, warnings = load_settings(self.data_dir)
        self._settings_warnings = list(warnings)
        custom_paths = {
            "rust": settings.custom_rust_paths,
            "robrun": settings.custom_robrun_paths,
        }
        installations = build_installations(
            self.env,
            self.registry_reader,
            custom_paths=custom_paths,
            isolation_root=self.isolation_root,
        )
        return installations, build_rules(
            self.env, installations, self.data_dir, isolation_root=self.isolation_root
        )

    def detect_installations(self) -> tuple[DetectedInstallation, ...]:
        """Read-only detection of supported game installations using current settings."""
        installations, _rules = self._current_rules()
        return tuple(installations)

    # ------------------------------------------------------------------ settings helpers
    def custom_paths(self) -> dict[str, tuple[Path, ...]]:
        settings, _warnings = load_settings(self.data_dir)
        return {"rust": settings.custom_rust_paths, "robrun": settings.custom_robrun_paths}

    def add_custom_path(self, group: str, path: Path | str) -> tuple[Path, ...]:
        """Validate and save one extra installation folder (never edited by hand)."""
        if group not in (GROUP_RUST, GROUP_ROBRUN):
            raise CleanerError("Custom folders are supported only for Rust and Robrun.")
        candidate = Path(path).expanduser()
        if self.isolation_root is not None and not is_within_boundary(candidate, self.isolation_root):
            raise CleanerError(
                "This folder is outside the isolated fixture boundary and was not added. "
                "Use a folder inside the temporary fixture root."
            )
        problem = custom_path_error(group, candidate)
        if problem is not None:
            raise CleanerError(problem + " No setting was changed.")
        settings, _warnings = load_settings(self.data_dir)
        key = os.path.normcase(os.path.abspath(str(candidate)))
        current = settings.custom_rust_paths if group == GROUP_RUST else settings.custom_robrun_paths
        if any(os.path.normcase(os.path.abspath(str(item))) == key for item in current):
            return current
        updated_paths = (*current, candidate)
        if group == GROUP_RUST:
            updated = type(settings)(
                backup_policy=settings.backup_policy,
                custom_rust_paths=updated_paths,
                custom_robrun_paths=settings.custom_robrun_paths,
                encrypt_backups=settings.encrypt_backups,
            )
        else:
            updated = type(settings)(
                backup_policy=settings.backup_policy,
                custom_rust_paths=settings.custom_rust_paths,
                custom_robrun_paths=updated_paths,
                encrypt_backups=settings.encrypt_backups,
            )
        save_settings(self.data_dir, updated)
        self._log("info", "Added custom %s installation folder.", group)
        return updated_paths

    def remove_custom_path(self, group: str, path: Path | str) -> tuple[Path, ...]:
        if group not in (GROUP_RUST, GROUP_ROBRUN):
            raise CleanerError("Custom folders are supported only for Rust and Robrun.")
        settings, _warnings = load_settings(self.data_dir)
        current = settings.custom_rust_paths if group == GROUP_RUST else settings.custom_robrun_paths
        key = os.path.normcase(os.path.abspath(str(Path(path).expanduser())))
        remaining = tuple(item for item in current if os.path.normcase(os.path.abspath(str(item))) != key)
        if len(remaining) == len(current):
            return current
        if group == GROUP_RUST:
            updated = type(settings)(
                backup_policy=settings.backup_policy,
                custom_rust_paths=remaining,
                custom_robrun_paths=settings.custom_robrun_paths,
                encrypt_backups=settings.encrypt_backups,
            )
        else:
            updated = type(settings)(
                backup_policy=settings.backup_policy,
                custom_rust_paths=settings.custom_rust_paths,
                custom_robrun_paths=remaining,
                encrypt_backups=settings.encrypt_backups,
            )
        save_settings(self.data_dir, updated)
        self._log("info", "Removed custom %s installation folder.", group)
        return remaining

    def update_backup_encryption(self, enabled: bool) -> None:
        """Save the optional backup-encryption setting for future cleaner backups."""
        if not isinstance(enabled, bool):
            raise CleanerError("Backup encryption must be on or off.")
        if enabled and not encryption_available():
            raise CleanerError(
                "Backup encryption needs Windows DPAPI and is not available on this system. "
                "Backups stay unencrypted."
            )
        settings, _warnings = load_settings(self.data_dir)
        updated = type(settings)(
            backup_policy=settings.backup_policy,
            custom_rust_paths=settings.custom_rust_paths,
            custom_robrun_paths=settings.custom_robrun_paths,
            encrypt_backups=enabled,
        )
        save_settings(self.data_dir, updated)
        self._log("info", "Cleaner backup encryption set to %s.", "on" if enabled else "off")

    def _backup_policy(self) -> BackupPolicy:
        settings, _warnings = load_settings(self.data_dir)
        return settings.backup_policy

    def _approved_roots(self, rules: list[CleanupRule]) -> set[str]:
        return {_norm(rule.root) for rule in rules}

    def _sandbox_session_candidate(self) -> CleanupCandidate | None:
        """Preview temporary profiles in the active or stale session (never saved profiles)."""
        profiles: list = []
        if self.sandbox_service is not None and getattr(self.sandbox_service, "environment_active", False):
            session = getattr(self.sandbox_service, "session", None)
            if session is not None:
                profiles = list(session.temporary_profiles)
        else:
            session_path = self.store.session_path
            try:
                if session_path.exists():
                    data = json.loads(session_path.read_text(encoding="utf-8"))
                    profiles = list(data.get("temporary_profiles", []))
            except (OSError, ValueError, TypeError):
                profiles = []
        if not profiles:
            return None
        size = 0
        for profile in profiles:
            try:
                value = profile.to_dict() if hasattr(profile, "to_dict") else profile
                size += len(json.dumps(value, ensure_ascii=False).encode("utf-8")) + 1
            except Exception:
                continue
        return CleanupCandidate(
            candidate_id="sandbox_session",
            group=GROUP_SANDBOX,
            rule_id="sandbox_session",
            title="Temporary sandbox profiles",
            category="sandbox_session",
            root=self.store.session_dir,
            files=(),
            file_count=len(profiles),
            size_bytes=size,
            kind="sandbox_session",
        )

    def _purge_sandbox_temp(self) -> int:
        if self.sandbox_service is not None and getattr(self.sandbox_service, "_started", False):
            return int(self.sandbox_service.purge_temporary_profiles())
        return int(self.store.clear_temporary())

    # ------------------------------------------------------------------ scanning
    def scan(self, *, cancel_event: threading.Event | None = None) -> ScanResult:
        """Scan only the allow-listed cleanup roots. Safe, read-only and cancellable."""
        with self._lock:
            _check_cancel(cancel_event)
            started_at = utc_now()
            started = time.perf_counter()
            warnings: list[str] = []
            if self._startup_warning:
                warnings.append(self._startup_warning)
            if self._startup_warnings:
                warnings.extend(self._startup_warnings)
                self._startup_warnings = []
            recovered = list(self._startup_recovered)
            self._startup_recovered = []
            new_recovered, recovery_warnings = self._recover_interrupted_locked()
            recovered.extend(new_recovered)
            warnings.extend(recovery_warnings)
            installations, rules = self._current_rules()
            warnings.extend(self._settings_warnings)
            candidates: list[CleanupCandidate] = []
            rules_scanned = 0
            truncated = False
            now = time.time()
            for rule in rules:
                _check_cancel(cancel_event)
                rules_scanned += 1
                if self.isolation_root is not None and not is_within_boundary(rule.root, self.isolation_root):
                    warnings.append(f"Skipped a cleanup location outside the isolated fixture boundary: {rule.root}")
                    continue
                if not self._safe_root_exists(rule.root):
                    continue
                rule_entries, rule_truncated, rule_warnings = self._scan_rule(rule, now, cancel_event)
                warnings.extend(rule_warnings)
                truncated = truncated or rule_truncated
                if not rule_entries:
                    continue
                rule_files = [relative for relative, _size in rule_entries]
                size = sum(entry_size for _relative, entry_size in rule_entries)
                digest = hashlib.sha256(f"{rule.group}|{rule.rule_id}|{_norm(rule.root)}".encode("utf-8")).hexdigest()[:12]
                candidates.append(
                    CleanupCandidate(
                        candidate_id=digest,
                        group=rule.group,
                        rule_id=rule.rule_id,
                        title=rule.title,
                        category=rule.category,
                        root=rule.root,
                        files=tuple(rule_files),
                        file_count=len(rule_files),
                        size_bytes=size,
                        kind="files",
                    )
                )
            _check_cancel(cancel_event)
            session_candidate = self._sandbox_session_candidate()
            if session_candidate is not None:
                candidates.append(session_candidate)
            duration_ms = (time.perf_counter() - started) * 1000.0
            result = ScanResult(
                started_at=started_at,
                duration_ms=duration_ms,
                installations=installations,
                candidates=tuple(candidates),
                warnings=tuple(warnings),
                recovered=tuple(recovered),
                rules_scanned=rules_scanned,
                truncated=truncated,
            )
            self._last_plan = result
            files, size = result.totals(list(result.candidates))
            self._log(
                "info",
                "Cleaner scan finished in %.1f ms: %d location(s), %d file(s), %s, %d warning(s), %d recovered operation(s).",
                duration_ms,
                len(candidates),
                files,
                format_bytes(size),
                len(warnings),
                len(recovered),
            )
            return result

    def _safe_root_exists(self, root: Path) -> bool:
        try:
            return root.is_dir() and not _is_link(root)
        except OSError:
            return False

    def _scan_rule(
        self, rule: CleanupRule, now: float, cancel_event: threading.Event | None = None
    ) -> tuple[list[tuple[str, int]], bool, list[str]]:
        root = rule.root
        entries_found: list[tuple[str, int]] = []
        warnings: list[str] = []
        truncated = False
        warned = 0
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            _check_cancel(cancel_event)
            folder, depth = stack.pop()
            try:
                iterator = os.scandir(folder)
            except OSError as exc:
                if warned < 5:
                    warnings.append(f"Could not read '{folder}': {exc.strerror or exc}")
                    warned += 1
                continue
            with iterator:
                for entry in iterator:
                    _check_cancel(cancel_event)
                    try:
                        if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                            continue
                        lower_name = entry.name.lower()
                        if entry.is_dir(follow_symlinks=False):
                            if rule.recursive and depth < rule.max_depth and lower_name not in _DENY_SEGMENTS:
                                stack.append((Path(entry.path), depth + 1))
                            continue
                        if not entry.is_file(follow_symlinks=False):
                            continue
                        try:
                            relative_path = Path(entry.path).relative_to(root)
                        except ValueError:
                            continue
                        if not _relative_allowed(rule, relative_path.as_posix()):
                            continue
                        try:
                            entry_stat = entry.stat(follow_symlinks=False)
                        except OSError:
                            continue
                        if rule.min_age_seconds > 0 and now - entry_stat.st_mtime < rule.min_age_seconds:
                            continue
                        entries_found.append((relative_path.as_posix(), entry_stat.st_size))
                        if len(entries_found) >= MAX_FILES_PER_RULE:
                            truncated = True
                            warnings.append(
                                f"Scan limit reached for '{rule.title}'. Clean this location, then scan again for more files."
                            )
                            stack.clear()
                            break
                    except OSError:
                        continue
        entries_found.sort(key=lambda item: item[0])
        return entries_found, truncated, warnings

    # ------------------------------------------------------------------ cleanup
    def clean(
        self,
        plan: ScanResult | None,
        groups: tuple[str, ...] | list[str] | set[str],
        *,
        progress: Callable[[str, int, int], None] | None = None,
        confirm_real_host: bool = False,
        cancel_event: threading.Event | None = None,
        passphrase: str | None = None,
    ) -> CleanupResult:
        """Clean selected groups from a preview plan. All file removals are backed up.

        Cancellation is transactional: when ``cancel_event`` is set before a file
        is moved, nothing changes; when it is set between moves, every file
        already moved is restored to its original location and the incomplete
        backup folder is removed. ``passphrase`` (optional) encrypts the new
        backup with portable AES-256-GCM instead of the DPAPI setting.
        """
        with self._lock:
            if plan is None:
                raise CleanerError("Run a scan before cleaning.")
            wanted = tuple(group for group in ALL_GROUPS if group in set(groups))
            if not wanted:
                raise CleanerError("Select at least one cleaning option.")
            if not self.isolated and not confirm_real_host:
                raise CleanerError(
                    "Cleaning real installations needs your explicit confirmation. "
                    "Review the preview, then confirm the cleanup in the confirmation dialog."
                )
            if not self.isolated and is_under_system_temp(self.transactions_dir):
                raise CleanerError(
                    "The cleaner backup folder is inside a temporary directory. "
                    "Temporary cleanup could delete the backups. "
                    "Use a permanent data folder before cleaning real installations."
                )
            _check_cancel(cancel_event, "Cleanup was cancelled before any file was changed. No files were moved.")
            settings, settings_warnings = load_settings(self.data_dir)
            self._settings_warnings = list(settings_warnings)
            encryption_mode = _clean_encryption_mode(passphrase, bool(settings.encrypt_backups))
            use_encryption = encryption_mode != "none"
            started_at = utc_now()
            started = time.perf_counter()
            errors: list[str] = []
            skipped: list[str] = []
            sandbox_temp_removed = 0
            _, rules = self._current_rules()
            approved = self._approved_roots(rules)
            approved_rules = {(rule.rule_id, _norm(rule.root)): rule for rule in rules}
            selected = plan.candidates_for(wanted)
            file_candidates = [candidate for candidate in selected if candidate.kind == "files"]

            if GROUP_SANDBOX in wanted:
                if progress is not None:
                    progress("sandbox", 0, 1)
                try:
                    sandbox_temp_removed = self._purge_sandbox_temp()
                except Exception as exc:
                    errors.append(f"Could not clean temporary sandbox profiles: {exc}")

            # Build the manifest before moving any file.
            items: list[dict] = []
            seen: set[str] = set()
            link_cache: dict[str, bool] = {}
            used_candidates = 0
            for candidate in file_candidates:
                rule = approved_rules.get((candidate.rule_id, _norm(candidate.root)))
                if rule is None:
                    errors.append(f"Skipped cleanup item outside approved locations: {candidate.title}")
                    continue
                if not self._safe_root_exists(rule.root):
                    skipped.append(f"Location is no longer available: {rule.root}")
                    continue
                added = False
                for relative in candidate.files:
                    if not _relative_allowed(rule, relative):
                        errors.append(f"Skipped unsafe path in {candidate.title}: {relative}")
                        continue
                    normalized_relative = PurePosixPath(relative).as_posix()
                    source = _safe_join(rule.root, normalized_relative)
                    if source is None or not _parent_dirs_safe(rule.root, source, link_cache):
                        errors.append(f"Skipped unsafe path in {candidate.title}: {relative}")
                        continue
                    key = _norm(source)
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        file_stat = os.stat(source, follow_symlinks=False)
                    except OSError:
                        skipped.append(str(source))
                        continue
                    if not stat.S_ISREG(file_stat.st_mode):
                        skipped.append(str(source))
                        continue
                    if rule.min_age_seconds > 0 and time.time() - file_stat.st_mtime < rule.min_age_seconds:
                        skipped.append(str(source))
                        continue
                    size = file_stat.st_size
                    # Flat backup layout: one index-prefixed file per item avoids
                    # creating thousands of per-file folders on large cleanups.
                    backup_rel = f"files/{len(items):05d}-{PurePosixPath(normalized_relative).name}"
                    items.append(
                        {
                            "root": str(rule.root),
                            "relative": normalized_relative,
                            "backup": backup_rel,
                            "size": size,
                            "group": candidate.group,
                            "rule_id": candidate.rule_id,
                            "title": candidate.title,
                        }
                    )
                    added = True
                if added:
                    used_candidates += 1

            removed_files = 0
            removed_bytes = 0
            backup_id: str | None = None
            total = len(items)
            if progress is not None:
                progress("cleaning", 0, total)
            if items:
                txn_now = datetime.now(timezone.utc)
                txn_id = txn_now.strftime("%Y%m%dT%H%M%S") + f"{txn_now.microsecond:06d}" + "-" + uuid.uuid4().hex[:8]
                txn = self.transactions_dir / txn_id
                manifest_path = txn / "manifest.json"
                manifest = {
                    "schema_version": 1,
                    "transaction_id": txn_id,
                    "created_at": utc_now(),
                    "state": "in_progress",
                    "groups": list(wanted),
                    "isolation_root": str(self.isolation_root) if self.isolation_root else None,
                    "encryption": encryption_mode,
                    "checksum_algorithm": "sha256",
                    "items": items,
                    "moved_files": 0,
                    "removed_bytes": 0,
                    "stored_bytes": 0,
                }
                try:
                    (txn / "files").mkdir(parents=True, exist_ok=True)
                    atomic_write_json(manifest_path, manifest)
                except Exception as exc:
                    shutil.rmtree(txn, ignore_errors=True)
                    raise CleanerError(f"Could not create the backup transaction: {exc}") from exc

                stored_items: list[dict] = []
                stored_bytes = 0
                try:
                    for index, item in enumerate(items):
                        if cancel_event is not None and cancel_event.is_set():
                            raise _CleanCancelled()
                        if progress is not None:
                            progress("cleaning", index, total)
                        root = Path(item["root"])
                        source = _safe_join(root, item["relative"])
                        if source is None or not _parent_dirs_safe(root, source, link_cache):
                            errors.append(f"Skipped unsafe path: {item['relative']}")
                            continue
                        try:
                            current_stat = os.stat(source, follow_symlinks=False)
                        except OSError as exc:
                            errors.append(f"Could not clean '{source.name}': {exc.strerror or exc}")
                            continue
                        if not stat.S_ISREG(current_stat.st_mode):
                            errors.append(f"Skipped unsafe path: {item['relative']}")
                            continue
                        # Record the size at move time. A log or cache file can
                        # grow between scan and clean; the backup must store the
                        # actual content size so restore and verify still match.
                        item["size"] = current_stat.st_size
                        destination = txn / Path(PurePosixPath(item["backup"]))
                        if not _is_within(destination, txn):
                            errors.append(f"Skipped unsafe backup path: {item['relative']}")
                            continue
                        temp_path = destination.with_name(destination.name + ".part")
                        try:
                            if use_encryption:
                                data = source.read_bytes()
                                digest = hashlib.sha256(data).hexdigest()
                                if encryption_mode == "passphrase":
                                    assert passphrase is not None
                                    protected = protect_bytes_with_passphrase(data, passphrase)
                                else:
                                    protected = protect_bytes(data)
                                with open(temp_path, "wb") as handle:
                                    handle.write(protected)
                                    handle.flush()
                                    os.fsync(handle.fileno())
                                os.replace(temp_path, destination)
                                try:
                                    source.unlink()
                                except OSError:
                                    try:
                                        destination.unlink()
                                    except OSError:
                                        pass
                                    raise
                                item["size"] = len(data)
                                item["sha256"] = digest
                                item["encrypted"] = True
                                item["backup_size"] = len(protected)
                                actual_size = len(data)
                                backup_size = len(protected)
                            else:
                                digest = _sha256_file(source)
                                try:
                                    # Same-volume move is atomic and fast.
                                    os.replace(source, destination)
                                except OSError as move_error:
                                    if getattr(move_error, "winerror", None) != 17 and move_error.errno != errno.EXDEV:
                                        raise
                                    # Different drive: copy to the backup, then remove the source.
                                    shutil.copy2(source, temp_path)
                                    os.replace(temp_path, destination)
                                    try:
                                        source.unlink()
                                    except OSError:
                                        try:
                                            destination.unlink()
                                        except OSError:
                                            pass
                                        raise
                                item["sha256"] = digest
                                item["encrypted"] = False
                                item["backup_size"] = destination.stat().st_size
                                actual_size = int(item["size"])
                                backup_size = item["backup_size"]
                            removed_files += 1
                            removed_bytes += actual_size
                            stored_bytes += backup_size
                            stored_items.append(item)
                            # Per-file journal: if this process dies during an
                            # encrypted cleanup, recovery can promote the moved
                            # files to a restorable backup without the key.
                            try:
                                entry = {
                                    key: item.get(key)
                                    for key in (
                                        "root",
                                        "relative",
                                        "backup",
                                        "size",
                                        "sha256",
                                        "encrypted",
                                        "backup_size",
                                        "group",
                                        "rule_id",
                                        "title",
                                    )
                                }
                                with open(txn / "journal.jsonl", "a", encoding="utf-8") as journal_handle:
                                    journal_handle.write(json.dumps(entry, separators=(",", ":")) + "\n")
                            except OSError:
                                pass
                        except (OSError, BackupCryptoError) as exc:
                            try:
                                temp_path.unlink()
                            except OSError:
                                pass
                            reason = getattr(exc, "strerror", None) or str(exc)
                            errors.append(f"Could not clean '{source.name}': {reason}")
                    manifest["state"] = "completed"
                    manifest["items"] = stored_items
                    manifest["moved_files"] = len(stored_items)
                    manifest["removed_bytes"] = removed_bytes
                    manifest["stored_bytes"] = stored_bytes
                    manifest["completed_at"] = utc_now()
                    atomic_write_json(manifest_path, manifest)
                    try:
                        (txn / "journal.jsonl").unlink()
                    except OSError:
                        pass
                    if removed_files > 0:
                        backup_id = txn_id
                    else:
                        shutil.rmtree(txn, ignore_errors=True)
                    pruned = self.prune_backups() if backup_id else 0
                    if pruned:
                        self._log("info", "Removed %d expired cleaner backup(s) after cleanup.", pruned)
                except _CleanCancelled:
                    # Cancellation between files is transactional: put every
                    # moved file back, then remove the empty transaction folder.
                    restored, _bytes, conflicts, restore_errors, _interrupted = self._restore_items(
                        txn, items, approved, in_progress=True, passphrase=passphrase
                    )
                    if not conflicts and not restore_errors:
                        shutil.rmtree(txn, ignore_errors=True)
                        self._log("info", "Cleanup cancelled; restored %d file(s).", restored)
                        raise CleanerCancelled(
                            f"Cleanup was cancelled. {restored} file(s) were restored to their original locations."
                        )
                    try:
                        manifest["state"] = "needs_attention"
                        manifest["recovery_errors"] = (restore_errors + conflicts)[:20]
                        atomic_write_json(manifest_path, manifest)
                    except Exception:
                        pass
                    self._log(
                        "error",
                        "Cleanup cancelled but %d conflict(s) and %d error(s) occurred during rollback.",
                        len(conflicts),
                        len(restore_errors),
                    )
                    raise CleanerCancelled(
                        f"Cleanup was cancelled. {restored} file(s) were restored, "
                        f"but {len(conflicts)} conflict(s) and {len(restore_errors)} error(s) occurred. "
                        "The backup was kept; resolve the conflicts and restore it from Backups."
                    )
                except Exception as exc:
                    # Unexpected failure: roll back now. If this process dies,
                    # the in_progress manifest is rolled back on next start.
                    restored, _bytes, conflicts, restore_errors, _interrupted = self._restore_items(
                        txn, items, approved, in_progress=True, passphrase=passphrase
                    )
                    if not conflicts and not restore_errors:
                        shutil.rmtree(txn, ignore_errors=True)
                    else:
                        try:
                            manifest["state"] = "needs_attention"
                            manifest["recovery_errors"] = (restore_errors + conflicts)[:20]
                            atomic_write_json(manifest_path, manifest)
                        except Exception:
                            pass
                    self._log("error", "Cleaner stopped unexpectedly; restored %d file(s): %s", restored, exc)
                    raise CleanerError(
                        f"Cleanup stopped unexpectedly. {restored} file(s) were restored to their original locations. {exc}"
                    ) from exc

            if progress is not None:
                progress("done", total, total)
            duration_ms = (time.perf_counter() - started) * 1000.0
            result = CleanupResult(
                started_at=started_at,
                duration_ms=duration_ms,
                groups=wanted,
                candidate_count=used_candidates + (1 if sandbox_temp_removed > 0 else 0),
                file_count=removed_files,
                removed_bytes=removed_bytes,
                backup_id=backup_id,
                sandbox_temp_removed=sandbox_temp_removed,
                skipped=tuple(skipped),
                errors=tuple(errors),
            )
            self._last_result = result
            self._log(
                "info",
                "Cleaner finished in %.1f ms: %d file(s), %s, %d sandbox profile(s), %d error(s), backup=%s.",
                duration_ms,
                removed_files,
                format_bytes(removed_bytes),
                sandbox_temp_removed,
                len(errors),
                backup_id or "none",
            )
            return result

    # ------------------------------------------------------------------ backups and recovery
    def _load_manifest(self, txn: Path) -> dict | None:
        try:
            data = json.loads((txn / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            return None
        if not isinstance(data, dict) or data.get("schema_version") != 1:
            return None
        if data.get("transaction_id") != txn.name:
            return None
        items = data.get("items")
        if not isinstance(items, list):
            return None
        cleaned: list[dict] = []
        for item in items:
            if not isinstance(item, dict):
                return None
            root = item.get("root")
            relative = item.get("relative")
            backup = item.get("backup")
            if not isinstance(root, str) or not isinstance(relative, str) or not isinstance(backup, str):
                return None
            try:
                backup_rel = PurePosixPath(backup)
            except (TypeError, ValueError):
                return None
            if (
                backup_rel.is_absolute()
                or len(backup_rel.parts) < 2
                or backup_rel.parts[0] != "files"
                or any(part in ("", ".", "..") for part in backup_rel.parts)
            ):
                return None
            try:
                size = max(0, int(item.get("size", 0) or 0))
                backup_size = max(0, int(item.get("backup_size", 0) or 0))
            except (TypeError, ValueError):
                return None
            raw_sha = item.get("sha256")
            sha256: str | None = None
            if isinstance(raw_sha, str) and len(raw_sha) == 64:
                try:
                    int(raw_sha, 16)
                except ValueError:
                    sha256 = None
                else:
                    sha256 = raw_sha.lower()
            raw_encrypted = item.get("encrypted", False)
            encrypted = raw_encrypted if isinstance(raw_encrypted, bool) else False
            cleaned.append(
                {
                    "root": root,
                    "relative": relative,
                    "backup": backup,
                    "size": size,
                    "backup_size": backup_size,
                    "sha256": sha256,
                    "encrypted": encrypted,
                    "group": str(item.get("group", "")),
                    "rule_id": str(item.get("rule_id", "")),
                    "title": str(item.get("title", "")),
                }
            )
        data["items"] = cleaned
        return data

    def _backup_outside_boundary(self, manifest: dict) -> bool:
        """Fail-closed ownership check for a transaction manifest."""
        recorded = manifest.get("isolation_root")
        if self.isolation_root is None:
            # A real-mode cleaner never adopts a backup created by a fixture run.
            return recorded is not None
        if not isinstance(recorded, str) or not recorded:
            # Legacy backup without an ownership field: all roots must still be
            # inside the current fixture boundary (never a real installation).
            pass
        elif not is_boundary_root(recorded, self.isolation_root):
            return True
        items = manifest.get("items", [])
        if not isinstance(items, list):
            return True
        for item in items:
            if not isinstance(item, dict):
                return True
            root = item.get("root")
            if not isinstance(root, str) or not (
                is_boundary_root(root, self.isolation_root) or is_within_boundary(root, self.isolation_root)
            ):
                return True
        return False

    def _restore_items(
        self,
        txn: Path,
        items: list[dict],
        approved: set[str],
        *,
        in_progress: bool = False,
        passphrase: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> tuple[int, int, list[str], list[str], bool]:
        restored = 0
        restored_bytes = 0
        conflicts: list[str] = []
        errors: list[str] = []
        cancelled = False
        link_cache: dict[str, bool] = {}
        ensured_dirs: set[str] = set()
        for item in items:
            if cancel_event is not None and cancel_event.is_set():
                # Stop between files only: every finished file is consistent and
                # the backup keeps all files that were not restored yet.
                cancelled = True
                break
            root = Path(item["root"])
            if _norm(root) not in approved:
                errors.append(f"Skipped restore outside approved locations: {root}")
                continue
            source = _safe_join(Path(item["root"]), item["relative"])
            backup = _safe_join(txn, item["backup"])
            if source is None or backup is None or not _is_within(backup, txn):
                errors.append(f"Skipped unsafe backup entry: {item.get('relative', '?')}")
                continue
            try:
                backup_stat = os.stat(backup, follow_symlinks=False)
            except OSError:
                if in_progress:
                    # An interrupted cleanup lists files it never moved: no backup
                    # exists for them and the original file is still in place.
                    if source is not None and not os.path.lexists(source):
                        errors.append(
                            f"Interrupted recovery could not find the original or backup for '{item.get('relative', '?')}'."
                        )
                    continue
                errors.append(
                    f"Backup file for '{item.get('relative', '?')}' is missing; it was not restored and the backup was kept."
                )
                continue
            if not stat.S_ISREG(backup_stat.st_mode):
                errors.append(
                    f"Backup file for '{item.get('relative', '?')}' is not a regular file; it was not restored and the backup was kept."
                )
                continue
            expected_size = int(item.get("size", 0) or 0)
            expected_sha = item.get("sha256")
            if not isinstance(expected_sha, str) or len(expected_sha) != 64:
                expected_sha = None
            marked_encrypted = bool(item.get("encrypted", False))
            plaintext: bytes | None = None
            try:
                # Read the file once: detect encryption and, for plain backups,
                # hash the same open handle without a second file open.
                with open(backup, "rb") as handle:
                    head = handle.read(max(len(ENCRYPTED_MAGIC), len(PASSPHRASE_MAGIC)))
                    dpapi_encrypted = is_encrypted(head)
                    passphrase_encrypted = is_passphrase_encrypted(head)
                    encrypted = dpapi_encrypted or passphrase_encrypted
                    if marked_encrypted and not encrypted:
                        errors.append(
                            f"Backup file for '{item['relative']}' is marked encrypted but is not an encrypted backup. "
                            "It was not restored and the backup was kept."
                        )
                        continue
                    if encrypted:
                        raw = head + handle.read()
                        try:
                            if passphrase_encrypted:
                                if not passphrase:
                                    errors.append(
                                        f"Backup file for '{item['relative']}' is encrypted with a passphrase. "
                                        "Enter the passphrase to restore it. The backup was kept."
                                    )
                                    continue
                                plaintext = unprotect_bytes_with_passphrase(raw, passphrase)
                            else:
                                plaintext = unprotect_bytes(raw)
                        except BackupCryptoError as exc:
                            errors.append(
                                f"Could not decrypt backup file for '{item['relative']}': {exc} "
                                "The backup was kept."
                            )
                            continue
                        # An interrupted in-progress manifest has no checksum yet
                        # and may hold a stale pre-move size (for example a log
                        # that grew). Rollback trusts the backed-up plaintext.
                        if expected_sha is None:
                            # Promoted legacy backups and interrupted encrypted
                            # cleanups have no stored checksum yet: trust the
                            # decrypted plaintext length instead.
                            expected_size = len(plaintext)
                        if len(plaintext) != expected_size:
                            errors.append(
                                f"Backup file size mismatch for '{item['relative']}'; it was not restored."
                            )
                            continue
                        if (
                            expected_sha is not None
                            and hashlib.sha256(plaintext).hexdigest().lower() != expected_sha.lower()
                        ):
                            errors.append(
                                f"SHA-256 integrity check failed for '{item['relative']}'; it was not restored. "
                                "The damaged backup was kept for inspection."
                            )
                            continue
                    else:
                        if in_progress and expected_sha is None:
                            expected_size = backup_stat.st_size
                        if backup_stat.st_size != expected_size:
                            errors.append(
                                f"Backup file size mismatch for '{item['relative']}'; it was not restored."
                            )
                            continue
                        if expected_sha is not None:
                            handle.seek(0)
                            actual_sha = hashlib.file_digest(handle, "sha256").hexdigest()
                            if actual_sha.lower() != expected_sha.lower():
                                errors.append(
                                    f"SHA-256 integrity check failed for '{item['relative']}'; it was not restored. "
                                    "The damaged backup was kept for inspection."
                                )
                                continue
            except OSError as exc:
                errors.append(
                    f"Could not read backup file for '{item['relative']}': {exc.strerror or exc}. "
                    "It was not restored and the backup was kept."
                )
                continue
            if not _parent_dirs_safe(root, source, link_cache):
                errors.append(f"Skipped restore through a linked folder: {source}")
                continue
            if os.path.lexists(source):
                conflicts.append(str(source))
                continue
            temp_path = source.with_name(source.name + ".restore-part")
            try:
                parent_key = _norm(source.parent)
                if parent_key not in ensured_dirs:
                    source.parent.mkdir(parents=True, exist_ok=True)
                    ensured_dirs.add(parent_key)
                if encrypted:
                    assert plaintext is not None
                    with open(temp_path, "wb") as handle:
                        handle.write(plaintext)
                        handle.flush()
                        os.fsync(handle.fileno())
                    os.replace(temp_path, source)
                    try:
                        backup.unlink()
                    except OSError as exc:
                        self._log(
                            "warning",
                            "Restored '%s' but could not remove its encrypted backup copy: %s",
                            item["relative"],
                            exc,
                        )
                    size = len(plaintext)
                else:
                    size = backup_stat.st_size
                    try:
                        # Same-volume move is atomic and removes the backup copy.
                        os.replace(backup, source)
                    except OSError as move_error:
                        if getattr(move_error, "winerror", None) != 17 and move_error.errno != errno.EXDEV:
                            raise
                        shutil.copy2(backup, temp_path)
                        os.replace(temp_path, source)
                        backup.unlink()
                restored += 1
                restored_bytes += size
            except OSError as exc:
                try:
                    temp_path.unlink()
                except OSError:
                    pass
                errors.append(f"Could not restore '{source.name}': {exc.strerror or exc}")
        return restored, restored_bytes, conflicts, errors, cancelled

    def _remove_restore_parts(self, items: list[dict], approved: set[str]) -> None:
        """Remove our own leftover '*.restore-part' temp files after a crash."""
        for item in items:
            root = Path(str(item.get("root", "")))
            if _norm(root) not in approved:
                continue
            source = _safe_join(root, str(item.get("relative", "")))
            if source is None:
                continue
            part = source.with_name(source.name + ".restore-part")
            try:
                part_stat = os.stat(part, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(part_stat.st_mode) and _is_within(part, root):
                try:
                    part.unlink()
                except OSError:
                    pass

    def _recover_restoring_locked(
        self, txn: Path, manifest: dict, manifest_path: Path, approved: set[str]
    ) -> tuple[list[str], list[str]]:
        """Finish bookkeeping for a restore that was interrupted mid-way.

        A file whose backup is gone and whose original path exists again was
        already restored. Files whose backup is still present stay in the
        backup as completed items for the next restore.
        """
        messages: list[str] = []
        warnings: list[str] = []
        items = manifest.get("items", [])
        self._remove_restore_parts(items, approved)
        remaining: list[dict] = []
        already_restored = 0
        problems: list[str] = []
        for item in items:
            root = Path(str(item.get("root", "")))
            source = _safe_join(root, str(item.get("relative", "")))
            backup = _safe_join(txn, str(item.get("backup", "")))
            if _norm(root) not in approved or source is None or backup is None or not _is_within(backup, txn):
                problems.append(f"Interrupted restore has an unsafe entry: {item.get('relative', '?')}")
                continue
            try:
                backup_present = backup.is_file() and not _is_link(backup)
            except OSError:
                backup_present = False
            if backup_present:
                remaining.append(item)
            elif os.path.lexists(source):
                already_restored += 1
            else:
                problems.append(
                    f"Interrupted restore could not find the backup or the restored file for '{item.get('relative', '?')}'."
                )
        if problems:
            manifest["state"] = "needs_attention"
            manifest["recovery_errors"] = problems[:20]
            manifest["recovered_at"] = utc_now()
            try:
                atomic_write_json(manifest_path, manifest)
            except Exception:
                pass
            warnings.append(
                f"Interrupted restore '{txn.name}' needs attention: {already_restored} file(s) were restored, "
                f"{len(problems)} problem(s). The backup was kept."
            )
            return messages, warnings
        if remaining:
            stored_remaining = 0
            for item in remaining:
                backup = _safe_join(txn, str(item.get("backup", "")))
                if backup is not None:
                    try:
                        stored_remaining += backup.stat().st_size
                    except OSError:
                        pass
            manifest["state"] = "completed"
            manifest["items"] = remaining
            manifest["moved_files"] = len(remaining)
            manifest["removed_bytes"] = sum(int(item.get("size", 0) or 0) for item in remaining)
            manifest["stored_bytes"] = stored_remaining
            manifest.pop("restore_started_at", None)
            try:
                atomic_write_json(manifest_path, manifest)
            except Exception as exc:
                warnings.append(f"Recovered interrupted restore '{txn.name}' but could not update its record: {exc}")
                return messages, warnings
            messages.append(
                f"Recovered an interrupted restore ({txn.name}): {already_restored} file(s) were already restored, "
                f"{len(remaining)} file(s) remain in the backup."
            )
            return messages, warnings
        try:
            shutil.rmtree(txn)
        except OSError:
            manifest["state"] = "restored"
            manifest["moved_files"] = 0
            manifest["removed_bytes"] = 0
            manifest["stored_bytes"] = 0
            manifest["restored_at"] = utc_now()
            try:
                atomic_write_json(manifest_path, manifest)
            except Exception:
                pass
            warnings.append(f"Recovered '{txn.name}', but its empty backup folder could not be removed.")
        messages.append(
            f"Recovered an interrupted restore ({txn.name}): {already_restored} file(s) were already restored. "
            "The finished backup was removed."
        )
        return messages, warnings

    def _recover_interrupted_locked(self) -> tuple[list[str], list[str]]:
        """Roll back interrupted cleanups and finish interrupted restore records."""
        messages: list[str] = []
        warnings: list[str] = []
        if not self.transactions_dir.is_dir():
            return messages, warnings
        try:
            entries = sorted(self.transactions_dir.iterdir())
        except OSError as exc:
            return messages, [f"Could not read cleaner transactions: {exc}"]
        approved = self._approved_roots(self._current_rules()[1])
        for txn in entries:
            if not txn.is_dir() or _is_link(txn):
                continue
            manifest_path = txn / "manifest.json"
            if not manifest_path.exists():
                warnings.append(f"Leftover cleaner transaction '{txn.name}' has no manifest. It was not changed.")
                continue
            manifest = self._load_manifest(txn)
            if manifest is None:
                warnings.append(f"Cleaner transaction '{txn.name}' has an unreadable manifest. It was not changed.")
                continue
            if self._backup_outside_boundary(manifest):
                warnings.append(
                    f"Cleaner transaction '{txn.name}' belongs to another environment or contains paths outside the allowed boundary. It was not changed."
                )
                continue
            state = manifest.get("state")
            if state == "needs_attention":
                warnings.append(
                    f"Cleaner transaction '{txn.name}' needs attention. The backup was kept; resolve the conflict or remove the folder manually."
                )
                continue
            if state == "restoring":
                restore_messages, restore_warnings = self._recover_restoring_locked(
                    txn, manifest, manifest_path, approved
                )
                messages.extend(restore_messages)
                warnings.extend(restore_warnings)
                continue
            if state != "in_progress":
                continue
            if manifest.get("encryption") == "passphrase":
                # No passphrase is stored, so the moved files cannot be rolled
                # back automatically. Promote the moved files to a completed
                # backup that the user can restore with the passphrase.
                promoted_messages, promoted_warnings = self._promote_interrupted_passphrase_locked(
                    txn, manifest, manifest_path, approved
                )
                messages.extend(promoted_messages)
                warnings.extend(promoted_warnings)
                continue
            self._remove_restore_parts(manifest["items"], approved)
            restored, _bytes, conflicts, errors, _interrupted = self._restore_items(
                txn, manifest["items"], approved, in_progress=True
            )
            if not conflicts and not errors:
                removed = True
                try:
                    shutil.rmtree(txn)
                except OSError:
                    removed = False
                if restored:
                    messages.append(
                        f"Recovered an interrupted cleanup ({txn.name}): restored {restored} file(s)."
                    )
                if not removed:
                    warnings.append(f"Recovered '{txn.name}', but its empty backup folder could not be removed.")
            else:
                manifest["state"] = "needs_attention"
                manifest["recovery_errors"] = (errors + conflicts)[:20]
                manifest["recovered_at"] = utc_now()
                try:
                    atomic_write_json(manifest_path, manifest)
                except Exception:
                    pass
                warnings.append(
                    f"Interrupted cleanup '{txn.name}' needs attention: {restored} file(s) restored, "
                    f"{len(conflicts)} existing destination(s), {len(errors)} error(s). The backup was kept."
                )
        return messages, warnings

    def _promote_interrupted_passphrase_locked(
        self, txn: Path, manifest: dict, manifest_path: Path, approved: set[str]
    ) -> tuple[list[str], list[str]]:
        """Keep files moved by an interrupted passphrase cleanup as a backup.

        The passphrase is not stored, so an automatic rollback is impossible.
        The per-file journal gives each moved file its checksum and size. The
        transaction becomes a completed backup that can be restored with the
        passphrase. Files that were never moved stay in place and are left out.
        """
        messages: list[str] = []
        warnings: list[str] = []
        journal: dict[str, dict] = {}
        journal_path = txn / "journal.jsonl"
        if journal_path.is_file() and not _is_link(journal_path):
            try:
                lines = journal_path.read_text(encoding="utf-8", errors="replace").splitlines()
            except OSError:
                lines = []
            for line in lines:
                try:
                    entry = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if isinstance(entry, dict) and isinstance(entry.get("backup"), str):
                    journal[entry["backup"]] = entry
        promoted: list[dict] = []
        problems: list[str] = []
        items = manifest.get("items", [])
        if not isinstance(items, list):
            items = []
        for item in items:
            if not isinstance(item, dict):
                continue
            root = Path(str(item.get("root", "")))
            relative = str(item.get("relative", ""))
            backup_rel = item.get("backup")
            source = _safe_join(root, relative)
            backup = _safe_join(txn, str(backup_rel)) if isinstance(backup_rel, str) else None
            if _norm(root) not in approved or source is None or backup is None or not _is_within(backup, txn):
                problems.append(f"Interrupted cleanup has an unsafe entry: {relative or '?'}")
                continue
            try:
                present = backup.is_file() and not _is_link(backup)
            except OSError:
                present = False
            if not present:
                # This file was never moved; its original is still in place.
                continue
            merged = dict(item)
            entry = journal.get(str(backup_rel))
            if entry is not None:
                for key in ("size", "backup_size"):
                    value = entry.get(key)
                    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                        merged[key] = value
                for key in ("group", "rule_id", "title"):
                    value = entry.get(key)
                    if isinstance(value, str):
                        merged[key] = value
                sha = entry.get("sha256")
                if isinstance(sha, str) and len(sha) == 64:
                    merged["sha256"] = sha
            sha = merged.get("sha256")
            if not isinstance(sha, str) or len(sha) != 64:
                merged.pop("sha256", None)
            size = merged.get("size")
            if not isinstance(size, int) or isinstance(size, bool) or size < 0:
                merged.pop("size", None)
            merged["encrypted"] = True
            try:
                merged["backup_size"] = backup.stat().st_size
            except OSError:
                merged.pop("backup_size", None)
            promoted.append(merged)
        if problems:
            manifest["state"] = "needs_attention"
            manifest["recovery_errors"] = problems[:20]
            manifest["recovered_at"] = utc_now()
            try:
                atomic_write_json(manifest_path, manifest)
            except Exception:
                pass
            warnings.append(
                f"Interrupted passphrase-encrypted cleanup '{txn.name}' needs attention: "
                f"{len(problems)} problem(s). The backup was kept."
            )
            return messages, warnings
        if not promoted:
            try:
                shutil.rmtree(txn)
            except OSError:
                warnings.append(
                    f"Interrupted cleanup '{txn.name}' moved no files, but its empty folder could not be removed."
                )
            else:
                messages.append(
                    f"Recovered an interrupted cleanup ({txn.name}): no files had moved and the empty transaction was removed."
                )
            return messages, warnings
        def _safe_count(item: dict, key: str) -> int:
            value = item.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                return value
            return 0

        manifest["state"] = "completed"
        manifest["items"] = promoted
        manifest["moved_files"] = len(promoted)
        manifest["removed_bytes"] = sum(_safe_count(item, "size") for item in promoted)
        manifest["stored_bytes"] = sum(_safe_count(item, "backup_size") for item in promoted)
        manifest["completed_at"] = utc_now()
        manifest["recovered_after_interrupt"] = True
        try:
            atomic_write_json(manifest_path, manifest)
        except Exception as exc:
            warnings.append(
                f"Recovered interrupted cleanup '{txn.name}' but could not update its record: {exc}"
            )
            return messages, warnings
        try:
            journal_path.unlink()
        except OSError:
            pass
        messages.append(
            f"Recovered an interrupted passphrase-encrypted cleanup ({txn.name}): "
            f"{len(promoted)} file(s) are kept in a restorable backup. "
            "Enter the backup passphrase to restore them."
        )
        return messages, warnings

    def recover_interrupted(self) -> tuple[str, ...]:
        with self._lock:
            messages, warnings = self._recover_interrupted_locked()
            for warning in warnings:
                self._log("warning", "%s", warning)
            return tuple(messages + warnings)

    def list_backups(self) -> list[BackupRecord]:
        with self._lock:
            records: list[BackupRecord] = []
            if not self.transactions_dir.is_dir():
                return records
            try:
                entries = sorted(self.transactions_dir.iterdir())
            except OSError:
                return records
            for txn in entries:
                if not txn.is_dir() or _is_link(txn):
                    continue
                manifest = self._load_manifest(txn)
                if manifest is None or manifest.get("state") != "completed":
                    continue
                if int(manifest.get("moved_files", 0) or 0) <= 0:
                    continue
                if self._backup_outside_boundary(manifest):
                    continue
                groups = manifest.get("groups", [])
                items = manifest.get("items", [])
                locations: list[str] = []
                for item in items:
                    root = str(item.get("root", ""))
                    if root and root not in locations:
                        locations.append(root)
                all_checksummed = bool(items) and all(bool(item.get("sha256")) for item in items)
                raw_mode = manifest.get("encryption")
                if raw_mode == "passphrase":
                    encryption_mode = "passphrase"
                elif raw_mode == "dpapi" or any(bool(item.get("encrypted")) for item in items):
                    encryption_mode = "dpapi"
                else:
                    encryption_mode = "none"
                encrypted = encryption_mode != "none"
                records.append(
                    BackupRecord(
                        backup_id=str(manifest.get("transaction_id", txn.name)),
                        created_at=str(manifest.get("created_at", "")),
                        groups=tuple(str(group) for group in groups) if isinstance(groups, list) else (),
                        file_count=int(manifest.get("moved_files", 0) or 0),
                        size_bytes=int(manifest.get("removed_bytes", 0) or 0),
                        state=str(manifest.get("state", "completed")),
                        path=txn,
                        stored_bytes=int(manifest.get("stored_bytes", 0) or 0),
                        verified=all_checksummed,
                        encrypted=encrypted,
                        locations=tuple(locations),
                        encryption=encryption_mode,
                    )
                )
            records.sort(key=lambda item: (item.created_at, item.backup_id), reverse=True)
            return records

    def prune_backups(self, policy: BackupPolicy | None = None) -> int:
        """Apply backup retention to completed cleaner transactions.

        In-progress and needs-attention transactions are never removed. The
        newest completed backup is always kept. Returns the count removed.
        """
        with self._lock:
            active = policy or self._backup_policy()
            if not self.transactions_dir.is_dir():
                return 0
            try:
                entries = sorted(self.transactions_dir.iterdir())
            except OSError:
                return 0
            candidates: list[tuple[str, str, Path, float, int]] = []
            now = datetime.now(timezone.utc)
            for txn in entries:
                if not txn.is_dir() or _is_link(txn):
                    continue
                manifest = self._load_manifest(txn)
                if manifest is None:
                    continue
                if self._backup_outside_boundary(manifest):
                    continue
                state = manifest.get("state")
                if state == "restored":
                    try:
                        shutil.rmtree(txn)
                    except OSError as exc:
                        self._log("warning", "Could not remove restored cleaner backup %s: %s", txn.name, exc)
                    continue
                if state != "completed":
                    continue
                created_at = str(manifest.get("created_at", ""))
                try:
                    age_days = (now - parse_utc(created_at)).total_seconds() / 86400.0
                except (TypeError, ValueError):
                    age_days = 0.0
                # Retention counts actual backup storage (stored bytes, which
                # includes encryption overhead), falling back to content bytes
                # for legacy manifests without stored_bytes.
                size = int(manifest.get("stored_bytes", 0) or 0) or int(manifest.get("removed_bytes", 0) or 0)
                candidates.append((created_at, txn.name, txn, age_days, size))
            if active.max_age_days <= 0 and active.max_backups <= 0 and active.max_total_bytes <= 0:
                return 0
            candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
            kept_count = 0
            kept_bytes = 0
            removed = 0
            for index, (_created, _name, txn, age_days, size) in enumerate(candidates):
                should_remove = False
                if index > 0:
                    if active.max_age_days > 0 and age_days > active.max_age_days:
                        should_remove = True
                    if not should_remove and active.max_backups > 0 and kept_count >= active.max_backups:
                        should_remove = True
                    if (
                        not should_remove
                        and active.max_total_bytes > 0
                        and kept_bytes + size > active.max_total_bytes
                    ):
                        should_remove = True
                if should_remove:
                    try:
                        shutil.rmtree(txn)
                        removed += 1
                    except OSError as exc:
                        self._log("warning", "Could not remove expired cleaner backup %s: %s", txn.name, exc)
                    continue
                kept_count += 1
                kept_bytes += size
            return removed

    def _restore_preflight_error(
        self, txn: Path, items: list[dict], passphrase: str | None
    ) -> str | None:
        """Check the key for the first encrypted backup file before any restore step.

        A wrong passphrase or a foreign DPAPI backup then fails once with a clear
        message. The manifest is not touched and no restore checkpoint is written.
        """
        for item in items:
            if not isinstance(item, dict):
                continue
            relative = item.get("backup")
            if not isinstance(relative, str) or not relative:
                continue
            backup = _safe_join(txn, relative)
            if backup is None or not backup.is_file():
                continue
            try:
                with open(backup, "rb") as handle:
                    head = handle.read(max(len(ENCRYPTED_MAGIC), len(PASSPHRASE_MAGIC)))
                    passphrase_encrypted = is_passphrase_encrypted(head)
                    dpapi_encrypted = is_encrypted(head)
                    if not (passphrase_encrypted or dpapi_encrypted):
                        continue
                    raw = head + handle.read()
                if passphrase_encrypted:
                    if not passphrase:
                        return "This backup needs its passphrase."
                    try:
                        unprotect_bytes_with_passphrase(raw, passphrase)
                    except BackupCryptoError:
                        return "The backup passphrase is incorrect, or the backup is damaged."
                else:
                    try:
                        unprotect_bytes(raw)
                    except BackupCryptoError:
                        return (
                            "This backup cannot be decrypted for the current Windows user on this computer, "
                            "or the backup is damaged."
                        )
                return None
            except OSError as exc:
                return f"The backup file could not be read: {exc}"
        return None

    def restore_backup(
        self,
        backup_id: str | None = None,
        *,
        cancel_event: threading.Event | None = None,
        passphrase: str | None = None,
    ) -> RestoreResult:
        """Restore a completed backup. Existing files are never overwritten.

        A restore checkpoint (``state: restoring``) is written before the first
        file. Cancellation stops between files: restored files stay restored and
        removed from the backup, and the remaining files stay in the backup.
        Passphrase-encrypted backups need ``passphrase``.
        """
        with self._lock:
            records = self.list_backups()
            if not records:
                raise CleanerError("No cleaner backup is available to restore.")
            selected = records[0]
            if backup_id is not None:
                match = next((record for record in records if record.backup_id == backup_id), None)
                if match is None:
                    raise CleanerError("The selected cleaner backup was not found.")
                selected = match
            txn = selected.path
            manifest = self._load_manifest(txn)
            if manifest is None or manifest.get("state") != "completed":
                raise CleanerError("The selected cleaner backup is incomplete or unreadable.")
            if self._backup_outside_boundary(manifest):
                raise CleanerError(
                    "This backup belongs to another isolated environment or contains paths outside the allowed fixture boundary. "
                    "It was not restored and was not changed."
                )
            approved = self._approved_roots(self._current_rules()[1])
            items = manifest["items"]
            missing_backups: set[int] = set()
            for index, item in enumerate(items):
                backup = _safe_join(txn, item["backup"])
                if backup is None or not backup.is_file():
                    missing_backups.add(index)
            preflight_error = self._restore_preflight_error(txn, items, passphrase)
            if preflight_error is not None:
                message = (
                    f"No files were restored. {preflight_error} "
                    "The backup was kept and was not changed."
                )
                result = RestoreResult(
                    backup_id=selected.backup_id,
                    restored_files=0,
                    restored_bytes=0,
                    remaining_files=len(items),
                    conflicts=(),
                    errors=(preflight_error,),
                    message=message,
                    cancelled=False,
                )
                self._last_restore = result
                self._log("warning", "Cleaner restore %s: %s", selected.backup_id, message)
                return result
            # Crash checkpoint: if the process stops during the restore, the
            # next start reconciles which files were restored and which remain.
            manifest["state"] = "restoring"
            manifest["restore_started_at"] = utc_now()
            try:
                atomic_write_json(txn / "manifest.json", manifest)
            except Exception as exc:
                raise CleanerError(
                    f"Could not write the restore checkpoint, so no files were restored: {exc}"
                ) from exc
            restored, restored_bytes, conflicts, errors, cancelled = self._restore_items(
                txn, items, approved, cancel_event=cancel_event, passphrase=passphrase
            )
            remaining: list[dict] = []
            stored_remaining = 0
            for index, item in enumerate(items):
                backup = _safe_join(txn, item["backup"])
                if index in missing_backups or (backup is not None and backup.is_file()):
                    remaining.append(item)
                    if backup is not None and backup.is_file():
                        try:
                            stored_remaining += backup.stat().st_size
                        except OSError:
                            pass
            cancelled = bool(cancelled and remaining)
            manifest.pop("restore_started_at", None)
            if remaining:
                manifest["state"] = "completed"
                manifest["items"] = remaining
                manifest["moved_files"] = len(remaining)
                manifest["removed_bytes"] = sum(int(item.get("size", 0) or 0) for item in remaining)
                manifest["stored_bytes"] = stored_remaining
            elif errors:
                # Never mark a backup restored or delete its folder when files
                # were missing, damaged or could not be read/written.
                manifest["state"] = "needs_attention"
                manifest["moved_files"] = 0
                manifest["removed_bytes"] = 0
                manifest["stored_bytes"] = 0
                manifest["recovery_errors"] = (errors + conflicts)[:20]
            else:
                manifest["state"] = "restored"
                manifest["moved_files"] = 0
                manifest["removed_bytes"] = 0
                manifest["stored_bytes"] = 0
                manifest["restored_at"] = utc_now()
            try:
                atomic_write_json(txn / "manifest.json", manifest)
            except Exception as exc:
                errors.append(f"Could not update the backup record: {exc}")
            if not remaining and not errors and manifest.get("state") == "restored":
                # A fully restored backup has no remaining value; remove its folder
                # so cleaner backups do not accumulate indefinitely.
                shutil.rmtree(txn, ignore_errors=True)
            if restored and not conflicts and not errors:
                message = f"Restored {restored} file(s) ({format_bytes(restored_bytes)})."
            elif restored:
                message = (
                    f"Restored {restored} file(s) ({format_bytes(restored_bytes)}). "
                    f"{len(conflicts)} original path(s) already exist and were not overwritten; "
                    f"{len(errors)} error(s)."
                )
            elif conflicts:
                message = (
                    f"No files were restored. {len(conflicts)} original path(s) already exist and were not overwritten. "
                    "The backup was kept."
                )
            elif errors:
                message = (
                    f"No files were restored. {len(errors)} error(s) occurred. The backup was kept. "
                    "Check Diagnostics for details, then try again or choose another backup."
                )
            else:
                message = "The backup contained no remaining files."
            if remaining and not conflicts and not errors:
                message += f" {len(remaining)} file(s) remain in the backup."
            if cancelled:
                message = (
                    f"Restore cancelled. Restored {restored} file(s) ({format_bytes(restored_bytes)}). "
                    f"{len(remaining)} file(s) remain in the backup."
                )
            result = RestoreResult(
                backup_id=selected.backup_id,
                restored_files=restored,
                restored_bytes=restored_bytes,
                remaining_files=len(remaining),
                conflicts=tuple(conflicts),
                errors=tuple(errors),
                message=message,
                cancelled=cancelled,
            )
            self._last_restore = result
            self._log("info", "Cleaner restore %s: %s", selected.backup_id, message)
            if not remaining and not errors:
                pruned = self.prune_backups()
                if pruned:
                    self._log("info", "Removed %d expired cleaner backup(s) after restore.", pruned)
            return result

    def verify_backups(
        self,
        *,
        cancel_event: threading.Event | None = None,
        passphrase: str | None = None,
    ) -> CleanerBackupIntegrityReport:
        """Check every completed cleaner backup and its SHA-256 checksums (read-only).

        Cancellation stops the read-only check without changing any file.
        Passphrase-encrypted backups without a passphrase are reported as locked.
        """
        with self._lock:
            verified = 0
            legacy = 0
            failed = 0
            locked = 0
            total_files = 0
            total_bytes = 0
            issues: list[str] = []
            _check_cancel(
                cancel_event, "Backup verification was cancelled. No files were changed."
            )
            if not self.transactions_dir.is_dir():
                return CleanerBackupIntegrityReport(0, 0, 0, 0, 0, ())
            try:
                entries = sorted(self.transactions_dir.iterdir())
            except OSError as exc:
                raise CleanerError(f"Could not list cleaner backups: {exc}") from exc
            for txn in entries:
                _check_cancel(
                    cancel_event, "Backup verification was cancelled. No files were changed."
                )
                if not txn.is_dir() or _is_link(txn):
                    continue
                manifest = self._load_manifest(txn)
                if manifest is None or manifest.get("state") != "completed":
                    continue
                if int(manifest.get("moved_files", 0) or 0) <= 0:
                    continue
                backup_id = str(manifest.get("transaction_id", txn.name))
                if self._backup_outside_boundary(manifest):
                    failed += 1
                    issues.append(f"Backup '{backup_id}' belongs to another environment or is outside the fixture boundary.")
                    continue
                items = manifest.get("items", [])
                total_files += len(items)
                total_bytes += int(manifest.get("removed_bytes", 0) or 0)
                if manifest.get("encryption") == "passphrase" and not passphrase:
                    locked += 1
                    continue
                any_sha = False
                all_sha = True
                problem: str | None = None
                locked_backup = False
                for item in items:
                    _check_cancel(
                        cancel_event, "Backup verification was cancelled. No files were changed."
                    )
                    backup = _safe_join(txn, item["backup"])
                    if backup is None or not backup.is_file() or _is_link(backup):
                        problem = f"Backup '{backup_id}' is missing file '{item.get('relative', '?')}'."
                        break
                    try:
                        backup_stat = backup.stat()
                        expected_size = int(item.get("size", 0) or 0)
                        expected_sha = item.get("sha256")
                        if not isinstance(expected_sha, str) or len(expected_sha) != 64:
                            expected_sha = None
                        if expected_sha is None:
                            all_sha = False
                        else:
                            any_sha = True
                        with open(backup, "rb") as handle:
                            head = handle.read(max(len(ENCRYPTED_MAGIC), len(PASSPHRASE_MAGIC)))
                            dpapi_encrypted = is_encrypted(head)
                            passphrase_encrypted = is_passphrase_encrypted(head)
                            encrypted = dpapi_encrypted or passphrase_encrypted
                            if bool(item.get("encrypted")) and not encrypted:
                                problem = f"Backup '{backup_id}' file '{item.get('relative', '?')}' is marked encrypted but is not encrypted."
                                break
                            if passphrase_encrypted and not passphrase:
                                locked_backup = True
                                break
                            if encrypted:
                                raw = head + handle.read()
                                try:
                                    if passphrase_encrypted:
                                        plaintext = unprotect_bytes_with_passphrase(raw, passphrase or "")
                                    else:
                                        plaintext = unprotect_bytes(raw)
                                except BackupCryptoError as exc:
                                    problem = f"Backup '{backup_id}' file '{item.get('relative', '?')}' cannot be decrypted: {exc}"
                                    break
                                if expected_sha is not None and len(plaintext) != expected_size:
                                    problem = f"Backup '{backup_id}' file '{item.get('relative', '?')}' has the wrong size."
                                    break
                                if (
                                    expected_sha is not None
                                    and hashlib.sha256(plaintext).hexdigest().lower() != expected_sha.lower()
                                ):
                                    problem = f"Backup '{backup_id}' file '{item.get('relative', '?')}' failed its SHA-256 check."
                                    break
                            else:
                                if backup_stat.st_size != expected_size:
                                    problem = f"Backup '{backup_id}' file '{item.get('relative', '?')}' has the wrong size."
                                    break
                                if expected_sha is not None:
                                    handle.seek(0)
                                    if hashlib.file_digest(handle, "sha256").hexdigest().lower() != expected_sha.lower():
                                        problem = f"Backup '{backup_id}' file '{item.get('relative', '?')}' failed its SHA-256 check."
                                        break
                    except OSError as exc:
                        problem = f"Could not read backup '{backup_id}': {exc.strerror or exc}"
                        break
                if locked_backup:
                    locked += 1
                elif problem is not None:
                    failed += 1
                    issues.append(problem)
                elif any_sha and all_sha:
                    verified += 1
                else:
                    legacy += 1
            return CleanerBackupIntegrityReport(
                verified=verified,
                legacy=legacy,
                failed=failed,
                total_files=total_files,
                total_bytes=total_bytes,
                issues=tuple(issues),
                locked=locked,
            )

    def delete_backup(self, backup_id: str) -> bool:
        """Permanently delete one completed cleaner backup. Returns False when missing."""
        with self._lock:
            if not isinstance(backup_id, str) or not backup_id or "/" in backup_id or "\\" in backup_id or ".." in backup_id:
                raise CleanerError("The selected cleaner backup ID is not valid.")
            txn = self.transactions_dir / backup_id
            if not txn.is_dir() or _is_link(txn):
                return False
            manifest = self._load_manifest(txn)
            if manifest is None:
                raise CleanerError("The selected cleaner backup has an unreadable manifest. It was not deleted.")
            if self._backup_outside_boundary(manifest):
                raise CleanerError(
                    "This backup belongs to another isolated environment or contains paths outside the allowed fixture boundary. "
                    "It was not deleted."
                )
            if manifest.get("state") != "completed":
                raise CleanerError("Only completed cleaner backups can be deleted. This backup was not deleted.")
            try:
                shutil.rmtree(txn)
            except OSError as exc:
                raise CleanerError(f"Could not delete the cleaner backup: {exc}") from exc
            self._log("info", "Deleted cleaner backup %s.", backup_id)
            return True

    # ------------------------------------------------------------------ reports
    def diagnostics_report(self) -> str:
        """Return a plain-text cleaner report for the Diagnostics page."""
        with self._lock:
            plan = self._last_plan
            result = self._last_result
            restore = self._last_restore
            backups = self.list_backups()
            settings, settings_warnings = load_settings(self.data_dir)
            policy = settings.backup_policy
            limit = lambda value, suffix: "unlimited" if value <= 0 else f"{value:g}{suffix}"
            lines: list[str] = [
                f"Game Cleaner ({APP_NAME} {__version__})",
                f"Data directory: {self.data_dir}",
                f"Backup folder: {self.transactions_dir}",
                f"Backup encryption: {'on (Windows DPAPI)' if settings.encrypt_backups else 'off'}; "
                f"passphrase encryption: {'available' if passphrase_encryption_available() else 'unavailable'}; checksum: SHA-256",
                f"Fixture isolation: {'boundary ' + str(self.isolation_root) if self.isolation_root else 'off (real host mode)'}",
                "Backup policy: "
                f"age {limit(policy.max_age_days, ' day(s)')}, "
                f"count {limit(policy.max_backups, '')}, "
                f"size {limit(policy.max_total_mb, ' MB')}",
                f"Custom installation paths: rust={len(settings.custom_rust_paths)}, robrun={len(settings.custom_robrun_paths)}",
                "Scope: Rust, Robrun (ROB RUN), and allow-listed sandbox leftovers only.",
                "Protected: anti-cheat folders, saved data, configs, credentials and game binaries.",
            ]
            for warning in settings_warnings:
                lines.append(f"Settings warning: {warning}")
            if plan is None:
                lines.append("Last scan: none")
            else:
                total_files, total_bytes = plan.totals(list(plan.candidates))
                lines.extend(
                    [
                        f"Last scan: {plan.started_at} in {plan.duration_ms:.1f} ms across {plan.rules_scanned} rule(s)",
                        f"Scan totals: {total_files} file(s), {format_bytes(total_bytes)}; "
                        f"{len(plan.warnings)} warning(s); truncated={plan.truncated}",
                    ]
                )
                for installation in plan.installations:
                    status = "detected" if installation.detected else "not detected"
                    basis = ", ".join(installation.detected_by) or "none"
                    lines.append(f"Detected: {installation.display_name}: {status} ({basis})")
                for candidate in plan.candidates:
                    lines.append(
                        f"  {candidate.group:<8} {candidate.category_label:<16} "
                        f"{candidate.file_count} file(s) {format_bytes(candidate.size_bytes)}  {candidate.root}"
                    )
                for message in plan.recovered:
                    lines.append(f"Recovered: {message}")
                for warning in plan.warnings[:10]:
                    lines.append(f"Scan warning: {warning}")
            if result is None:
                lines.append("Last cleanup: none")
            else:
                lines.append(
                    f"Last cleanup: {result.started_at} in {result.duration_ms:.1f} ms; groups={','.join(result.groups)}; "
                    f"files={result.file_count}; size={format_bytes(result.removed_bytes)}; "
                    f"sandbox_profiles={result.sandbox_temp_removed}; errors={len(result.errors)}; "
                    f"skipped={len(result.skipped)}; backup={result.backup_id or 'none'}"
                )
                for error in result.errors[:10]:
                    lines.append(f"Cleanup error: {error}")
            if restore is not None:
                lines.append(f"Last restore: {restore.message} Remaining files: {restore.remaining_files}.")
            total_stored = sum(backup.stored_bytes or backup.size_bytes for backup in backups)
            lines.append(f"Available backups: {len(backups)}; stored: {format_bytes(total_stored)}")
            for backup in backups[:10]:
                integrity = "SHA-256" if backup.verified else "legacy size-only"
                lines.append(
                    f"  {backup.backup_id}  {backup.created_at}  {backup.file_count} file(s)  "
                    f"{format_bytes(backup.size_bytes)}  groups={','.join(backup.groups)}  "
                    f"integrity={integrity}  encryption={backup.encryption}"
                )
            return "\n".join(lines) + "\n"


__all__ = ["CleanerCancelled", "CleanerService", "MAX_FILES_PER_RULE"]
