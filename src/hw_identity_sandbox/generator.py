"""Random generation of simulated hardware profiles."""

from __future__ import annotations

import random
import uuid
from dataclasses import replace
from typing import Iterable

from .errors import SandboxError, ValidationError
from .models import (
    HardwareProfile,
    Lifetime,
    TpmConfig,
    clean_name,
    normalize_identifier,
    simulated_values,
    utc_now,
    validate_name,
)


class ProfileGenerator:
    """Create profiles with random identifiers that do not match physical values.

    By default the generator uses ``random.SystemRandom`` (operating-system
    entropy). Tests may pass ``random.Random(seed)`` for repeatable output.
    """

    def __init__(self, rng: random.Random | None = None, max_attempts: int = 32) -> None:
        self._rng: random.Random = rng if rng is not None else random.SystemRandom()
        self._max_attempts = max(1, int(max_attempts))

    def generate(
        self,
        *,
        lifetime: Lifetime = Lifetime.TEMPORARY,
        name: str | None = None,
        tpm_enabled: bool = True,
        forbidden_values: Iterable[str] = (),
    ) -> HardwareProfile:
        """Return a new valid profile, distinct from all forbidden values."""
        if name is not None:
            name_errors = validate_name(name)
            if name_errors:
                raise ValidationError(" ".join(name_errors))
            name = clean_name(name)
        forbidden = {normalize_identifier(value) for value in forbidden_values if value}
        for _ in range(self._max_attempts):
            profile = self._build(lifetime=lifetime, name=name, tpm_enabled=tpm_enabled)
            values = [value for _, value in simulated_values(profile)]
            normalised = [normalize_identifier(value) for value in values]
            if len(set(normalised)) != len(normalised):
                continue
            if any(token in forbidden for token in normalised):
                continue
            return profile
        raise SandboxError(
            "Could not generate a simulated profile that differs from the physical identifiers. "
            "Try again."
        )

    def _build(self, *, lifetime: Lifetime, name: str | None, tpm_enabled: bool) -> HardwareProfile:
        profile_id = str(self._random_uuid())
        now = utc_now()
        storage_count = 2
        mac_count = 2
        storage = tuple(f"SIM-DISK-{self._hex12()}" for _ in range(storage_count))
        macs = tuple(self._locally_administered_mac() for _ in range(mac_count))
        board_serial = f"SIM-MB-{self._hex12()}"
        computer_name = f"SIM-PC-{self._rng.getrandbits(16):04X}"
        return HardwareProfile(
            profile_id=profile_id,
            name=name if name is not None else f"Test profile {profile_id[:4].upper()}",
            lifetime=lifetime,
            created_at=now,
            updated_at=now,
            board_serial=board_serial,
            smbios_uuid=str(self._random_uuid()).upper(),
            storage_serials=storage,
            mac_addresses=macs,
            machine_id=str(self._random_uuid()),
            computer_name=computer_name,
            tpm=TpmConfig(enabled=bool(tpm_enabled)),
        )

    def _random_uuid(self) -> uuid.UUID:
        return uuid.UUID(int=self._rng.getrandbits(128), version=4)

    def _hex12(self) -> str:
        return f"{self._rng.getrandbits(48):012X}"

    def _locally_administered_mac(self) -> str:
        # Bit 1 set = locally administered; bit 0 clear = unicast.
        first = (self._rng.randrange(0, 256) & 0xFC) | 0x02
        octets = [first] + [self._rng.randrange(0, 256) for _ in range(5)]
        return ":".join(f"{octet:02X}" for octet in octets)


def rename_profile(profile: HardwareProfile, name: str, *, updated_at: str | None = None) -> HardwareProfile:
    """Return a copy with a validated, cleaned name."""
    errors = validate_name(name)
    if errors:
        raise ValidationError(" ".join(errors))
    return replace(profile, name=clean_name(name), updated_at=updated_at or utc_now())
