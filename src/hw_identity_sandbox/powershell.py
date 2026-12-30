"""Small, read-only bridge to Windows PowerShell for CIM/WMI queries."""

from __future__ import annotations

import base64
import json
import os
import subprocess
from dataclasses import dataclass
from typing import Any, Protocol, Sequence

from .errors import ProviderError


@dataclass(frozen=True)
class CommandResult:
    returncode: int
    stdout: str
    stderr: str


class CommandRunner(Protocol):
    """Runs a command and returns its captured output. Injectable for tests."""

    def run(self, args: Sequence[str], timeout: float) -> CommandResult:  # pragma: no cover - protocol
        ...


class SubprocessRunner:
    """Real process runner. Hides console windows in a GUI executable."""

    def run(self, args: Sequence[str], timeout: float) -> CommandResult:
        creationflags = 0
        if os.name == "nt":
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        completed = subprocess.run(
            list(args),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            creationflags=creationflags,
        )
        return CommandResult(completed.returncode, completed.stdout or "", completed.stderr or "")


def encode_powershell(script: str) -> str:
    """Encode a PowerShell script for -EncodedCommand (UTF-16LE, base64)."""
    return base64.b64encode(script.encode("utf-16-le")).decode("ascii")


def run_powershell_json(
    script: str,
    *,
    runner: CommandRunner | None = None,
    timeout: float = 30.0,
    executable: str = "powershell.exe",
) -> dict[str, Any]:
    """Run a read-only PowerShell script that prints one JSON object.

    Raises ProviderError with a friendly message on any failure. Raw stderr is
    never placed in the user-facing message; callers log technical details
    separately when needed.
    """
    active_runner = runner if runner is not None else SubprocessRunner()
    args = [
        executable,
        "-NoLogo",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-EncodedCommand",
        encode_powershell(script),
    ]
    try:
        result = active_runner.run(args, timeout)
    except FileNotFoundError as exc:
        raise ProviderError("Windows PowerShell (powershell.exe) was not found.") from exc
    except subprocess.TimeoutExpired as exc:
        raise ProviderError("Windows PowerShell did not respond in time.") from exc
    except OSError as exc:
        raise ProviderError(f"Could not start Windows PowerShell: {exc}") from exc

    if result.returncode != 0:
        raise ProviderError(f"Windows PowerShell failed with exit code {result.returncode}.")

    text = (result.stdout or "").lstrip("\ufeff").strip()
    if not text:
        raise ProviderError("Windows PowerShell returned no data.")
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError) as exc:
        raise ProviderError("Windows PowerShell returned data in an unexpected format.") from exc
    if not isinstance(data, dict):
        raise ProviderError("Windows PowerShell returned an unexpected top-level value.")
    return data
