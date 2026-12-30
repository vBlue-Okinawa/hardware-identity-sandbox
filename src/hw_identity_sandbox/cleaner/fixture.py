"""Development-only mock Cleaner environment.

``--mock-cleaner`` uses this module to run the Cleaner against fixture folders
inside the chosen data folder instead of the real computer. All fixture files
are synthetic and stay inside ``<data_dir>/fixture-env``; the Cleaner isolation
boundary is the parent of the data folder, which must be a unique folder below
the system temporary folder.
"""

from __future__ import annotations

from pathlib import Path

from ..isolation import is_boundary_root, is_under_system_temp, system_temp_root
from .service import CleanerError, CleanerService

FIXTURE_DIR_NAME = "fixture-env"
_MARKER_NAME = ".seeded"
_ENV_FOLDERS = ("Local", "Roaming", "Temp", "ProgramFiles", "ProgramFilesX86", "Profile")


class _EmptyRegistry:
    def read_uninstall_entries(self) -> list[dict[str, str]]:
        return []


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _seed_fixture(env_root: Path) -> None:
    """Create small synthetic Rust and Robrun layouts once."""
    marker = env_root / _MARKER_NAME
    if marker.exists():
        return
    local = env_root / "Local"
    temp = env_root / "Temp"
    programs = env_root / "ProgramFiles"
    profile = env_root / "Profile"

    rust_install = programs / "Steam" / "steamapps" / "common" / "Rust"
    _write(rust_install / "RustClient.exe", b"MZ-fixture-kept")
    rust_data = rust_install / "RustClient_Data"
    _write(rust_data / "output_log_1.txt", b"fixture rust log one\n" * 8)
    _write(rust_data / "output_log_2.txt", b"fixture rust log two\n" * 8)
    _write(rust_data / "important.dat", b"fixture kept data")
    _write(local / "Rust" / "cache" / "shader.cache", b"fixture cache\n" * 16)
    _write(local / "Rust" / "cache" / "keep.ini", b"fixture kept setting")
    _write(local / "Rust" / "logs" / "client.log", b"fixture client log\n" * 8)
    _write(local / "Rust" / "logs" / "old.log.1", b"fixture old log\n" * 8)
    _write(local / "Rust" / "logs" / "keep.cfg", b"fixture kept config")
    _write(temp / "Rust" / "a.tmp", b"fixture temp a")
    _write(temp / "Rust" / "nested" / "b.log", b"fixture temp b")
    _write(temp / "Rust" / "nested" / "keep.bin", b"fixture kept binary")
    _write(local / "CrashDumps" / "RustClient_1.dmp", b"fixture rust dump")
    _write(local / "CrashDumps" / "other_app.dmp", b"fixture other dump kept")

    rob_run = programs / "Steam" / "steamapps" / "common" / "Rob Run"
    _write(rob_run / "RobRun.exe", b"MZ-fixture-kept")
    _write(rob_run / "RobRun_Data" / "important.dat", b"fixture kept data")
    _write(local / "Robrun" / "cache" / "asset.cache", b"fixture rob cache\n" * 16)
    _write(local / "Robrun" / "cache" / "settings.ini", b"fixture kept setting")
    _write(local / "Robrun" / "logs" / "run.log", b"fixture rob log\n" * 8)
    _write(local / "Robrun" / "logs" / "prefs.json", b"fixture kept prefs")
    _write(temp / "ROB RUN" / "t.tmp", b"fixture rob temp")
    _write(local / "CrashDumps" / "Robrun_1.dmp", b"fixture rob dump")
    unity = profile / "AppData" / "LocalLow" / "Kefir" / "ROB RUN"
    _write(unity / "Player.log", b"fixture unity player log\n" * 8)
    _write(unity / "Player-prev.log", b"fixture unity previous log\n" * 8)
    _write(unity / "settings" / "settings.dat", b"fixture kept setting")

    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("fixture\n", encoding="utf-8")


def mock_cleaner_paths(data_dir: Path | str) -> tuple[Path, dict[str, str]]:
    """Return the fixture root and the environment map for it."""
    problem = mock_cleaner_data_dir_problem(data_dir)
    if problem is not None:
        raise CleanerError(problem)
    root = Path(data_dir).expanduser() / FIXTURE_DIR_NAME
    for folder in _ENV_FOLDERS:
        (root / folder).mkdir(parents=True, exist_ok=True)
    _seed_fixture(root)
    env = {
        "LOCALAPPDATA": str(root / "Local"),
        "APPDATA": str(root / "Roaming"),
        "TEMP": str(root / "Temp"),
        "TMP": str(root / "Temp"),
        "PROGRAMFILES": str(root / "ProgramFiles"),
        "PROGRAMFILES(X86)": str(root / "ProgramFilesX86"),
        "USERPROFILE": str(root / "Profile"),
    }
    return root, env


def mock_cleaner_data_dir_problem(data_dir: Path | str) -> str | None:
    """Return why data_dir cannot host the mock Cleaner fixture, or None if it can.

    The Cleaner isolation boundary is the parent of the data folder, so that
    parent must be a unique folder below the system temporary folder. This
    keeps the fixture away from real user folders and real game installs.
    """
    try:
        parent = Path(data_dir).expanduser().resolve(strict=False).parent
    except OSError:
        return "The --mock-cleaner data folder could not be resolved. Use --data-dir inside the system temporary folder."
    if not is_under_system_temp(parent) or is_boundary_root(parent, system_temp_root()):
        return (
            "The --mock-cleaner option needs --data-dir inside a unique folder below the system temporary folder, "
            "for example %TEMP%\\hwis-mock\\data. No files were changed."
        )
    return None


def create_mock_cleaner(data_dir: Path | str, *, sandbox_service=None, logger=None) -> CleanerService:
    """Build an isolated CleanerService that scans and restores only fixture data."""
    _root, env = mock_cleaner_paths(data_dir)
    return CleanerService(
        data_dir,
        sandbox_service=sandbox_service,
        env=env,
        registry_reader=_EmptyRegistry(),
        logger=logger,
    )


__all__ = ["FIXTURE_DIR_NAME", "create_mock_cleaner", "mock_cleaner_data_dir_problem", "mock_cleaner_paths"]
