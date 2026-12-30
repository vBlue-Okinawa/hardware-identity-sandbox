"""Fail-closed filesystem boundaries for fixture and audit runs of the cleaner.

A cleaner created with a custom environment (``env=...``) is an *isolated*
instance. Every rule root, custom path, backup folder and restore target must
stay inside one narrow boundary derived from the data directory and the fixture
environment. Paths outside the boundary are ignored or refused; they are never
cleaned, restored or used to delete a backup.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterable
from pathlib import Path


class IsolationError(ValueError):
    """An isolated fixture environment is too broad or unsafe."""


def _resolved(path: Path | str) -> Path:
    return Path(path).expanduser().resolve(strict=False)


def is_within_boundary(path: Path | str, boundary: Path | str) -> bool:
    """Return True only when *path* is inside *boundary* (not equal)."""
    try:
        child_key = os.path.normcase(str(_resolved(path)))
        boundary_key = os.path.normcase(str(_resolved(boundary)))
        common = os.path.commonpath([child_key, boundary_key])
        return common == boundary_key and child_key != boundary_key
    except (ValueError, OSError):
        return False


def is_boundary_root(path: Path | str, boundary: Path | str) -> bool:
    try:
        return os.path.normcase(str(_resolved(path))) == os.path.normcase(str(_resolved(boundary)))
    except OSError:
        return False


def system_temp_root() -> Path:
    return _resolved(tempfile.gettempdir())


def is_under_system_temp(path: Path | str) -> bool:
    """True when *path* is the system temp folder or a folder inside it."""
    try:
        target = os.path.normcase(str(_resolved(path)))
        temp = os.path.normcase(str(system_temp_root()))
        return os.path.commonpath([target, temp]) == temp
    except (ValueError, OSError):
        return False


def _protected_roots() -> list[Path]:
    protected: list[Path] = []
    try:
        protected.append(_resolved(Path.home()))
    except (RuntimeError, OSError):
        pass
    for name in ("WINDIR", "SystemRoot", "ProgramFiles", "ProgramFiles(x86)", "ProgramW6432", "ProgramData"):
        value = os.environ.get(name)
        if value:
            protected.append(_resolved(value))
    try:
        protected.append(_resolved(tempfile.gettempdir()))
    except OSError:
        pass
    return protected


def _validate_boundary(boundary: Path) -> None:
    if boundary.parent == boundary or not boundary.name:
        raise IsolationError("The isolated fixture boundary cannot be a drive root.")
    if not is_under_system_temp(boundary) or is_boundary_root(boundary, system_temp_root()):
        raise IsolationError(
            "The isolated fixture boundary must be inside the system temporary folder, in a unique subfolder. "
            "Fixture data and environment paths must not point at real installs, user folders or permanent game folders."
        )
    for protected in _protected_roots():
        if boundary == protected:
            raise IsolationError(
                "The isolated fixture boundary would be a shared system or user folder. "
                "Use a unique temporary folder for fixture data and environment paths."
            )
        try:
            common = os.path.normcase(os.path.commonpath([str(boundary), str(protected)]))
        except ValueError:
            continue
        if common == os.path.normcase(str(boundary)):
            # The boundary is a parent of a protected folder (for example C:\Users).
            raise IsolationError(
                "The isolated fixture boundary is too broad because it contains a system or user folder. "
                "Use a unique temporary folder for fixture data and environment paths."
            )
    # Never let a fixture boundary sit directly inside a protected folder at a
    # shallow level such as C:\Users\<name> (already caught) or C:\Windows\Temp.
    home = _protected_roots()[0] if _protected_roots() else None
    if home is not None:
        try:
            relative = boundary.relative_to(home)
            if len(relative.parts) <= 1:
                raise IsolationError(
                    "The isolated fixture boundary is too close to the user profile folder. "
                    "Use a unique folder below the system temp folder."
                )
        except ValueError:
            pass


def compute_isolation_root(data_dir: Path | str, env_roots: Iterable[Path | str | None]) -> Path:
    """Derive and validate one narrow root for an isolated cleaner instance.

    The root is the common folder of the data folder's parent and every
    configured environment root. If those folders do not share one narrow
    project/temp folder, the isolated cleaner refuses to start (fail closed).
    """
    base = _resolved(data_dir)
    candidates: list[Path] = [base.parent]
    for root in env_roots:
        if root is not None:
            candidates.append(_resolved(root))
    if not candidates:
        raise IsolationError("No isolated fixture roots are available.")
    try:
        boundary = Path(os.path.commonpath([str(item) for item in candidates]))
    except ValueError as exc:
        raise IsolationError(
            "Fixture paths are on different drives. Use one temporary folder for the fixture data and environment."
        ) from exc
    boundary = _resolved(boundary)
    _validate_boundary(boundary)
    for item in candidates:
        if item != boundary and not is_within_boundary(item, boundary):
            raise IsolationError("A fixture path is outside the computed isolation boundary.")
    if not is_within_boundary(base, boundary):
        raise IsolationError("The data folder must be inside the isolation boundary.")
    return boundary


__all__ = [
    "IsolationError",
    "compute_isolation_root",
    "is_boundary_root",
    "is_under_system_temp",
    "is_within_boundary",
    "system_temp_root",
]
