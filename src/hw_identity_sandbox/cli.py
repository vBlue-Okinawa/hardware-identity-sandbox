"""Command-line entry point: GUI by default, headless diagnostics on request."""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from . import APP_NAME, APP_SLUG, __version__
from .capabilities import MockCapabilityProvider
from .errors import SandboxError
from .inventory import MockInventoryProvider
from .service import SandboxService


def default_data_dir() -> Path:
    """Return the per-user data directory."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base) / APP_SLUG
        return Path.home() / "AppData" / "Local" / APP_SLUG
    return Path.home() / f".{APP_SLUG.lower()}"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog=APP_SLUG,
        description=(
            "Read-only hardware inventory, cleaner and simulated identity profiles. "
            "Profiles are simulation data only; the app never changes host firmware, TPM or Windows identifiers."
        ),
    )
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    parser.add_argument(
        "--data-dir",
        metavar="PATH",
        help=f"Folder for profiles, session state and logs (default: {default_data_dir()}).",
    )
    parser.add_argument(
        "--mock-inventory",
        action="store_true",
        help="Development and testing only: use deterministic mock physical and host data.",
    )
    parser.add_argument(
        "--mock-cleaner",
        action="store_true",
        help=(
            "Development and testing only: run the Cleaner against synthetic fixture folders "
            "inside the data folder instead of the real computer. --data-dir must be inside "
            "a unique folder below the system temporary folder, for example %%TEMP%%\\hwis-mock\\data."
        ),
    )
    parser.add_argument(
        "--diagnostics",
        action="store_true",
        help="Run read-only checks, print a diagnostic report and exit without opening the GUI.",
    )
    parser.add_argument(
        "--report-out",
        metavar="PATH",
        help="Write the diagnostic report to PATH and exit without opening the GUI.",
    )
    return parser


def _write_console(text: str, *, error: bool = False) -> None:
    stream = sys.stderr if error else sys.stdout
    if stream is None:  # Windowed executable has no console.
        return
    try:
        stream.write(text + ("\n" if not text.endswith("\n") else ""))
        stream.flush()
    except Exception:
        pass


def run_diagnostics(args: argparse.Namespace, data_dir: Path) -> int:
    """Headless mode: starts a service in data_dir, runs checks and closes it."""
    service = SandboxService(
        data_dir,
        inventory_provider=MockInventoryProvider() if args.mock_inventory else None,
        capability_provider=MockCapabilityProvider() if args.mock_inventory else None,
    )
    try:
        from .cleaner import CleanerService, create_mock_cleaner

        service.start()
        if args.mock_cleaner:
            service.cleaner = create_mock_cleaner(data_dir, sandbox_service=service, logger=service.logger)
        else:
            service.cleaner = CleanerService(data_dir, sandbox_service=service, logger=service.logger)
        service.refresh_inventory()
        service.refresh_capabilities()
        if args.report_out:
            target = service.save_diagnostics_report(args.report_out)
            _write_console(f"Diagnostic report written to {target}")
        if args.diagnostics:
            _write_console(service.diagnostics_report())
        return 0
    except SandboxError as exc:
        _write_console(f"Diagnostics failed: {exc}", error=True)
        return 2
    finally:
        service.close()


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else default_data_dir()

    if args.mock_cleaner:
        from .cleaner.fixture import mock_cleaner_data_dir_problem

        problem = mock_cleaner_data_dir_problem(data_dir)
        if problem is not None:
            _write_console(problem, error=True)
            if not (args.diagnostics or args.report_out):
                try:
                    from tkinter import messagebox

                    messagebox.showerror(APP_NAME, problem)
                except Exception:
                    pass
            return 2

    if args.diagnostics or args.report_out:
        try:
            return run_diagnostics(args, data_dir)
        except SandboxError as exc:
            _write_console(f"Could not start diagnostics: {exc}", error=True)
            return 2

    try:
        from .ui.app import run_gui
    except Exception as exc:  # pragma: no cover - depends on Python build
        _write_console(f"Could not load the graphical interface: {exc}", error=True)
        return 2
    return run_gui(data_dir=data_dir, mock_inventory=args.mock_inventory, mock_cleaner=args.mock_cleaner)


__all__ = ["build_parser", "default_data_dir", "main", "run_diagnostics"]
