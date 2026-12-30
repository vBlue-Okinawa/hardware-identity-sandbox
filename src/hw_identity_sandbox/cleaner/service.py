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
import threading
import time
import uuid
from collections.abc import Callable, Mapping
from pathlib import Path, PurePosixPath

from .. import APP_NAME, __version__
from ..models import utc_now
from ..store import ProfileStore, atomic_write_json
from .detector import build_installations, build_rules, environment_paths
from .models import (
    ALL_GROUPS,
    GROUP_SANDBOX,
    BackupRecord,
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


def _parent_links_safe(root: Path, target: Path) -> bool:
    """Reject any symlink/junction between root and target."""
    if _is_link(root) or _is_link(target):
        return False
    try:
        current = target.parent
        root_key = _norm(root)
        while _norm(current) != root_key:
            if _is_link(current):
                return False
            parent = current.parent
            if parent == current:
                return False
            current = parent
    except OSError:
        return False
    return True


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
        self.data_dir = Path(data_dir).expanduser()
        self.sandbox_service = sandbox_service
        self.logger = logger or getattr(sandbox_service, "logger", None)
        self.store = sandbox_service.store if sandbox_service is not None else ProfileStore(self.data_dir)
        self.env: EnvironmentPaths = environment_paths(env if env is not None else os.environ)
        self.registry_reader = registry_reader
        self.transactions_dir = self.data_dir / "cleaner" / "transactions"
        self._lock = threading.RLock()
        self._last_plan: ScanResult | None = None
        self._last_result: CleanupResult | None = None
        self._last_restore: RestoreResult | None = None
        self._startup_warning: str | None = None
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
        installations = build_installations(self.env, self.registry_reader)
        return installations, build_rules(self.env, installations, self.data_dir)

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
    def scan(self) -> ScanResult:
        """Scan only the allow-listed cleanup roots. Safe and read-only."""
        with self._lock:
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
            candidates: list[CleanupCandidate] = []
            rules_scanned = 0
            truncated = False
            now = time.time()
            for rule in rules:
                rules_scanned += 1
                if not self._safe_root_exists(rule.root):
                    continue
                rule_files, rule_truncated, rule_warnings = self._scan_rule(rule, now)
                warnings.extend(rule_warnings)
                truncated = truncated or rule_truncated
                if not rule_files:
                    continue
                size = 0
                for relative in rule_files:
                    full = _safe_join(rule.root, relative)
                    if full is None:
                        continue
                    try:
                        size += full.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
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

    def _scan_rule(self, rule: CleanupRule, now: float) -> tuple[list[str], bool, list[str]]:
        root = rule.root
        files: list[str] = []
        warnings: list[str] = []
        truncated = False
        warned = 0
        stack: list[tuple[Path, int]] = [(root, 0)]
        while stack:
            folder, depth = stack.pop()
            try:
                entries = list(os.scandir(folder))
            except OSError as exc:
                if warned < 5:
                    warnings.append(f"Could not read '{folder}': {exc.strerror or exc}")
                    warned += 1
                continue
            for entry in entries:
                try:
                    if entry.is_symlink() or (hasattr(entry, "is_junction") and entry.is_junction()):
                        continue
                    name = entry.name
                    lower_name = name.lower()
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
                    if rule.min_age_seconds > 0:
                        try:
                            age = now - entry.stat(follow_symlinks=False).st_mtime
                        except OSError:
                            continue
                        if age < rule.min_age_seconds:
                            continue
                    files.append(relative_path.as_posix())
                    if len(files) >= MAX_FILES_PER_RULE:
                        truncated = True
                        warnings.append(
                            f"Scan limit reached for '{rule.title}'. Clean this location, then scan again for more files."
                        )
                        stack.clear()
                        break
                except OSError:
                    continue
        files.sort()
        return files, truncated, warnings

    # ------------------------------------------------------------------ cleanup
    def clean(
        self,
        plan: ScanResult | None,
        groups: tuple[str, ...] | list[str] | set[str],
        *,
        progress: Callable[[str, int, int], None] | None = None,
    ) -> CleanupResult:
        """Clean selected groups from a preview plan. All file removals are backed up."""
        with self._lock:
            if plan is None:
                raise CleanerError("Run a scan before cleaning.")
            wanted = tuple(group for group in ALL_GROUPS if group in set(groups))
            if not wanted:
                raise CleanerError("Select at least one cleaning option.")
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
                    if source is None or not _parent_links_safe(rule.root, source):
                        errors.append(f"Skipped unsafe path in {candidate.title}: {relative}")
                        continue
                    key = _norm(source)
                    if key in seen:
                        continue
                    seen.add(key)
                    try:
                        if not source.is_file() or _is_link(source):
                            skipped.append(str(source))
                            continue
                        file_stat = source.stat(follow_symlinks=False)
                    except OSError:
                        skipped.append(str(source))
                        continue
                    if rule.min_age_seconds > 0 and time.time() - file_stat.st_mtime < rule.min_age_seconds:
                        skipped.append(str(source))
                        continue
                    size = file_stat.st_size
                    backup_rel = f"files/{len(items):05d}/{normalized_relative}"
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
                txn_id = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()) + "-" + uuid.uuid4().hex[:8]
                txn = self.transactions_dir / txn_id
                manifest_path = txn / "manifest.json"
                manifest = {
                    "schema_version": 1,
                    "transaction_id": txn_id,
                    "created_at": utc_now(),
                    "state": "in_progress",
                    "groups": list(wanted),
                    "items": items,
                    "moved_files": 0,
                    "removed_bytes": 0,
                }
                try:
                    (txn / "files").mkdir(parents=True, exist_ok=True)
                    atomic_write_json(manifest_path, manifest)
                except Exception as exc:
                    shutil.rmtree(txn, ignore_errors=True)
                    raise CleanerError(f"Could not create the backup transaction: {exc}") from exc

                try:
                    for index, item in enumerate(items):
                        if progress is not None:
                            progress("cleaning", index, total)
                        source = _safe_join(Path(item["root"]), item["relative"])
                        if source is None or not _parent_links_safe(Path(item["root"]), source):
                            errors.append(f"Skipped unsafe path: {item['relative']}")
                            continue
                        destination = txn / Path(PurePosixPath(item["backup"]))
                        if not _is_within(destination, txn):
                            errors.append(f"Skipped unsafe backup path: {item['relative']}")
                            continue
                        temp_path = destination.with_name(destination.name + ".part")
                        try:
                            destination.parent.mkdir(parents=True, exist_ok=True)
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
                            removed_files += 1
                            removed_bytes += int(item["size"])
                        except OSError as exc:
                            try:
                                temp_path.unlink()
                            except OSError:
                                pass
                            reason = exc.strerror or str(exc)
                            errors.append(f"Could not clean '{source.name}': {reason}")
                    manifest["state"] = "completed"
                    manifest["moved_files"] = removed_files
                    manifest["removed_bytes"] = removed_bytes
                    manifest["completed_at"] = utc_now()
                    atomic_write_json(manifest_path, manifest)
                    if removed_files > 0:
                        backup_id = txn_id
                    else:
                        shutil.rmtree(txn, ignore_errors=True)
                except Exception as exc:
                    # Unexpected failure: roll back now. If this process dies,
                    # the in_progress manifest is rolled back on next start.
                    restored, _bytes, conflicts, restore_errors = self._restore_items(txn, items, approved)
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
                or len(backup_rel.parts) < 3
                or backup_rel.parts[0] != "files"
                or any(part in ("", ".", "..") for part in backup_rel.parts)
            ):
                return None
            try:
                size = max(0, int(item.get("size", 0) or 0))
            except (TypeError, ValueError):
                return None
            cleaned.append(
                {
                    "root": root,
                    "relative": relative,
                    "backup": backup,
                    "size": size,
                    "group": str(item.get("group", "")),
                    "rule_id": str(item.get("rule_id", "")),
                    "title": str(item.get("title", "")),
                }
            )
        data["items"] = cleaned
        return data

    def _restore_items(
        self,
        txn: Path,
        items: list[dict],
        approved: set[str],
    ) -> tuple[int, int, list[str], list[str]]:
        restored = 0
        restored_bytes = 0
        conflicts: list[str] = []
        errors: list[str] = []
        for item in items:
            root = Path(item["root"])
            if _norm(root) not in approved:
                errors.append(f"Skipped restore outside approved locations: {root}")
                continue
            source = _safe_join(Path(item["root"]), item["relative"])
            backup = _safe_join(txn, item["backup"])
            if source is None or backup is None or not _is_within(backup, txn):
                errors.append(f"Skipped unsafe backup entry: {item.get('relative', '?')}")
                continue
            if not backup.is_file() or _is_link(backup):
                continue
            if not _parent_links_safe(root, source):
                errors.append(f"Skipped restore through a linked folder: {source}")
                continue
            if source.exists() or _is_link(source):
                conflicts.append(str(source))
                continue
            temp_path = source.with_name(source.name + ".restore-part")
            try:
                source.parent.mkdir(parents=True, exist_ok=True)
                size = backup.stat().st_size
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
        return restored, restored_bytes, conflicts, errors

    def _recover_interrupted_locked(self) -> tuple[list[str], list[str]]:
        """Roll back transactions that were interrupted before completion."""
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
            if manifest.get("state") == "needs_attention":
                warnings.append(
                    f"Cleaner transaction '{txn.name}' needs attention. The backup was kept; resolve the conflict or remove the folder manually."
                )
                continue
            if manifest.get("state") != "in_progress":
                continue
            restored, _bytes, conflicts, errors = self._restore_items(txn, manifest["items"], approved)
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
                groups = manifest.get("groups", [])
                records.append(
                    BackupRecord(
                        backup_id=str(manifest.get("transaction_id", txn.name)),
                        created_at=str(manifest.get("created_at", "")),
                        groups=tuple(str(group) for group in groups) if isinstance(groups, list) else (),
                        file_count=int(manifest.get("moved_files", 0) or 0),
                        size_bytes=int(manifest.get("removed_bytes", 0) or 0),
                        state=str(manifest.get("state", "completed")),
                        path=txn,
                    )
                )
            records.sort(key=lambda item: (item.created_at, item.backup_id), reverse=True)
            return records

    def restore_backup(self, backup_id: str | None = None) -> RestoreResult:
        """Restore a completed backup. Existing files are never overwritten."""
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
            approved = self._approved_roots(self._current_rules()[1])
            items = manifest["items"]
            restored, restored_bytes, conflicts, errors = self._restore_items(txn, items, approved)
            remaining: list[dict] = []
            for item in items:
                backup = _safe_join(txn, item["backup"])
                if backup is not None and backup.is_file():
                    remaining.append(item)
            if remaining:
                manifest["items"] = remaining
                manifest["moved_files"] = len(remaining)
                manifest["removed_bytes"] = sum(int(item.get("size", 0) or 0) for item in remaining)
            else:
                manifest["state"] = "restored"
                manifest["moved_files"] = 0
                manifest["removed_bytes"] = 0
                manifest["restored_at"] = utc_now()
            try:
                atomic_write_json(txn / "manifest.json", manifest)
            except Exception as exc:
                errors.append(f"Could not update the backup record: {exc}")
            if not remaining and not errors:
                shutil.rmtree(txn / "files", ignore_errors=True)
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
                message = f"No files were restored. {len(errors)} error(s) occurred. The backup was kept."
            else:
                message = "The backup contained no remaining files."
            result = RestoreResult(
                backup_id=selected.backup_id,
                restored_files=restored,
                restored_bytes=restored_bytes,
                remaining_files=len(remaining),
                conflicts=tuple(conflicts),
                errors=tuple(errors),
                message=message,
            )
            self._last_restore = result
            self._log("info", "Cleaner restore %s: %s", selected.backup_id, message)
            return result

    # ------------------------------------------------------------------ reports
    def diagnostics_report(self) -> str:
        """Return a plain-text cleaner report for the Diagnostics page."""
        with self._lock:
            plan = self._last_plan
            result = self._last_result
            restore = self._last_restore
            backups = self.list_backups()
            lines: list[str] = [
                f"Game Cleaner ({APP_NAME} {__version__})",
                f"Data directory: {self.data_dir}",
                f"Backup folder: {self.transactions_dir}",
                "Scope: Rust, Robrun (ROB RUN), and allow-listed sandbox leftovers only.",
                "Protected: anti-cheat folders, saved data, configs, credentials and game binaries.",
            ]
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
            lines.append(f"Available backups: {len(backups)}")
            for backup in backups[:10]:
                lines.append(
                    f"  {backup.backup_id}  {backup.created_at}  {backup.file_count} file(s)  "
                    f"{format_bytes(backup.size_bytes)}  groups={','.join(backup.groups)}"
                )
            return "\n".join(lines) + "\n"


__all__ = ["CleanerService", "MAX_FILES_PER_RULE"]
