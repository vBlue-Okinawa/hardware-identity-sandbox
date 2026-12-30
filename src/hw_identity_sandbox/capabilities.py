"""Read-only host capability checks used for compatibility reporting.

Nothing in this module installs features, changes services or edits firmware.
It only queries Windows edition, Hyper-V service presence and processor flags.
"""

from __future__ import annotations

import platform
import sys
from dataclasses import dataclass
from typing import Any, Protocol

from .errors import ProviderError
from .models import utc_now
from .powershell import CommandRunner, run_powershell_json

# PowerShell cmdlets used by the exported provisioning script. The last item
# creates the certificate key protector and is not part of the Hyper-V module.
HYPERV_REQUIRED_CMDLETS = (
    "Get-VM",
    "New-VM",
    "Get-VMSwitch",
    "New-VMSwitch",
    "Add-VMNetworkAdapter",
    "Get-VMNetworkAdapter",
    "Set-VMNetworkAdapter",
    "Set-VMKeyProtector",
    "Enable-VMTPM",
    "New-SelfSignedCertificate",
)

CAPABILITY_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$errors = New-Object System.Collections.ArrayList

$isAdmin = $false
try {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    $isAdmin = $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
} catch { [void]$errors.Add(("Admin check: {0}" -f $_.Exception.Message)) }

$os = $null
try { $os = Get-CimInstance Win32_OperatingSystem -ErrorAction Stop } catch { [void]$errors.Add(("Win32_OperatingSystem: {0}" -f $_.Exception.Message)) }
$cs = $null
try { $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction Stop } catch { [void]$errors.Add(("Win32_ComputerSystem: {0}" -f $_.Exception.Message)) }
$cpu = $null
try { $cpu = Get-CimInstance Win32_Processor -ErrorAction Stop | Select-Object -First 1 } catch { [void]$errors.Add(("Win32_Processor: {0}" -f $_.Exception.Message)) }
$editionId = ''
try { $editionId = [string](Get-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion' -Name EditionID -ErrorAction Stop).EditionID } catch { [void]$errors.Add(("EditionID: {0}" -f $_.Exception.Message)) }

$hyperVService = 'NotInstalled'
$svc = $null
try { $svc = Get-Service -Name vmms -ErrorAction Stop } catch { $svc = $null }
if ($svc) { $hyperVService = [string]$svc.Status }

$requiredHyperVCmdlets = @(__HYPERV_CMDLETS__)
$foundHyperVCmdlets = @(Get-Command -Name $requiredHyperVCmdlets -ErrorAction SilentlyContinue | ForEach-Object { [string]$_.Name })
$missingHyperVCmdlets = @($requiredHyperVCmdlets | Where-Object { $foundHyperVCmdlets -notcontains $_ })

$hypervisorPresent = $false
if ($cs -and $null -ne $cs.HypervisorPresent) { $hypervisorPresent = [bool]$cs.HypervisorPresent }
$virtFirmware = $null
if ($cpu -and $null -ne $cpu.VirtualizationFirmwareEnabled) { $virtFirmware = [bool]$cpu.VirtualizationFirmwareEnabled }
$slat = $null
if ($cpu -and $null -ne $cpu.SecondLevelAddressTranslationExtensions) { $slat = [bool]$cpu.SecondLevelAddressTranslationExtensions }

$out = [ordered]@{
    provider = 'windows-cim'
    collected_at = (Get-Date).ToUniversalTime().ToString('o')
    is_admin = [bool]$isAdmin
    is_64bit = [bool][Environment]::Is64BitOperatingSystem
    os_caption = if ($os) { [string]$os.Caption } else { '' }
    os_version = if ($os) { [string]$os.Version } else { '' }
    build = if ($os) { [string]$os.BuildNumber } else { '' }
    architecture = if ($os) { [string]$os.OSArchitecture } else { '' }
    edition_id = $editionId
    hypervisor_present = $hypervisorPresent
    hyperv_service = $hyperVService
    hyperv_cmdlets_missing = @($missingHyperVCmdlets)
    virtualization_firmware_enabled = $virtFirmware
    slat_supported = $slat
    errors = @($errors)
}
$out | ConvertTo-Json -Depth 4 -Compress
""".replace("__HYPERV_CMDLETS__", ", ".join(f"'{name}'" for name in HYPERV_REQUIRED_CMDLETS))

_HYPERV_EDITIONS = {
    "professional",
    "professionaln",
    "professionalworkstation",
    "professionalworkstationn",
    "enterprise",
    "enterprisen",
    "enterprises",
    "enterprisesn",
    "education",
    "educationn",
    "serverstandard",
    "serverstandardcore",
    "serverdatacenter",
    "serverdatacentercore",
}
_NON_HYPERV_EDITIONS = {
    "core",
    "coren",
    "coresinglelanguage",
    "corecountryspecific",
    "coreconnected",
    "coreconnectedn",
    "iotcore",
}
_SERVICE_STATES = {"Running", "Stopped", "Paused", "StartPending", "StopPending", "NotInstalled", "Unknown"}


@dataclass(frozen=True)
class HostCapabilities:
    """Read-only host facts for compatibility checks and the report."""

    collected_at: str
    is_windows: bool
    is_64bit: bool
    powershell_available: bool
    is_admin: bool
    os_caption: str
    os_version: str
    build: str
    architecture: str
    edition_id: str
    hypervisor_present: bool
    hyperv_service: str
    virtualization_firmware_enabled: bool | None
    slat_supported: bool | None
    hyperv_cmdlets_missing: tuple[str, ...] | None = None
    errors: tuple[str, ...] = ()
    mock: bool = False

    @property
    def os_display(self) -> str:
        caption = self.os_caption or ("Windows" if self.is_windows else platform.system() or "Unknown OS")
        details: list[str] = []
        if self.build:
            details.append(f"build {self.build}")
        if self.architecture:
            details.append(self.architecture)
        if details:
            return f"{caption} ({', '.join(details)})"
        return caption

    @property
    def edition_supports_hyperv(self) -> bool | None:
        key = self.edition_id.strip().lower()
        if key in _HYPERV_EDITIONS:
            return True
        if key in _NON_HYPERV_EDITIONS:
            return False
        return None

    @property
    def hyperv_installed(self) -> bool:
        return self.hyperv_service in {"Running", "Stopped", "Paused", "StartPending", "StopPending"}

    @property
    def hyperv_running(self) -> bool:
        return self.hyperv_service == "Running"

    @property
    def hyperv_cmdlets_ready(self) -> bool:
        return self.hyperv_cmdlets_missing == ()

    @property
    def windows_build_supported(self) -> bool:
        """Windows 10 (build 10240) or newer. Unknown builds are not rejected."""
        try:
            return int(self.build) >= 10240 if self.build else True
        except (TypeError, ValueError):
            return True

    @property
    def cpu_virtualization_ready(self) -> bool:
        """False only when firmware virtualization or SLAT is explicitly unavailable.

        When a hypervisor is already present, Win32_Processor can report
        VirtualizationFirmwareEnabled=False even on a healthy Hyper-V host, so
        the running hypervisor takes precedence over that legacy flag.
        """
        if self.hypervisor_present:
            return True
        return self.virtualization_firmware_enabled is not False and self.slat_supported is not False

    @property
    def vtpm_host_ready(self) -> bool:
        """Whether the exported vTPM plan can run now without host changes first.

        A missing cmdlet result (None) means the cmdlets were not checked, so the
        host is not reported ready. Explicitly disabled CPU virtualization or
        SLAT blocks Hyper-V guests and is also reported as not ready.
        """
        return (
            self.is_windows
            and self.powershell_available
            and self.windows_build_supported
            and self.hyperv_running
            and self.edition_supports_hyperv is True
            and self.hyperv_cmdlets_missing == ()
            and self.cpu_virtualization_ready
        )

    @property
    def summary(self) -> str:
        return (
            f"OS: {self.os_display}; edition={self.edition_id or 'unknown'}; "
            f"PowerShell={'yes' if self.powershell_available else 'no'}; "
            f"admin={'yes' if self.is_admin else 'no'}; "
            f"Hyper-V={self.hyperv_service}; hypervisor={'yes' if self.hypervisor_present else 'no'}"
        )


def _text(value: Any, limit: int = 160) -> str:
    text = " ".join(str(value if value is not None else "").split())
    return text[:limit]


def _bool_or_none(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if value is None:
        return None
    text = str(value).strip().lower()
    if text in {"true", "1"}:
        return True
    if text in {"false", "0"}:
        return False
    return None


def _error_list(value: Any) -> tuple[str, ...]:
    items = value if isinstance(value, list) else ([value] if isinstance(value, str) else [])
    return tuple(_text(item, 240) for item in items if _text(item))


def normalize_capability_payload(payload: dict[str, Any]) -> HostCapabilities:
    """Pure parser for the CAPABILITY_SCRIPT JSON (testable without PowerShell)."""
    if not isinstance(payload, dict):
        raise ProviderError("The capability provider returned an unexpected value.")
    service = _text(payload.get("hyperv_service")) or "Unknown"
    if service not in _SERVICE_STATES:
        service = "Unknown"
    raw_missing_cmdlets = payload.get("hyperv_cmdlets_missing")
    if isinstance(raw_missing_cmdlets, list):
        missing_cmdlets: tuple[str, ...] | None = tuple(
            name for name in (_text(item, 80) for item in raw_missing_cmdlets) if name
        )
    else:
        missing_cmdlets = None
    return HostCapabilities(
        collected_at=_text(payload.get("collected_at")) or utc_now(),
        is_windows=True,
        is_64bit=bool(_bool_or_none(payload.get("is_64bit"))),
        powershell_available=True,
        is_admin=bool(_bool_or_none(payload.get("is_admin"))),
        os_caption=_text(payload.get("os_caption"), 100),
        os_version=_text(payload.get("os_version"), 40),
        build=_text(payload.get("build"), 40),
        architecture=_text(payload.get("architecture"), 40),
        edition_id=_text(payload.get("edition_id"), 60),
        hypervisor_present=bool(_bool_or_none(payload.get("hypervisor_present"))),
        hyperv_service=service,
        virtualization_firmware_enabled=_bool_or_none(payload.get("virtualization_firmware_enabled")),
        slat_supported=_bool_or_none(payload.get("slat_supported")),
        hyperv_cmdlets_missing=missing_cmdlets,
        errors=_error_list(payload.get("errors")),
        mock=False,
    )


def vtpm_readiness_reason(host: HostCapabilities) -> str:
    """Plain-language reason why the vTPM plan is or is not ready on this host."""
    if host.vtpm_host_ready:
        return (
            "Hyper-V is running with the required PowerShell cmdlets. "
            "The exported vTPM plan can run on this host."
        )
    if not host.is_windows:
        return "Virtual TPM provisioning needs a Windows host with Hyper-V."
    if not host.powershell_available:
        return "Windows PowerShell is not available, so host readiness could not be checked."
    if not host.windows_build_supported:
        return "This Windows build is older than Windows 10. Hyper-V vTPM export needs Windows 10 or newer."
    if host.edition_supports_hyperv is False:
        return (
            "This Windows edition does not include Hyper-V. The vTPM plan stays in the profile and export; "
            "run the exported script on a Pro, Enterprise, Education, or Server host. "
            "There is no supported Hyper-V alternative on Windows Home."
        )
    if host.edition_supports_hyperv is None:
        return (
            "The Windows edition could not be confirmed as supporting Hyper-V "
            f"(edition: {host.edition_id or 'unknown'}). The vTPM plan stays in the profile and export; "
            "run the exported script on a Pro, Enterprise, Education, or Server host."
        )
    if not host.hyperv_installed:
        return (
            "Hyper-V is not installed on this host. The vTPM plan stays in the profile and export; "
            "enable Hyper-V before you run the exported script."
        )
    if host.hyperv_service != "Running":
        return (
            f"Hyper-V is installed, but its management service is not running (state: {host.hyperv_service}). "
            "Start the Hyper-V Virtual Machine Management service (vmms) before you run the exported script."
        )
    if host.hyperv_cmdlets_missing is None:
        return (
            "Hyper-V is running, but the required PowerShell cmdlets were not checked. "
            "Refresh host checks before you run the exported script."
        )
    if host.hyperv_cmdlets_missing:
        return (
            "Hyper-V is running, but required PowerShell cmdlets are missing: "
            f"{', '.join(host.hyperv_cmdlets_missing)}. "
            "Install the Hyper-V management tools before you run the exported script."
        )
    if host.virtualization_firmware_enabled is False:
        return "CPU virtualization is disabled in firmware (BIOS/UEFI). Enable it before running Hyper-V."
    if host.slat_supported is False:
        return "Second Level Address Translation (SLAT) is not reported by this CPU. Hyper-V needs SLAT."
    return "Hyper-V is not ready on this host. The vTPM plan stays in the profile and export."


def fallback_capabilities(message: str) -> HostCapabilities:
    """Best-effort host facts when PowerShell or CIM is unavailable."""
    return HostCapabilities(
        collected_at=utc_now(),
        is_windows=sys.platform == "win32",
        is_64bit=platform.machine().lower() in {"amd64", "x86_64", "arm64", "aarch64"},
        powershell_available=False,
        is_admin=False,
        os_caption=platform.platform(),
        os_version=platform.version(),
        build="",
        architecture=platform.machine(),
        edition_id="",
        hypervisor_present=False,
        hyperv_service="Unknown",
        virtualization_firmware_enabled=None,
        slat_supported=None,
        errors=(message,),
        mock=False,
    )


class CapabilityProvider(Protocol):
    def collect(self) -> HostCapabilities:  # pragma: no cover - protocol
        ...


class WindowsCapabilityProvider:
    """Query the real host without making changes."""

    def __init__(self, runner: CommandRunner | None = None, *, timeout: float = 25.0) -> None:
        self._runner = runner
        self._timeout = timeout

    def collect(self) -> HostCapabilities:
        try:
            payload = run_powershell_json(CAPABILITY_SCRIPT, runner=self._runner, timeout=self._timeout)
            return normalize_capability_payload(payload)
        except ProviderError as exc:
            return fallback_capabilities(str(exc))
        except Exception as exc:  # Defensive: never crash the interface.
            return fallback_capabilities(f"Host capability check failed: {type(exc).__name__}")


class MockCapabilityProvider:
    """Fake host facts for tests and isolated UI runs.

    The mock host is Windows 11 Pro without Hyper-V installed, which exercises
    the "profile works, vTPM needs setup" compatibility path.
    """

    def __init__(
        self,
        *,
        hyperv_service: str = "NotInstalled",
        hyperv_cmdlets_missing: tuple[str, ...] | None = None,
    ) -> None:
        self._service = hyperv_service
        if hyperv_cmdlets_missing is None:
            self._missing_cmdlets = HYPERV_REQUIRED_CMDLETS if hyperv_service == "NotInstalled" else ()
        else:
            self._missing_cmdlets = tuple(hyperv_cmdlets_missing)

    def collect(self) -> HostCapabilities:
        return HostCapabilities(
            collected_at=utc_now(),
            is_windows=True,
            is_64bit=True,
            powershell_available=True,
            is_admin=False,
            os_caption="Microsoft Windows 11 Pro (mock host)",
            os_version="10.0",
            build="26100",
            architecture="64-bit",
            edition_id="Professional",
            hypervisor_present=self._service == "Running",
            hyperv_service=self._service,
            virtualization_firmware_enabled=True,
            slat_supported=True,
            hyperv_cmdlets_missing=self._missing_cmdlets,
            errors=(),
            mock=True,
        )
