"""Data models and validation rules for simulated hardware profiles."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any

from .errors import ProfileFormatError

SCHEMA_VERSION = 1

_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_BOARD_RE = re.compile(r"^SIM-MB-[0-9A-F]{12}$")
_STORAGE_RE = re.compile(r"^SIM-DISK-[0-9A-F]{12}$")
_COMPUTER_RE = re.compile(r"^SIM-PC-[0-9A-F]{4}$")
_MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")

MAX_STORAGE = 8
MAX_MACS = 8


def utc_now() -> str:
    """Return the current UTC time in a stable, sortable ISO-8601 form."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    """Parse an ISO-8601 timestamp and return an aware UTC datetime."""
    if not isinstance(value, str):
        raise ValueError("timestamp is not text")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def normalize_identifier(value: str) -> str:
    """Normalize an identifier for equality checks only (never for display)."""
    return "".join(ch for ch in str(value).upper() if ch.isalnum())


def normalize_mac(value: str) -> str:
    """Return an upper-case, colon-separated MAC address, or the cleaned input."""
    cleaned = re.sub(r"[^0-9A-Fa-f]", "", str(value)).upper()
    if len(cleaned) == 12:
        return ":".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    return str(value).strip().upper()


def clean_name(name: str) -> str:
    """Collapse whitespace in a profile name."""
    return " ".join(str(name).split())


def validate_name(name: str) -> list[str]:
    """Return name validation messages (empty when valid)."""
    if not isinstance(name, str):
        return ["Profile name must be text."]
    if _CONTROL_RE.search(name):
        return ["Profile name must not contain control characters."]
    cleaned = clean_name(name)
    if not cleaned:
        return ["Profile name cannot be empty."]
    if len(cleaned) > 64:
        return ["Profile name must be 64 characters or fewer."]
    return []


class Lifetime(str, Enum):
    """How long a simulated profile lives."""

    TEMPORARY = "temporary"
    SAVED = "saved"


@dataclass(frozen=True)
class TpmConfig:
    """Virtual TPM plan. This describes a plan; it never changes the host TPM."""

    enabled: bool = True
    backend: str = "hyper-v"
    version: str = "2.0"
    key_protector: str = "certificate"

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "backend": self.backend,
            "version": self.version,
            "key_protector": self.key_protector,
        }

    @classmethod
    def from_dict(cls, data: Any) -> "TpmConfig":
        if not isinstance(data, dict):
            raise ProfileFormatError("TPM configuration must be an object.")
        enabled = data.get("enabled")
        if not isinstance(enabled, bool):
            raise ProfileFormatError("TPM 'enabled' must be true or false.")
        backend = data.get("backend")
        version = data.get("version")
        protector = data.get("key_protector")
        if not all(isinstance(v, str) for v in (backend, version, protector)):
            raise ProfileFormatError("TPM backend, version and key_protector must be text.")
        return cls(
            enabled=enabled,
            backend=backend,
            version=version,
            key_protector=protector,
        )


@dataclass(frozen=True)
class ValidationIssue:
    severity: str  # "error" or "warning"
    field: str
    message: str


@dataclass(frozen=True)
class HardwareProfile:
    """A simulated hardware identity. It is never applied to the host."""

    profile_id: str
    name: str
    lifetime: Lifetime
    created_at: str
    updated_at: str
    board_serial: str
    smbios_uuid: str
    storage_serials: tuple[str, ...]
    mac_addresses: tuple[str, ...]
    machine_id: str
    computer_name: str
    tpm: TpmConfig = field(default_factory=TpmConfig)
    schema_version: int = SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "profile_id": self.profile_id,
            "name": self.name,
            "lifetime": self.lifetime.value,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "simulated": {
                "board_serial": self.board_serial,
                "smbios_uuid": self.smbios_uuid,
                "storage_serials": list(self.storage_serials),
                "mac_addresses": list(self.mac_addresses),
                "machine_id": self.machine_id,
                "computer_name": self.computer_name,
            },
            "tpm": self.tpm.to_dict(),
        }

    @classmethod
    def from_dict(cls, data: Any, *, strict: bool = True) -> "HardwareProfile":
        """Build a profile from stored JSON. Raises ProfileFormatError on bad data."""
        if not isinstance(data, dict):
            raise ProfileFormatError("Profile data must be an object.")
        version = data.get("schema_version")
        if version != SCHEMA_VERSION:
            raise ProfileFormatError(
                f"Unsupported profile schema version: {version!r}. Expected {SCHEMA_VERSION}."
            )
        simulated = data.get("simulated")
        if not isinstance(simulated, dict):
            raise ProfileFormatError("Profile data has no 'simulated' object.")
        try:
            lifetime = Lifetime(data.get("lifetime"))
        except ValueError as exc:
            raise ProfileFormatError("Profile lifetime must be 'temporary' or 'saved'.") from exc
        storage = simulated.get("storage_serials")
        macs = simulated.get("mac_addresses")
        if not isinstance(storage, list) or not all(isinstance(v, str) for v in storage):
            raise ProfileFormatError("'storage_serials' must be a list of text values.")
        if not isinstance(macs, list) or not all(isinstance(v, str) for v in macs):
            raise ProfileFormatError("'mac_addresses' must be a list of text values.")
        scalar_fields = (
            "profile_id",
            "name",
            "created_at",
            "updated_at",
            "board_serial",
            "smbios_uuid",
            "machine_id",
            "computer_name",
        )
        for key in scalar_fields:
            source = simulated if key in {"board_serial", "smbios_uuid", "machine_id", "computer_name"} else data
            if not isinstance(source.get(key), str):
                raise ProfileFormatError(f"Profile field '{key}' must be text.")
        profile = cls(
            profile_id=data["profile_id"],
            name=data["name"],
            lifetime=lifetime,
            created_at=data["created_at"],
            updated_at=data["updated_at"],
            board_serial=simulated["board_serial"],
            smbios_uuid=simulated["smbios_uuid"],
            storage_serials=tuple(storage),
            mac_addresses=tuple(macs),
            machine_id=simulated["machine_id"],
            computer_name=simulated["computer_name"],
            tpm=TpmConfig.from_dict(data.get("tpm")),
            schema_version=version,
        )
        if strict:
            errors = [issue.message for issue in validate_profile(profile) if issue.severity == "error"]
            if errors:
                raise ProfileFormatError("Profile data is invalid: " + " ".join(errors))
        return profile


def simulated_values(profile: HardwareProfile) -> list[tuple[str, str]]:
    """Return (label, value) pairs for every simulated identifier, in display order."""
    rows: list[tuple[str, str]] = [
        ("Motherboard serial", profile.board_serial),
        ("SMBIOS UUID", profile.smbios_uuid),
    ]
    rows.extend((f"Storage {i}", serial) for i, serial in enumerate(profile.storage_serials))
    rows.extend((f"MAC address {i}", mac) for i, mac in enumerate(profile.mac_addresses))
    rows.extend(
        [
            ("Machine ID", profile.machine_id),
            ("Computer name", profile.computer_name),
        ]
    )
    return rows


def validate_profile(profile: HardwareProfile) -> list[ValidationIssue]:
    """Validate a profile. Returns errors and warnings, never raises for bad values."""
    issues: list[ValidationIssue] = []

    def err(field_name: str, message: str) -> None:
        issues.append(ValidationIssue("error", field_name, message))

    if profile.schema_version != SCHEMA_VERSION:
        err("schema_version", f"Unsupported schema version {profile.schema_version}.")
    if not isinstance(profile.profile_id, str) or not _UUID_RE.match(profile.profile_id):
        err("profile_id", "Profile ID must be a UUID.")
    for message in validate_name(profile.name):
        err("name", message)
    if profile.lifetime not in (Lifetime.TEMPORARY, Lifetime.SAVED):
        err("lifetime", "Lifetime must be temporary or saved.")
    for field_name, value in (("created_at", profile.created_at), ("updated_at", profile.updated_at)):
        try:
            parse_utc(value)
        except (TypeError, ValueError):
            err(field_name, f"{field_name} must be an ISO-8601 UTC timestamp.")

    if not _BOARD_RE.match(profile.board_serial):
        err("board_serial", "Motherboard serial must use the SIM-MB-XXXXXXXXXXXX format.")
    if not _UUID_RE.match(profile.smbios_uuid):
        err("smbios_uuid", "SMBIOS UUID must be a valid UUID.")
    if not _UUID_RE.match(profile.machine_id):
        err("machine_id", "Machine ID must be a valid UUID.")
    if not _COMPUTER_RE.match(profile.computer_name):
        err("computer_name", "Computer name must use the SIM-PC-XXXX format.")

    if not 1 <= len(profile.storage_serials) <= MAX_STORAGE:
        err("storage_serials", f"Profile must contain 1 to {MAX_STORAGE} storage serials.")
    for serial in profile.storage_serials:
        if not _STORAGE_RE.match(serial):
            err("storage_serials", "Storage serial must use the SIM-DISK-XXXXXXXXXXXX format.")

    if not 1 <= len(profile.mac_addresses) <= MAX_MACS:
        err("mac_addresses", f"Profile must contain 1 to {MAX_MACS} MAC addresses.")
    for mac in profile.mac_addresses:
        if not _MAC_RE.match(mac):
            err("mac_addresses", "MAC address must be six upper-case hex pairs separated by colons.")
            continue
        first_octet = int(mac[:2], 16)
        if first_octet & 0x01:
            err("mac_addresses", "MAC address must be unicast (the multicast bit must be 0).")
        if not first_octet & 0x02:
            err("mac_addresses", "MAC address must be locally administered (bit 1 of the first octet set).")

    tpm = profile.tpm
    if tpm.backend != "hyper-v":
        err("tpm.backend", "Only the Hyper-V virtual TPM backend is supported.")
    if tpm.version != "2.0":
        err("tpm.version", "Virtual TPM version must be 2.0.")
    if tpm.key_protector != "certificate":
        err("tpm.key_protector", "Virtual TPM key protector must be certificate-based.")

    tokens: dict[str, str] = {}
    for label, value in simulated_values(profile):
        normalized = normalize_identifier(value)
        if normalized in tokens:
            err("simulated", f"{label} duplicates another simulated value in this profile.")
        else:
            tokens[normalized] = label
    return issues


def contains_value(profile: HardwareProfile, raw_value: str) -> tuple[str, str] | None:
    """Return (label, value) if any simulated value equals raw_value, else None."""
    target = normalize_identifier(raw_value)
    if not target:
        return None
    for label, value in simulated_values(profile):
        if normalize_identifier(value) == target:
            return label, value
    return None


def new_uuid_string() -> str:
    """Return a new random UUID as lower-case text."""
    return str(uuid.uuid4())
