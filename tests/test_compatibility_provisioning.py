import json
import os
import random
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from hw_identity_sandbox.capabilities import HostCapabilities
from hw_identity_sandbox.compatibility import (
    FAIL,
    INFO,
    PASS,
    WARN,
    build_compatibility_report,
    overall_status,
)
from hw_identity_sandbox.errors import ExportError
from hw_identity_sandbox.generator import ProfileGenerator
from hw_identity_sandbox.inventory import MockInventoryProvider, PhysicalRow, PhysicalSnapshot
from hw_identity_sandbox.models import TpmConfig, utc_now
from hw_identity_sandbox.provisioning import (
    build_bundle_readme,
    build_manifest,
    build_provisioning_script,
    export_bundle,
    vm_name_for,
)


def make_profile(seed=11, tpm=True):
    return ProfileGenerator(rng=random.Random(seed)).generate(tpm_enabled=tpm)


def host_caps(*, service="NotInstalled", edition="Professional", missing_cmdlets=()):
    return HostCapabilities(
        collected_at=utc_now(),
        is_windows=True,
        is_64bit=True,
        powershell_available=True,
        is_admin=False,
        os_caption="Microsoft Windows 11 Pro",
        os_version="10.0",
        build="26100",
        architecture="64-bit",
        edition_id=edition,
        hypervisor_present=service == "Running",
        hyperv_service=service,
        virtualization_firmware_enabled=True,
        slat_supported=True,
        hyperv_cmdlets_missing=missing_cmdlets,
    )


class CompatibilityTests(unittest.TestCase):
    def setUp(self):
        self.inventory = MockInventoryProvider().collect()
        self.profile = make_profile()

    def test_ready_host_profile_passes(self):
        checks = build_compatibility_report(host_caps(service="Running"), self.inventory, self.profile)
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["host_os"], PASS)
        self.assertEqual(statuses["host_powershell"], PASS)
        self.assertEqual(statuses["host_hyperv"], PASS)
        self.assertEqual(statuses["host_admin"], INFO)
        self.assertEqual(statuses["profile_format"], PASS)
        self.assertEqual(statuses["profile_distinct"], PASS)
        self.assertEqual(statuses["profile_tpm"], PASS)
        self.assertEqual(statuses["isolation_scope"], INFO)
        self.assertEqual(overall_status(checks), (PASS, "All checks passed"))

    def test_hyperv_missing_gives_warning_not_failure(self):
        checks = build_compatibility_report(host_caps(service="NotInstalled"), self.inventory, self.profile)
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["host_hyperv"], WARN)
        self.assertEqual(statuses["profile_tpm"], WARN)
        self.assertEqual(overall_status(checks)[0], WARN)

    def test_stopped_hyperv_service_is_not_ready(self):
        checks = build_compatibility_report(host_caps(service="Stopped"), self.inventory, self.profile)
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["host_hyperv"], WARN)
        self.assertEqual(statuses["profile_tpm"], WARN)
        hyperv = next(check for check in checks if check.check_id == "host_hyperv")
        self.assertIn("not running", hyperv.detail.lower())
        self.assertIn("Stopped", hyperv.detail)

    def test_missing_hyperv_cmdlets_are_not_ready(self):
        checks = build_compatibility_report(
            host_caps(service="Running", missing_cmdlets=("New-VM", "Enable-VMTPM")), self.inventory, self.profile
        )
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["host_hyperv"], WARN)
        self.assertEqual(statuses["profile_tpm"], WARN)
        hyperv = next(check for check in checks if check.check_id == "host_hyperv")
        self.assertIn("New-VM", hyperv.detail)
        self.assertIn("Enable-VMTPM", hyperv.detail)
        self.assertEqual(overall_status(checks)[0], WARN)

    def test_disabled_firmware_virtualization_blocks_vtpm_plan(self):
        host = replace(
            host_caps(service="Running"),
            hypervisor_present=False,
            virtualization_firmware_enabled=False,
        )
        checks = build_compatibility_report(host, self.inventory, self.profile)
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["host_hyperv"], WARN)
        self.assertEqual(statuses["profile_tpm"], WARN)
        hyperv = next(check for check in checks if check.check_id == "host_hyperv")
        self.assertIn("virtualization", hyperv.detail.lower())

    def test_old_windows_build_warns(self):
        host = replace(host_caps(service="Running"), build="9000")
        checks = build_compatibility_report(host, self.inventory, self.profile)
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["host_os"], WARN)
        self.assertEqual(statuses["profile_tpm"], WARN)

    def test_home_edition_message_mentions_hyperv_requirement(self):
        checks = build_compatibility_report(host_caps(service="NotInstalled", edition="Core"), self.inventory, self.profile)
        hyperv = next(check for check in checks if check.check_id == "host_hyperv")
        self.assertEqual(hyperv.status, WARN)
        self.assertIn("edition", hyperv.detail.lower())

    def test_tpm_disabled_is_informational(self):
        profile = make_profile(tpm=False)
        checks = build_compatibility_report(host_caps(service="Running"), self.inventory, profile)
        tpm = next(check for check in checks if check.check_id == "profile_tpm")
        self.assertEqual(tpm.status, INFO)
        self.assertIn("disabled", tpm.detail.lower())

    def test_no_profile_gives_informational_checks(self):
        checks = build_compatibility_report(host_caps(service="Running"), self.inventory, None)
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["profile_none"], INFO)
        self.assertNotIn("profile_format", statuses)

    def test_collision_with_physical_value_fails(self):
        collision_inventory = PhysicalSnapshot(
            collected_at=utc_now(),
            rows=(
                PhysicalRow(
                    "board_serial",
                    "Motherboard serial",
                    self.profile.board_serial,
                    "mock collision",
                    True,
                ),
            ),
            health="ok",
            errors=(),
            mock=True,
        )
        checks = build_compatibility_report(host_caps(service="Running"), collision_inventory, self.profile)
        distinct = next(check for check in checks if check.check_id == "profile_distinct")
        self.assertEqual(distinct.status, FAIL)
        self.assertIn("Motherboard serial", distinct.detail)
        self.assertEqual(overall_status(checks)[0], FAIL)

    def test_missing_inventory_cannot_confirm_distinctness(self):
        checks = build_compatibility_report(host_caps(service="Running"), None, self.profile)
        distinct = next(check for check in checks if check.check_id == "profile_distinct")
        self.assertEqual(distinct.status, INFO)

    def test_non_windows_host_fails_os_check(self):
        host = replace(host_caps(service="Running"), is_windows=False, powershell_available=False)
        checks = build_compatibility_report(host, self.inventory, None)
        statuses = {check.check_id: check.status for check in checks}
        self.assertEqual(statuses["host_os"], FAIL)
        self.assertEqual(statuses["host_powershell"], FAIL)

    def test_no_host_data_returns_pending_info(self):
        checks = build_compatibility_report(None, None, None)
        self.assertEqual(checks[0].status, INFO)
        self.assertEqual(checks[0].check_id, "host_pending")


class ProvisioningTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-export-")
        self.addCleanup(self._temp.cleanup)
        self.export_dir = Path(self._temp.name) / "bundle"
        self.profile = make_profile()

    def test_manifest_contains_simulated_values_only(self):
        manifest = build_manifest(self.profile)
        text = json.dumps(manifest)
        self.assertEqual(manifest["bundle_type"], "hwis.profile-bundle")
        self.assertEqual(manifest["profile"]["simulated"]["board_serial"], self.profile.board_serial)
        self.assertIn(self.profile.mac_addresses[0], manifest["provisioning_script"]["applies"]["static_mac_addresses"])
        self.assertNotIn("PHY-", text)
        self.assertIn("SIMULATED DATA ONLY", manifest["notice"])
        self.assertEqual(manifest["provisioning_script"]["applies"]["generation"], 2)
        self.assertEqual(
            set(manifest["provisioning_script"]["manifest_only"]),
            {"board_serial", "smbios_uuid", "storage_serials", "machine_id", "computer_name"},
        )

    def test_script_is_ascii_and_contains_expected_vtpm_and_mac_commands(self):
        profile = replace(self.profile, name="Café profile #> comment", tpm=TpmConfig(enabled=True))
        script = build_provisioning_script(profile)
        script.encode("ascii")  # Must not raise.
        for token in (
            "New-VM -Name $VMName -Path $VMPath -Generation 2",
            "-StaticMacAddress $mac",
            "New-VMSwitch -Name $SwitchName -SwitchType Internal",
            "if ([string]$switch.SwitchType -ne 'Internal')",
            "New-SelfSignedCertificate -Type DocumentEncryptionCert",
            "Set-VMKeyProtector -VMName $VMName -KeyProtector $keyProtector",
            "Enable-VMTPM -VMName $VMName",
            "$TpmEnabled = $true",
            "Test-IsAdministrator",
            "#requires -Version 5.1",
            "Required PowerShell cmdlets were not found",
            "Get-VMNetworkAdapter",
        ):
            self.assertIn(token, script)
        for mac in profile.mac_addresses:
            self.assertIn(f"'{mac}'", script)
        self.assertNotIn("@@", script)
        # Comment text cannot close the block comment.
        self.assertNotIn("profile #> comment", script)
        self.assertIn("Caf? profile # > comment", script)
        # The generated UUID-like string is present in the comment and variable.
        self.assertIn(vm_name_for(profile), script)

    def test_disabled_tpm_sets_false_flag(self):
        profile = make_profile(tpm=False)
        script = build_provisioning_script(profile)
        self.assertIn("$TpmEnabled = $false", script)

    def test_invalid_profile_cannot_be_exported(self):
        broken = replace(self.profile, mac_addresses=("01:00:5E:00:00:01",))
        with self.assertRaises(ExportError):
            export_bundle(broken, self.export_dir)
        with self.assertRaises(ExportError):
            build_manifest(broken)

    def test_export_writes_three_files_and_manifest_parses(self):
        paths = export_bundle(self.profile, self.export_dir)
        self.assertEqual({p.name for p in paths}, {"profile.json", "provision-hyperv.ps1", "README.txt"})
        manifest = json.loads((self.export_dir / "profile.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["profile"]["profile_id"], self.profile.profile_id)
        script = (self.export_dir / "provision-hyperv.ps1").read_text(encoding="utf-8")
        self.assertIn("Enable-VMTPM", script)
        readme = build_bundle_readme(self.profile)
        self.assertIn("manifest-only", readme)
        self.assertIn("provision-hyperv.ps1", readme)
        self.assertEqual((self.export_dir / "README.txt").read_text(encoding="utf-8"), readme)

    def test_export_refuses_target_that_is_a_file(self):
        target = Path(self._temp.name) / "plain-file"
        target.write_text("x", encoding="utf-8")
        with self.assertRaises(ExportError):
            export_bundle(self.profile, target)

    def test_export_refuses_to_overwrite_existing_bundle_files(self):
        self.export_dir.mkdir(parents=True, exist_ok=True)
        existing = self.export_dir / "profile.json"
        existing.write_text("user content", encoding="utf-8")
        with self.assertRaises(ExportError) as caught:
            export_bundle(self.profile, self.export_dir)
        self.assertIn("profile.json", str(caught.exception))
        self.assertEqual(existing.read_text(encoding="utf-8"), "user content")
        self.assertFalse((self.export_dir / "provision-hyperv.ps1").exists())

    def test_partial_export_failure_rolls_back_written_files(self):
        import hw_identity_sandbox.provisioning as provisioning

        real_write = provisioning.atomic_write_text
        calls = {"count": 0}

        def failing_write(path, text):
            calls["count"] += 1
            if calls["count"] == 2:
                raise OSError("Simulated disk error")
            return real_write(path, text)

        with patch.object(provisioning, "atomic_write_text", side_effect=failing_write):
            with self.assertRaises(ExportError):
                export_bundle(self.profile, self.export_dir)
        leftovers = [p for p in self.export_dir.iterdir()] if self.export_dir.exists() else []
        self.assertEqual(leftovers, [])

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell parser not available")
    def test_generated_powershell_parses_without_execution(self):
        export_bundle(self.profile, self.export_dir)
        script_path = str((self.export_dir / "provision-hyperv.ps1").resolve()).replace("'", "''")
        command = (
            "$tokens = $null; $errors = $null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile('{script_path}', [ref]$tokens, [ref]$errors) | Out-Null; "
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Output $_.Message }; exit 1 }; "
            "Write-Output 'PARSE_OK'"
        )
        completed = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stdout + completed.stderr)
        self.assertIn("PARSE_OK", completed.stdout)

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell parser not available")
    def test_disabled_tpm_script_also_parses(self):
        profile = make_profile(tpm=False)
        export_bundle(profile, self.export_dir)
        script_path = str((self.export_dir / "provision-hyperv.ps1").resolve()).replace("'", "''")
        command = (
            "$tokens = $null; $errors = $null; "
            f"[System.Management.Automation.Language.Parser]::ParseFile('{script_path}', [ref]$tokens, [ref]$errors) | Out-Null; "
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Output $_.Message }; exit 1 }; "
            "Write-Output 'PARSE_OK'"
        )
        completed = subprocess.run(
            ["powershell.exe", "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", command],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, msg=completed.stdout + completed.stderr)
        self.assertIn("PARSE_OK", completed.stdout)


if __name__ == "__main__":
    unittest.main()
