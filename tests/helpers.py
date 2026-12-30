"""Shared test helpers. Tests use temporary data folders and mock providers only."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from hw_identity_sandbox.capabilities import MockCapabilityProvider
from hw_identity_sandbox.inventory import MockInventoryProvider
from hw_identity_sandbox.service import SandboxService


class TempServiceCase(unittest.TestCase):
    """Base case with a temporary data folder and automatic service cleanup."""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-test-")
        self.addCleanup(self._temp.cleanup)
        self.data_dir = Path(self._temp.name) / "data"

    def make_service(self, *, hyperv_service: str = "NotInstalled") -> SandboxService:
        service = SandboxService(
            self.data_dir,
            inventory_provider=MockInventoryProvider(),
            capability_provider=MockCapabilityProvider(hyperv_service=hyperv_service),
        )
        self.addCleanup(service.close)
        return service

    def start_service(self, *, hyperv_service: str = "NotInstalled") -> SandboxService:
        service = self.make_service(hyperv_service=hyperv_service)
        service.start()
        service.refresh_inventory()
        service.refresh_capabilities()
        return service
