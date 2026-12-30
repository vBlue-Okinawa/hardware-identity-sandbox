"""Compatibility and isolation checks for the host and the selected profile."""

from __future__ import annotations

from dataclasses import dataclass

from .capabilities import HYPERV_REQUIRED_CMDLETS, HostCapabilities, vtpm_readiness_reason
from .inventory import PhysicalSnapshot
from .models import (
    HardwareProfile,
    normalize_identifier,
    simulated_values,
    validate_profile,
)

PASS = "PASS"
WARN = "WARN"
FAIL = "FAIL"
INFO = "INFO"


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    area: str  # "Host", "Profile", "Virtual TPM" or "Isolation"
    title: str
    status: str  # PASS, WARN, FAIL or INFO
    detail: str


def _short(text: str, limit: int = 210) -> str:
    compact = " ".join(text.split())
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1].rstrip() + "…"


def summarize_checks(checks: list[CheckResult]) -> dict[str, int]:
    counts = {PASS: 0, WARN: 0, FAIL: 0, INFO: 0}
    for check in checks:
        counts[check.status] = counts.get(check.status, 0) + 1
    return counts


def overall_status(checks: list[CheckResult]) -> tuple[str, str]:
    """Return (status, label) for the compatibility summary strip."""
    counts = summarize_checks(checks)
    if counts.get(FAIL, 0):
        return FAIL, "Action needed"
    if counts.get(WARN, 0):
        return WARN, "Works with limits"
    return PASS, "All checks passed"


def _host_checks(host: HostCapabilities) -> list[CheckResult]:
    checks: list[CheckResult] = []
    prefix = "Mock host: " if host.mock else ""

    if not host.is_windows:
        checks.append(
            CheckResult(
                "host_os",
                "Host",
                "Windows host",
                FAIL,
                f"{prefix}This app targets Windows. Detected: {host.os_display}.",
            )
        )
        checks.append(
            CheckResult(
                "host_powershell",
                "Host",
                "PowerShell queries",
                FAIL,
                "Windows PowerShell is required to read CIM/WMI data.",
            )
        )
        checks.append(
            CheckResult(
                "host_hyperv",
                "Host",
                "Hyper-V platform",
                WARN,
                "Hyper-V checks apply only to Windows Pro, Enterprise, Education and Server hosts.",
            )
        )
        checks.append(
            CheckResult(
                "host_admin",
                "Host",
                "Administrator rights",
                INFO,
                "The app makes no host changes, so it does not need administrator rights.",
            )
        )
        return checks

    if not host.windows_build_supported:
        checks.append(
            CheckResult(
                "host_os",
                "Host",
                "Windows host",
                WARN,
                f"{prefix}{host.os_display}. Hyper-V vTPM export needs Windows 10 or newer; "
                "the in-app sandbox still works.",
            )
        )
    else:
        checks.append(
            CheckResult(
                "host_os",
                "Host",
                "Windows host",
                PASS,
                f"{prefix}{host.os_display}.",
            )
        )
    if host.powershell_available:
        checks.append(
            CheckResult(
                "host_powershell",
                "Host",
                "PowerShell queries",
                PASS,
                "Windows PowerShell is available for read-only CIM/WMI queries.",
            )
        )
    else:
        detail = "Windows PowerShell is not available; physical identifiers cannot be read."
        if host.errors:
            detail += f" {host.errors[0]}"
        checks.append(
            CheckResult("host_powershell", "Host", "PowerShell queries", FAIL, _short(detail))
        )

    if host.edition_supports_hyperv is False:
        checks.append(
            CheckResult(
                "host_hyperv",
                "Host",
                "Hyper-V platform",
                WARN,
                "This Windows edition does not include Hyper-V. Virtual TPM export needs "
                "Windows Pro, Enterprise, Education or Server.",
            )
        )
    elif not host.hyperv_installed:
        if host.edition_supports_hyperv is True:
            detail = "Hyper-V is not installed. Enable the Hyper-V feature before running the exported vTPM script."
        else:
            detail = "Hyper-V status could not be fully checked on this host."
        checks.append(
            CheckResult("host_hyperv", "Host", "Hyper-V platform", WARN, detail)
        )
    elif host.hyperv_service != "Running":
        checks.append(
            CheckResult(
                "host_hyperv",
                "Host",
                "Hyper-V platform",
                WARN,
                f"Hyper-V is installed, but its management service is not running (state: {host.hyperv_service}). "
                "Start the Hyper-V Virtual Machine Management service (vmms) before running the exported vTPM script.",
            )
        )
    elif host.hyperv_cmdlets_missing is None:
        checks.append(
            CheckResult(
                "host_hyperv",
                "Host",
                "Hyper-V platform",
                WARN,
                "Hyper-V is running, but the required PowerShell cmdlets were not checked. "
                "Refresh host checks before relying on the vTPM plan.",
            )
        )
    elif host.hyperv_cmdlets_missing:
        checks.append(
            CheckResult(
                "host_hyperv",
                "Host",
                "Hyper-V platform",
                WARN,
                _short(
                    "Hyper-V is running, but required PowerShell cmdlets are missing: "
                    f"{', '.join(host.hyperv_cmdlets_missing)}. "
                    "Install the Hyper-V management tools before running the exported vTPM script."
                ),
            )
        )
    elif not host.vtpm_host_ready:
        # Covers CPU virtualization/SLAT, old builds, unknown editions, missing
        # PowerShell and non-Windows hosts: never PASS unless the vTPM plan is
        # actually ready on this host.
        checks.append(
            CheckResult(
                "host_hyperv",
                "Host",
                "Hyper-V platform",
                WARN,
                _short(vtpm_readiness_reason(host)),
            )
        )
    else:
        checks.append(
            CheckResult(
                "host_hyperv",
                "Host",
                "Hyper-V platform",
                PASS,
                f"The Hyper-V management service is running and all {len(HYPERV_REQUIRED_CMDLETS)} "
                "required PowerShell cmdlets are available.",
            )
        )

    if host.is_admin:
        admin_detail = (
            "Administrator session detected. The app still makes no host changes; only an exported "
            "script run by you can create a VM."
        )
    else:
        admin_detail = (
            "The app is read-only and needs no administrator rights. Run an exported bundle as "
            "administrator to create the Hyper-V VM."
        )
    checks.append(CheckResult("host_admin", "Host", "Administrator rights", INFO, admin_detail))
    return checks


def _profile_checks(
    profile: HardwareProfile | None,
    inventory: PhysicalSnapshot | None,
    host: HostCapabilities | None,
) -> list[CheckResult]:
    checks: list[CheckResult] = []
    if profile is None:
        checks.append(
            CheckResult(
                "profile_none",
                "Profile",
                "Simulated profile",
                INFO,
                "No simulated profile is selected. Generate a profile to check its identifiers and vTPM plan.",
            )
        )
        return checks

    issues = validate_profile(profile)
    errors = [issue for issue in issues if issue.severity == "error"]
    if errors:
        checks.append(
            CheckResult(
                "profile_format",
                "Profile",
                "Identifier format",
                FAIL,
                _short(" ".join(issue.message for issue in errors)),
            )
        )
    else:
        checks.append(
            CheckResult(
                "profile_format",
                "Profile",
                "Identifier format",
                PASS,
                "All simulated identifiers use valid formats and contain no duplicates.",
            )
        )

    # Explicit distinctness check against physical values that are available.
    physical_by_token: dict[str, str] = {}
    if inventory is not None:
        for row in inventory.rows:
            if not row.available or not row.value:
                continue
            token = normalize_identifier(row.value)
            if token:
                physical_by_token.setdefault(token, row.label)
    collisions: list[str] = []
    for label, value in simulated_values(profile):
        physical_label = physical_by_token.get(normalize_identifier(value))
        if physical_label is not None:
            collisions.append(f"{label} matches physical '{physical_label}'")
    if collisions:
        checks.append(
            CheckResult(
                "profile_distinct",
                "Profile",
                "Distinct from hardware",
                FAIL,
                _short("; ".join(collisions) + ". Generate a new profile."),
            )
        )
    elif inventory is None or not physical_by_token:
        checks.append(
            CheckResult(
                "profile_distinct",
                "Profile",
                "Distinct from hardware",
                INFO,
                "Physical inventory is unavailable, so distinctness could not be checked.",
            )
        )
    else:
        source = "mock physical inventory" if inventory.mock else "physical identifiers"
        suffix = (
            " Some physical values were unavailable."
            if inventory.health != "ok" and not inventory.mock
            else ""
        )
        checks.append(
            CheckResult(
                "profile_distinct",
                "Profile",
                "Distinct from hardware",
                PASS,
                f"All simulated values differ from the available {source}.{suffix}",
            )
        )

    tpm_errors = [issue.message for issue in errors if issue.field.startswith("tpm")]
    if not profile.tpm.enabled:
        checks.append(
            CheckResult(
                "profile_tpm",
                "Virtual TPM",
                "Virtual TPM plan",
                INFO,
                "Virtual TPM is disabled for this profile. The exported VM script will not configure a vTPM.",
            )
        )
    elif tpm_errors:
        checks.append(
            CheckResult(
                "profile_tpm",
                "Virtual TPM",
                "Virtual TPM plan",
                FAIL,
                _short(" ".join(tpm_errors)),
            )
        )
    elif host is not None and host.vtpm_host_ready:
        checks.append(
            CheckResult(
                "profile_tpm",
                "Virtual TPM",
                "Virtual TPM plan",
                PASS,
                "Hyper-V Generation 2 virtual TPM 2.0 with a certificate key protector is ready in the export plan.",
            )
        )
    else:
        detail = "The sandbox still works; the vTPM export is not ready on this host."
        if host is not None:
            detail += " " + _short(vtpm_readiness_reason(host), 240)
        else:
            detail += " Host checks have not completed yet."
        checks.append(
            CheckResult(
                "profile_tpm",
                "Virtual TPM",
                "Virtual TPM plan",
                WARN,
                _short(detail),
            )
        )

    checks.append(
        CheckResult(
            "isolation_scope",
            "Isolation",
            "Scope of simulation",
            INFO,
            "Host firmware, TPM and Windows identifiers are never changed. Export applies static MACs and vTPM "
            "inside a new isolated VM; other simulated values are app data only and appear only in the exported manifest. Hyper-V export is unverified.",
        )
    )
    return checks


def build_compatibility_report(
    host: HostCapabilities | None,
    inventory: PhysicalSnapshot | None,
    profile: HardwareProfile | None,
) -> list[CheckResult]:
    """Build the complete check list. Safe to call before checks have run."""
    checks = _host_checks(host) if host is not None else [
        CheckResult(
            "host_pending",
            "Host",
            "Host checks",
            INFO,
            "Host checks have not completed yet. Use Run checks or wait a moment.",
        )
    ]
    checks.extend(_profile_checks(profile, inventory, host))
    return checks
