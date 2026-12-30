import json
import subprocess
import unittest

from hw_identity_sandbox.capabilities import (
    MockCapabilityProvider,
    WindowsCapabilityProvider,
    fallback_capabilities,
    normalize_capability_payload,
    vtpm_readiness_reason,
)
from hw_identity_sandbox.inventory import (
    MockInventoryProvider,
    WindowsInventoryProvider,
    normalize_inventory_payload,
)
from hw_identity_sandbox.powershell import CommandResult, run_powershell_json


class FakeRunner:
    def __init__(self, result=None, raises=None):
        self.result = result
        self.raises = raises
        self.calls = []

    def run(self, args, timeout):
        self.calls.append((list(args), timeout))
        if self.raises is not None:
            raise self.raises
        return self.result


def sample_payload():
    return {
        "provider": "windows-cim",
        "collected_at": "2026-12-29T10:00:00.0000000Z",
        "machine_guid": "11111111-2222-4333-8444-555555555555",
        "classes": {
            "Win32_ComputerSystemProduct": [
                {"UUID": "{abcdef01-2345-4678-9abc-def012345678}", "Vendor": "Mock Vendor"}
            ],
            "Win32_BaseBoard": [{"SerialNumber": "MB-REAL-0001", "Product": "Mock Board"}],
            "Win32_BIOS": [{"SerialNumber": "BIOS-REAL-0002"}],
            "Win32_DiskDrive": [
                {"Index": 0, "Model": "Mock NVMe", "SerialNumber": "DISK-REAL-0003"},
                {"Index": 1, "Model": "Mock SATA", "SerialNumber": "To be filled by O.E.M."},
            ],
            "Win32_NetworkAdapter": [
                {"Name": "Mock Ethernet", "MACAddress": "AA:BB:CC:DD:EE:01", "PhysicalAdapter": True},
                {"Name": "Mock Wi-Fi", "MACAddress": "AA-BB-CC-DD-EE-02", "PhysicalAdapter": True},
                {"Name": "Virtual Switch", "MACAddress": "02:00:00:00:00:03", "PhysicalAdapter": False},
                {"Name": "Duplicate", "MACAddress": "AA:BB:CC:DD:EE:01", "PhysicalAdapter": True},
            ],
            "Win32_ComputerSystem": [{"Name": "LAB-PC"}],
            "Win32_Tpm": [{"IsEnabled_InitialValue": True, "SpecVersion": "2.0"}],
        },
        "errors": [],
    }


class InventoryTests(unittest.TestCase):
    def test_normalize_payload_builds_read_only_rows(self):
        snapshot = normalize_inventory_payload(sample_payload())
        self.assertEqual(snapshot.health, "partial")  # One disk serial is a placeholder.
        self.assertFalse(snapshot.mock)
        self.assertEqual(snapshot.errors, ())
        rows = {row.key: row for row in snapshot.rows}
        self.assertEqual(rows["board_serial"].value, "MB-REAL-0001")
        self.assertEqual(rows["smbios_uuid"].value, "ABCDEF01-2345-4678-9ABC-DEF012345678")
        self.assertEqual(rows["bios_serial"].value, "BIOS-REAL-0002")
        self.assertEqual(rows["machine_id"].value, "11111111-2222-4333-8444-555555555555")
        self.assertEqual(rows["computer_name"].value, "LAB-PC")
        self.assertTrue(rows["storage_0"].available)
        self.assertEqual(rows["storage_0"].label, "Storage 0")
        self.assertIn("Mock NVMe", rows["storage_0"].source)
        self.assertFalse(rows["storage_1"].available)
        self.assertEqual(rows["storage_1"].value, "")
        self.assertEqual(rows["physical_tpm"].value, "Present | enabled | spec 2.0")
        # Only the two physical adapters remain; duplicate and virtual adapters are excluded.
        macs = [row for row in snapshot.rows if row.key.startswith("mac_")]
        self.assertEqual([row.value for row in macs], ["AA:BB:CC:DD:EE:01", "AA:BB:CC:DD:EE:02"])

    def test_usable_values_exclude_unavailable_rows(self):
        snapshot = normalize_inventory_payload(sample_payload())
        self.assertIn("MB-REAL-0001", snapshot.usable_values)
        self.assertNotIn("", snapshot.usable_values)
        self.assertNotIn("Not available (query failed)", snapshot.usable_values)

    def test_provider_errors_mark_snapshot_partial(self):
        payload = sample_payload()
        payload["errors"] = ["Win32_BIOS: Access denied"]
        payload["classes"]["Win32_BIOS"] = []
        snapshot = normalize_inventory_payload(payload)
        rows = {row.key: row for row in snapshot.rows}
        self.assertEqual(snapshot.health, "partial")
        self.assertFalse(rows["bios_serial"].available)
        self.assertEqual(snapshot.errors, ("Win32_BIOS: Access denied",))

    def test_total_failure_is_a_clean_error_snapshot(self):
        snapshot = normalize_inventory_payload({"classes": {}, "errors": ["Win32_BaseBoard: boom"]})
        self.assertEqual(snapshot.health, "error")
        self.assertTrue(all(not row.available for row in snapshot.rows))
        self.assertEqual(snapshot.usable_values, [])

    def test_windows_provider_uses_encoded_read_only_query_and_parses_json(self):
        runner = FakeRunner(result=CommandResult(0, json.dumps(sample_payload()), ""))
        snapshot = WindowsInventoryProvider(runner=runner).collect()
        self.assertEqual(snapshot.health, "partial")
        args, timeout = runner.calls[0]
        self.assertEqual(args[0], "powershell.exe")
        self.assertIn("-NoProfile", args)
        self.assertIn("-EncodedCommand", args)
        self.assertEqual(timeout, 35.0)
        self.assertIn("-NonInteractive", args)
        self.assertNotIn("-Command", args)  # The script is passed encoded, not as an inline command.

    def test_powershell_failures_become_error_snapshots(self):
        cases = [
            CommandResult(1, "", "boom"),
            CommandResult(0, "", ""),
            CommandResult(0, "not json", ""),
        ]
        for result in cases:
            snapshot = WindowsInventoryProvider(runner=FakeRunner(result=result)).collect()
            self.assertEqual(snapshot.health, "error")
            self.assertTrue(snapshot.errors)
            self.assertRegex(snapshot.errors[0], r"PowerShell")
        timeout_runner = FakeRunner(
            raises=subprocess.TimeoutExpired(cmd="powershell.exe", timeout=1)
        )
        snapshot = WindowsInventoryProvider(runner=timeout_runner).collect()
        self.assertIn("did not respond in time", snapshot.errors[0])
        missing_runner = FakeRunner(raises=FileNotFoundError("missing"))
        snapshot = WindowsInventoryProvider(runner=missing_runner).collect()
        self.assertIn("was not found", snapshot.errors[0])

    def test_mock_inventory_is_clearly_marked(self):
        snapshot = MockInventoryProvider().collect()
        self.assertTrue(snapshot.mock)
        self.assertEqual(snapshot.health, "ok")
        self.assertTrue(any(value.startswith("PHY-MB-") for value in snapshot.usable_values))


class CapabilityTests(unittest.TestCase):
    def base_payload(self):
        return {
            "collected_at": "2026-12-29T10:00:00Z",
            "is_admin": False,
            "is_64bit": True,
            "os_caption": "Microsoft Windows 11 Pro",
            "os_version": "10.0",
            "build": "26100",
            "architecture": "64-bit",
            "edition_id": "Professional",
            "hypervisor_present": False,
            "hyperv_service": "Running",
            "hyperv_cmdlets_missing": [],
            "virtualization_firmware_enabled": True,
            "slat_supported": True,
            "errors": [],
        }

    def test_professional_with_hyperv_is_ready_for_vtpm_plan(self):
        host = normalize_capability_payload(self.base_payload())
        self.assertTrue(host.is_windows)
        self.assertTrue(host.is_64bit)
        self.assertTrue(host.powershell_available)
        self.assertTrue(host.edition_supports_hyperv)
        self.assertTrue(host.hyperv_installed)
        self.assertTrue(host.hyperv_running)
        self.assertTrue(host.hyperv_cmdlets_ready)
        self.assertTrue(host.vtpm_host_ready)
        self.assertIn("Microsoft Windows 11 Pro", host.os_display)

    def test_home_or_missing_hyperv_is_not_ready(self):
        payload = self.base_payload()
        payload["edition_id"] = "Core"
        payload["hyperv_service"] = "NotInstalled"
        host = normalize_capability_payload(payload)
        self.assertFalse(host.edition_supports_hyperv)
        self.assertFalse(host.hyperv_installed)
        self.assertFalse(host.vtpm_host_ready)

    def test_stopped_hyperv_service_is_not_ready(self):
        payload = self.base_payload()
        payload["edition_id"] = "Enterprise"
        payload["hyperv_service"] = "Stopped"
        host = normalize_capability_payload(payload)
        self.assertTrue(host.hyperv_installed)
        self.assertFalse(host.hyperv_running)
        self.assertTrue(host.hyperv_cmdlets_ready)
        self.assertFalse(host.vtpm_host_ready)

    def test_missing_hyperv_cmdlets_are_not_ready(self):
        payload = self.base_payload()
        payload["edition_id"] = "Enterprise"
        payload["hyperv_service"] = "Running"
        payload["hyperv_cmdlets_missing"] = ["New-VM", "Enable-VMTPM"]
        host = normalize_capability_payload(payload)
        self.assertTrue(host.hyperv_running)
        self.assertFalse(host.hyperv_cmdlets_ready)
        self.assertEqual(host.hyperv_cmdlets_missing, ("New-VM", "Enable-VMTPM"))
        self.assertFalse(host.vtpm_host_ready)

    def test_unchecked_cmdlets_are_not_ready(self):
        payload = self.base_payload()
        del payload["hyperv_cmdlets_missing"]
        host = normalize_capability_payload(payload)
        self.assertIsNone(host.hyperv_cmdlets_missing)
        self.assertFalse(host.hyperv_cmdlets_ready)
        self.assertFalse(host.vtpm_host_ready)

    def test_missing_certificate_cmdlet_is_not_ready(self):
        payload = self.base_payload()
        payload["hyperv_cmdlets_missing"] = ["New-SelfSignedCertificate"]
        host = normalize_capability_payload(payload)
        self.assertFalse(host.vtpm_host_ready)

    def test_disabled_virtualization_or_slat_is_not_ready(self):
        payload = self.base_payload()
        payload["virtualization_firmware_enabled"] = False
        host = normalize_capability_payload(payload)
        self.assertFalse(host.vtpm_host_ready)
        self.assertIn("virtualization", vtpm_readiness_reason(host).lower())
        payload = self.base_payload()
        payload["slat_supported"] = False
        host = normalize_capability_payload(payload)
        self.assertFalse(host.vtpm_host_ready)
        self.assertIn("slat", vtpm_readiness_reason(host).lower())

    def test_present_hypervisor_overrides_legacy_disabled_virtualization_flag(self):
        payload = self.base_payload()
        payload["hyperv_service"] = "Running"
        payload["edition_id"] = "Professional"
        payload["hyperv_cmdlets_missing"] = []
        payload["hypervisor_present"] = True
        payload["virtualization_firmware_enabled"] = False
        payload["slat_supported"] = False
        host = normalize_capability_payload(payload)
        self.assertTrue(host.cpu_virtualization_ready)
        self.assertTrue(host.vtpm_host_ready)

    def test_old_windows_build_is_not_ready(self):
        payload = self.base_payload()
        payload["build"] = "9000"
        host = normalize_capability_payload(payload)
        self.assertFalse(host.windows_build_supported)
        self.assertFalse(host.vtpm_host_ready)

    def test_unknown_edition_and_service_are_handled(self):
        payload = self.base_payload()
        payload["edition_id"] = "FutureEdition"
        payload["hyperv_service"] = "SomethingNew"
        payload["virtualization_firmware_enabled"] = None
        host = normalize_capability_payload(payload)
        self.assertIsNone(host.edition_supports_hyperv)
        self.assertEqual(host.hyperv_service, "Unknown")
        self.assertIsNone(host.virtualization_firmware_enabled)
        self.assertFalse(host.vtpm_host_ready)

    def test_provider_failure_falls_back_without_crashing(self):
        runner = FakeRunner(result=CommandResult(1, "", "nope"))
        host = WindowsCapabilityProvider(runner=runner).collect()
        self.assertFalse(host.powershell_available)
        self.assertTrue(host.errors)
        self.assertFalse(host.vtpm_host_ready)
        fallback = fallback_capabilities("test failure")
        self.assertFalse(fallback.powershell_available)
        self.assertEqual(fallback.errors, ("test failure",))

    def test_mock_capability_provider(self):
        host = MockCapabilityProvider().collect()
        self.assertTrue(host.mock)
        self.assertTrue(host.edition_supports_hyperv)
        self.assertFalse(host.hyperv_installed)
        self.assertFalse(host.vtpm_host_ready)
        ready = MockCapabilityProvider(hyperv_service="Running").collect()
        self.assertTrue(ready.vtpm_host_ready)
        stopped = MockCapabilityProvider(hyperv_service="Stopped").collect()
        self.assertFalse(stopped.vtpm_host_ready)
        missing = MockCapabilityProvider(hyperv_service="Running", hyperv_cmdlets_missing=("Enable-VMTPM",)).collect()
        self.assertFalse(missing.vtpm_host_ready)

    def test_run_powershell_json_rejects_unexpected_top_level_value(self):
        runner = FakeRunner(result=CommandResult(0, "[1,2,3]", ""))
        with self.assertRaises(Exception):
            run_powershell_json("Write-Output '[]'", runner=runner)


if __name__ == "__main__":
    unittest.main()
