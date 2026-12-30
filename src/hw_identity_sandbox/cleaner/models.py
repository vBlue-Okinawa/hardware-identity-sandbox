"""Data types and labels for the integrated Game Cleaner."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..errors import SandboxError

GROUP_RUST = "rust"
GROUP_ROBRUN = "robrun"
GROUP_SANDBOX = "sandbox"
ALL_GROUPS = (GROUP_RUST, GROUP_ROBRUN, GROUP_SANDBOX)

GROUP_LABELS = {
    GROUP_RUST: "Rust",
    GROUP_ROBRUN: "Robrun (ROB RUN)",
    GROUP_SANDBOX: "Sandbox test environment",
}

CATEGORY_LABELS = {
    "temp": "Temp files",
    "cache": "Cache",
    "logs": "Logs",
    "crash_dumps": "Crash dumps",
    "sandbox_session": "Sandbox profiles",
    "sandbox_data": "Sandbox leftovers",
}


class CleanerError(SandboxError):
    """A cleaner action could not be completed safely."""


class CleanerCancelled(CleanerError):
    """A cleaner operation was cancelled safely (read-only scan/verify, rollback, or restore stop)."""


@dataclass(frozen=True)
class EnvironmentPaths:
    """Environment roots used for detection and cleanup. All are optional."""

    local_appdata: Path | None = None
    appdata: Path | None = None
    temp: Path | None = None
    program_files: tuple[Path, ...] = ()
    user_profile: Path | None = None
    local_low: Path | None = None


@dataclass(frozen=True)
class DetectedInstallation:
    group: str
    display_name: str
    install_paths: tuple[Path, ...] = ()
    data_paths: tuple[Path, ...] = ()
    detected_by: tuple[str, ...] = ()

    @property
    def detected(self) -> bool:
        return bool(self.install_paths or self.data_paths)


@dataclass(frozen=True)
class CleanupRule:
    rule_id: str
    group: str
    title: str
    category: str
    root: Path
    patterns: tuple[str, ...]
    recursive: bool = True
    max_depth: int = 6
    min_age_seconds: float = 0.0
    apply_deny_words: bool = True


@dataclass(frozen=True)
class CleanupCandidate:
    """One preview row: files matching one approved rule under one root."""

    candidate_id: str
    group: str
    rule_id: str
    title: str
    category: str
    root: Path
    files: tuple[str, ...] = ()
    file_count: int = 0
    size_bytes: int = 0
    kind: str = "files"

    @property
    def group_label(self) -> str:
        return GROUP_LABELS.get(self.group, self.group)

    @property
    def category_label(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.category)


@dataclass(frozen=True)
class ScanResult:
    started_at: str
    duration_ms: float
    installations: tuple[DetectedInstallation, ...]
    candidates: tuple[CleanupCandidate, ...]
    warnings: tuple[str, ...] = ()
    recovered: tuple[str, ...] = ()
    rules_scanned: int = 0
    truncated: bool = False

    def candidates_for(self, groups: set[str] | tuple[str, ...] | list[str]) -> list[CleanupCandidate]:
        wanted = set(groups)
        return [candidate for candidate in self.candidates if candidate.group in wanted]

    @staticmethod
    def totals(candidates: list[CleanupCandidate] | tuple[CleanupCandidate, ...]) -> tuple[int, int]:
        return sum(c.file_count for c in candidates), sum(c.size_bytes for c in candidates)


@dataclass(frozen=True)
class CleanupResult:
    started_at: str
    duration_ms: float
    groups: tuple[str, ...]
    candidate_count: int
    file_count: int
    removed_bytes: int
    backup_id: str | None = None
    sandbox_temp_removed: int = 0
    skipped: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True)
class BackupRecord:
    backup_id: str
    created_at: str
    groups: tuple[str, ...]
    file_count: int
    size_bytes: int
    state: str = "completed"
    path: Path = field(default_factory=Path)
    stored_bytes: int = 0
    verified: bool = False
    encrypted: bool = False
    locations: tuple[str, ...] = ()
    encryption: str = "none"


@dataclass(frozen=True)
class CleanerBackupIntegrityReport:
    """Result of checking cleaner backup files and SHA-256 checksums."""

    verified: int
    legacy: int
    failed: int
    total_files: int
    total_bytes: int
    issues: tuple[str, ...] = ()
    locked: int = 0

    @property
    def total(self) -> int:
        return self.verified + self.legacy + self.failed + self.locked


@dataclass(frozen=True)
class RestoreResult:
    backup_id: str | None
    restored_files: int
    restored_bytes: int
    remaining_files: int
    conflicts: tuple[str, ...] = ()
    errors: tuple[str, ...] = ()
    message: str = ""
    cancelled: bool = False

    @property
    def ok(self) -> bool:
        return not self.errors and not self.conflicts


def format_bytes(value: int) -> str:
    """Format a byte count for the interface and reports."""
    size = float(max(0, value))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} TB"
