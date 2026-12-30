"""Read-only physical hardware inventory through Windows CIM/WMI.

The provider runs one PowerShell query script and never writes to the system.
All raw identifiers stay in memory for display; logs record only counts and
availability.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any, Iterable, Protocol

from .errors import ProviderError
from .models import utc_now
from .powershell import CommandRunner, run_powershell_json

INVENTORY_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
$errors = New-Object System.Collections.ArrayList
function Get-CimSafe {
    param([string]$Class, [string]$Namespace = 'root/cimv2')
    try {
        return @(Get-CimInstance -Namespace $Namespace -ClassName $Class -ErrorAction Stop)
    } catch {
        [void]$errors.Add(("{0}: {1}" -f $Class, $_.Exception.Message))
        return @()
    }
}
$classes = [ordered]@{}
$classes['Win32_ComputerSystemProduct'] = @(Get-CimSafe 'Win32_ComputerSystemProduct')
$classes['Win32_BaseBoard'] = @(Get-CimSafe 'Win32_BaseBoard')
$classes['Win32_BIOS'] = @(Get-CimSafe 'Win32_BIOS')
$classes['Win32_DiskDrive'] = @(Get-CimSafe 'Win32_DiskDrive')
$classes['Win32_NetworkAdapter'] = @(Get-CimSafe 'Win32_NetworkAdapter')
$classes['Win32_ComputerSystem'] = @(Get-CimSafe 'Win32_ComputerSystem')
$classes['Win32_Tpm'] = @(Get-CimSafe 'Win32_Tpm' 'root/cimv2/Security/MicrosoftTpm')
$machineGuid = $null
try {
    $machineGuid = [string](Get-ItemProperty -Path 'HKLM:\SOFTWARE\Microsoft\Cryptography' -Name MachineGuid -ErrorAction Stop).MachineGuid
} catch {
    [void]$errors.Add(("MachineGuid: {0}" -f $_.Exception.Message))
}
$out = [ordered]@{
    provider = 'windows-cim'
    collected_at = (Get-Date).ToUniversalTime().ToString('o')
    classes = $classes
    machine_guid = $machineGuid
    errors = @($errors)
}
$out | ConvertTo-Json -Depth 6 -Compress
"""

_PLACEHOLDERS = {
    "",
    "to be filled by o.e.m.",
    "to be filled by oem",
    "default string",
    "system serial number",
    "none",
    "not specified",
    "not available",
    "unknown",
    "0",
    "00000000-0000-0000-0000-000000000000",
    "ffffffff-ffff-ffff-ffff-ffffffffffff",
    "03000200-0400-0500-0006-000700080009",
}
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_HEX_ONLY_RE = re.compile(r"^[0\-]+$")
_MAX_VALUE = 256


@dataclass(frozen=True)
class PhysicalRow:
    """One read-only physical identifier row for display."""

    key: str
    label: str
    value: str
    source: str
    available: bool


@dataclass(frozen=True)
class PhysicalSnapshot:
    """Normalized, read-only view of the host's physical identifiers."""

    collected_at: str
    rows: tuple[PhysicalRow, ...]
    health: str  # "ok", "partial" or "error"
    errors: tuple[str, ...] = ()
    mock: bool = False

    @property
    def usable_values(self) -> list[str]:
        """Values that are real identifiers (used to keep simulated values distinct)."""
        return [row.value for row in self.rows if row.available and row.value]

    def by_key(self, key: str) -> PhysicalRow | None:
        for row in self.rows:
            if row.key == key:
                return row
        return None


class InventoryProvider(Protocol):
    def collect(self) -> PhysicalSnapshot:  # pragma: no cover - protocol
        ...


def _clean(value: Any) -> str:
    if value is None:
        return ""
    text = str(value).replace("\r", " ").replace("\n", " ")
    text = _CONTROL_RE.sub(" ", text)
    return " ".join(text.split())[:_MAX_VALUE]


def _usable(value: str) -> bool:
    if not value:
        return False
    lowered = value.strip().lower()
    if lowered in _PLACEHOLDERS:
        return False
    if _HEX_ONLY_RE.match(value.strip()):
        return False
    return True


def _records(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, dict):
        return [value]
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    return []


def _first(records: Iterable[dict[str, Any]], predicate) -> dict[str, Any] | None:
    for record in records:
        if predicate(record):
            return record
    return None


def _normalize_uuid(value: str) -> str:
    text = value.strip().strip("{}").strip()
    try:
        return str(uuid.UUID(text)).upper()
    except (ValueError, AttributeError):
        return text.upper()


def _normalize_mac(value: str) -> str:
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", value).upper()
    if len(cleaned) == 12:
        return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    return value.strip().upper()


def _truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1", "yes"}


def _error_list(value: Any) -> tuple[str, ...]:
    if isinstance(value, str):
        raw_items: list[Any] = [value]
    elif isinstance(value, list):
        raw_items = value
    else:
        raw_items = []
    errors: list[str] = []
    for item in raw_items:
        text = _clean(item)
        if text:
            errors.append(text[:300])
    return tuple(errors)


def normalize_inventory_payload(payload: dict[str, Any]) -> PhysicalSnapshot:
    """Turn the JSON from INVENTORY_SCRIPT into a PhysicalSnapshot.

    Kept as a pure function so tests can use mock CIM payloads without Windows.
    """
    if not isinstance(payload, dict):
        raise ProviderError("The inventory provider returned an unexpected value.")
    classes = payload.get("classes")
    if not isinstance(classes, dict):
        classes = {}
    errors = list(_error_list(payload.get("errors")))

    rows: list[PhysicalRow] = []

    def add(key: str, label: str, raw: Any, source: str) -> None:
        value = _clean(raw)
        available = _usable(value)
        rows.append(PhysicalRow(key, label, value if available else "", source, available))

    products = _records(classes.get("Win32_ComputerSystemProduct"))
    boards = _records(classes.get("Win32_BaseBoard"))
    bios_list = _records(classes.get("Win32_BIOS"))
    disks = _records(classes.get("Win32_DiskDrive"))
    adapters = _records(classes.get("Win32_NetworkAdapter"))
    systems = _records(classes.get("Win32_ComputerSystem"))
    tpm_list = _records(classes.get("Win32_Tpm"))

    product = _first(products, lambda r: _usable(_clean(r.get("UUID")))) or (products[0] if products else None)
    board = _first(boards, lambda r: _usable(_clean(r.get("SerialNumber")))) or (boards[0] if boards else None)
    bios = _first(bios_list, lambda r: _usable(_clean(r.get("SerialNumber")))) or (bios_list[0] if bios_list else None)
    system = _first(systems, lambda r: _usable(_clean(r.get("Name")))) or (systems[0] if systems else None)

    add(
        "board_serial",
        "Motherboard serial",
        board.get("SerialNumber") if board else None,
        "Win32_BaseBoard.SerialNumber",
    )
    uuid_raw = _clean(product.get("UUID")) if product else ""
    add(
        "smbios_uuid",
        "SMBIOS UUID",
        _normalize_uuid(uuid_raw) if uuid_raw else None,
        "Win32_ComputerSystemProduct.UUID",
    )
    add(
        "bios_serial",
        "BIOS serial",
        bios.get("SerialNumber") if bios else None,
        "Win32_BIOS.SerialNumber",
    )

    for index, disk in enumerate(disks):
        model = _clean(disk.get("Model"))[:48]
        label = f"Storage {index}"
        source_index = _clean(disk.get("Index")) or str(index)
        source = f"Win32_DiskDrive[{source_index}].SerialNumber" + (f" ({model})" if model else "")
        add(f"storage_{index}", label, disk.get("SerialNumber"), source)

    def _is_physical_adapter(adapter: dict[str, Any]) -> bool:
        flag = adapter.get("PhysicalAdapter")
        return flag is None or _truthy(flag)

    mac_adapters = [a for a in adapters if _usable(_clean(a.get("MACAddress")))]
    physical_macs = [a for a in mac_adapters if _is_physical_adapter(a)]
    selected = physical_macs if physical_macs else mac_adapters
    seen_macs: set[str] = set()
    mac_index = 0
    for adapter in selected:
        mac = _clean(adapter.get("MACAddress"))
        if not mac or not _usable(mac):
            continue
        key = _normalize_mac(mac)
        if key in seen_macs:
            continue
        seen_macs.add(key)
        description = _clean(adapter.get("NetConnectionID")) or _clean(adapter.get("Name")) or "Adapter"
        description = description[:48]
        rows.append(
            PhysicalRow(
                f"mac_{mac_index}",
                f"MAC address {mac_index}",
                _normalize_mac(mac),
                "Win32_NetworkAdapter.MACAddress" + (f" ({description})" if description else ""),
                True,
            )
        )
        mac_index += 1

    add(
        "machine_id",
        "Machine ID",
        payload.get("machine_guid"),
        "Registry: HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid",
    )
    add(
        "computer_name",
        "Computer name",
        system.get("Name") if system else None,
        "Win32_ComputerSystem.Name",
    )

    tpm_text = "Not detected"
    tpm_available = True
    any_class_data = any(_records(value) for value in classes.values() if isinstance(classes, dict))
    if tpm_list:
        tpm = tpm_list[0]
        parts = ["Present"]
        enabled = tpm.get("IsEnabled_InitialValue")
        if enabled is not None:
            parts.append("enabled" if _truthy(enabled) else "disabled")
        spec = _clean(tpm.get("SpecVersion"))
        if spec:
            parts.append(f"spec {spec}")
        tpm_text = " | ".join(parts)
    elif any(error.startswith("Win32_Tpm:") for error in errors) or (errors and not any_class_data):
        tpm_text = "Not available (query failed)"
        tpm_available = False
    rows.append(
        PhysicalRow(
            "physical_tpm",
            "Physical TPM",
            tpm_text,
            "Win32_Tpm",
            tpm_available,
        )
    )

    identifier_rows = [row for row in rows if row.key != "physical_tpm"]
    available_count = sum(1 for row in identifier_rows if row.available)
    if available_count == 0:
        health = "error" if errors else "partial"
    elif errors or any(not row.available for row in identifier_rows):
        health = "partial"
    else:
        health = "ok"

    return PhysicalSnapshot(
        collected_at=_clean(payload.get("collected_at")) or utc_now(),
        rows=tuple(rows),
        health=health,
        errors=tuple(errors),
        mock=False,
    )


def unavailable_snapshot(message: str) -> PhysicalSnapshot:
    """Return an all-unavailable snapshot after a total provider failure."""
    rows = (
        PhysicalRow("board_serial", "Motherboard serial", "", "Win32_BaseBoard.SerialNumber", False),
        PhysicalRow("smbios_uuid", "SMBIOS UUID", "", "Win32_ComputerSystemProduct.UUID", False),
        PhysicalRow("bios_serial", "BIOS serial", "", "Win32_BIOS.SerialNumber", False),
        PhysicalRow("storage_0", "Storage 0", "", "Win32_DiskDrive.SerialNumber", False),
        PhysicalRow("mac_0", "MAC address", "", "Win32_NetworkAdapter.MACAddress", False),
        PhysicalRow(
            "machine_id",
            "Machine ID",
            "",
            "Registry: HKLM\\SOFTWARE\\Microsoft\\Cryptography\\MachineGuid",
            False,
        ),
        PhysicalRow("computer_name", "Computer name", "", "Win32_ComputerSystem.Name", False),
        PhysicalRow("physical_tpm", "Physical TPM", "Not available", "Win32_Tpm", False),
    )
    return PhysicalSnapshot(
        collected_at=utc_now(),
        rows=rows,
        health="error",
        errors=(message,),
        mock=False,
    )


class WindowsInventoryProvider:
    """Collect the real physical inventory. Read-only by construction."""

    def __init__(self, runner: CommandRunner | None = None, *, timeout: float = 35.0) -> None:
        self._runner = runner
        self._timeout = timeout

    def collect(self) -> PhysicalSnapshot:
        try:
            payload = run_powershell_json(INVENTORY_SCRIPT, runner=self._runner, timeout=self._timeout)
            return normalize_inventory_payload(payload)
        except ProviderError as exc:
            return unavailable_snapshot(str(exc))
        except Exception as exc:  # Defensive: a provider failure must not crash the app.
            return unavailable_snapshot(f"Physical inventory failed: {type(exc).__name__}")


class MockInventoryProvider:
    """Deterministic fake physical data for tests, demos and UI development."""

    def collect(self) -> PhysicalSnapshot:
        rows = (
            PhysicalRow("board_serial", "Motherboard serial", "PHY-MB-4D9A2C71E0B8", "Mock: Win32_BaseBoard.SerialNumber", True),
            PhysicalRow("smbios_uuid", "SMBIOS UUID", "1C0FFEE0-1234-4ABC-9DEF-0A1B2C3D4E5F", "Mock: Win32_ComputerSystemProduct.UUID", True),
            PhysicalRow("bios_serial", "BIOS serial", "PHY-BIOS-77A1C0DE", "Mock: Win32_BIOS.SerialNumber", True),
            PhysicalRow("storage_0", "Storage 0", "PHY-DISK-0A1B2C3D4E5F", "Mock: Win32_DiskDrive[0].SerialNumber (Mock NVMe 1 TB)", True),
            PhysicalRow("storage_1", "Storage 1", "PHY-DISK-6F7E8D9C0B1A", "Mock: Win32_DiskDrive[1].SerialNumber (Mock SATA SSD 512 GB)", True),
            PhysicalRow("mac_0", "MAC address 0", "A4:5E:60:11:22:33", "Mock: Win32_NetworkAdapter.MACAddress (Ethernet)", True),
            PhysicalRow("mac_1", "MAC address 1", "A4:5E:60:44:55:66", "Mock: Win32_NetworkAdapter.MACAddress (Wi-Fi)", True),
            PhysicalRow("machine_id", "Machine ID", "5EEDF00D-AAAA-4BBB-8CCC-1234567890AB", "Mock: MachineGuid", True),
            PhysicalRow("computer_name", "Computer name", "LAB-HOST-01", "Mock: Win32_ComputerSystem.Name", True),
            PhysicalRow("physical_tpm", "Physical TPM", "Not present (mock host)", "Win32_Tpm (mock)", True),
        )
        return PhysicalSnapshot(
            collected_at=utc_now(),
            rows=rows,
            health="ok",
            errors=(),
            mock=True,
        )
