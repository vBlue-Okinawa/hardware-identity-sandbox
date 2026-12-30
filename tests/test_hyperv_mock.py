"""Mocked Hyper-V / vTPM compatibility, provisioning-script and export tests.

Every host fact in this file is simulated with HostCapabilities,
MockCapabilityProvider or a fake CommandRunner. Nothing here enables Hyper-V,
runs a Hyper-V cmdlet, creates a certificate, changes a network switch or
executes the exported provisioning script. Export tests only write files into
temporary folders and parse the script when Windows PowerShell is present.
"""

from __future__ import annotations

import itertools
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from hw_identity_sandbox.capabilities import (
    HYPERV_REQUIRED_CMDLETS,
    HostCapabilities,
    MockCapabilityProvider,
    WindowsCapabilityProvider,
    normalize_capability_payload,
    vtpm_readiness_reason,
)
from hw_identity_sandbox.compatibility import (
    FAIL,
    INFO,
    PASS,
    WARN,
    build_compatibility_report,
    overall_status,
)
from hw_identity_sandbox.errors import ExportError, ProviderError
from hw_identity_sandbox.generator import ProfileGenerator
from hw_identity_sandbox.inventory import MockInventoryProvider, PhysicalRow, PhysicalSnapshot
from hw_identity_sandbox.models import TpmConfig, utc_now
from hw_identity_sandbox.powershell import CommandResult
from hw_identity_sandbox.provisioning import (
    build_bundle_readme,
    build_manifest,
    build_provisioning_script,
    export_bundle,
    vm_name_for,
)

HYPERV_EDITIONS = (
    "Professional",
    "ProfessionalN",
    "Enterprise",
    "Education",
    "ServerStandard",
    "ServerDatacenter",
)
HOME_EDITIONS = ("Core", "CoreN", "CoreSingleLanguage", "IoTCore")


def make_profile(*, seed=17, tpm=True, name=None):
    profile = ProfileGenerator(rng=random.Random(seed)).generate(tpm_enabled=tpm)
    return replace(profile, name=name) if name is not None else profile


def make_host(**overrides) -> HostCapabilities:
    """A fully ready simulated host unless an override makes it not ready."""
    values = {
        "collected_at": utc_now(),
        "is_windows": True,
        "is_64bit": True,
        "powershell_available": True,
        "is_admin": False,
        "os_caption": "Microsoft Windows 11 Pro (simulated)",
        "os_version": "10.0",
        "build": "26100",
        "architecture": "64-bit",
        "edition_id": "Professional",
        "hypervisor_present": True,
        "hyperv_service": "Running",
        "virtualization_firmware_enabled": True,
        "slat_supported": True,
        "hyperv_cmdlets_missing": (),
        "errors": (),
        "mock": True,
    }
    values.update(overrides)
    return HostCapabilities(**values)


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


class HostMatrixTests(unittest.TestCase):
    def test_ready_only_for_the_complete_combination_exhaustively(self):
        editions = ("Professional", "Core")
        services = ("Running", "Stopped")
        cmdlet_states = ((), ("New-VM", "Enable-VMTPM"), None)
        tri_states = (True, False, None)
        checked = 0
        for (
            is_windows,
            powershell,
            build,
            edition,
            service,
            cmdlets,
            firmware,
            slat,
            hypervisor,
        ) in itertools.product(
            (True, False),
            (True, False),
            ("26100", "9000"),
            editions,
            services,
            cmdlet_states,
            tri_states,
            tri_states,
            (True, False),
        ):
            host = make_host(
                is_windows=is_windows,
                powershell_available=powershell,
                build=build,
                edition_id=edition,
                hyperv_service=service,
                hyperv_cmdlets_missing=cmdlets,
                virtualization_firmware_enabled=firmware,
                slat_supported=slat,
                hypervisor_present=hypervisor,
            )
            expected_cpu = hypervisor or (firmware is not False and slat is not False)
            expected = (
                is_windows
                and powershell
                and build == "26100"
                and edition == "Professional"
                and service == "Running"
                and cmdlets == ()
                and expected_cpu
            )
            self.assertEqual(host.cpu_virtualization_ready, expected_cpu)
            self.assertEqual(
                host.vtpm_host_ready,
                expected,
                msg=f"win={is_windows} ps={powershell} build={build} ed={edition} svc={service} "
                f"cmdlets={cmdlets} fw={firmware} slat={slat} hyp={hypervisor}",
            )
            reason = vtpm_readiness_reason(host)
            self.assertTrue(reason)
            if expected:
                self.assertIn("can run on this host", reason)
            checked += 1
        self.assertEqual(checked, 2 * 2 * 2 * 2 * 2 * 3 * 3 * 3 * 2)

    def test_every_hyperv_edition_is_supported_and_home_editions_are_not(self):
        for edition in HYPERV_EDITIONS:
            host = make_host(edition_id=edition)
            self.assertTrue(host.edition_supports_hyperv, msg=edition)
            self.assertTrue(host.vtpm_host_ready, msg=edition)
        for edition in HOME_EDITIONS:
            host = make_host(edition_id=edition)
            self.assertFalse(host.edition_supports_hyperv, msg=edition)
            self.assertFalse(host.vtpm_host_ready, msg=edition)
            reason = vtpm_readiness_reason(host)
            self.assertIn("edition does not include Hyper-V", reason)
            self.assertIn("Windows Home", reason)
        # Edition matching is case-insensitive and ignores outer spaces.
        self.assertTrue(make_host(edition_id="  professional ").edition_supports_hyperv)
        self.assertIsNone(make_host(edition_id="FutureEdition").edition_supports_hyperv)
        self.assertIsNone(make_host(edition_id="").edition_supports_hyperv)

    def test_build_boundaries(self):
        for build, supported in (
            ("", True),
            ("10240", True),
            ("19045", True),
            ("26100", True),
            ("10239", False),
            ("9000", False),
            ("not-a-number", True),
            ("0", False),
        ):
            host = make_host(build=build)
            self.assertEqual(host.windows_build_supported, supported, msg=build)
            self.assertEqual(host.vtpm_host_ready, supported, msg=build)
            if not supported:
                self.assertIn("older than Windows 10", vtpm_readiness_reason(host))

    def test_service_states(self):
        for service, installed, ready in (
            ("Running", True, True),
            ("Stopped", True, False),
            ("Paused", True, False),
            ("StartPending", True, False),
            ("StopPending", True, False),
            ("NotInstalled", False, False),
            ("Unknown", False, False),
            ("bogus-state", False, False),
        ):
            host = make_host(hyperv_service=service)
            self.assertEqual(host.hyperv_installed, installed, msg=service)
            self.assertEqual(host.hyperv_running, ready, msg=service)
            self.assertEqual(host.vtpm_host_ready, ready, msg=service)
            reason = vtpm_readiness_reason(host)
            if service == "NotInstalled":
                self.assertIn("not installed", reason)
            elif service == "Running":
                self.assertIn("can run", reason)
            elif installed:
                self.assertIn("not running", reason)
                self.assertIn(service, reason)
            else:
                # Unknown/bogus states are treated as not installed.
                self.assertIn("not installed", reason)

    def test_cmdlet_states(self):
        none_host = make_host(hyperv_cmdlets_missing=None)
        self.assertFalse(none_host.hyperv_cmdlets_ready)
        self.assertFalse(none_host.vtpm_host_ready)
        self.assertIn("were not checked", vtpm_readiness_reason(none_host))

        partial = make_host(hyperv_cmdlets_missing=("New-VM", "Enable-VMTPM"))
        reason = vtpm_readiness_reason(partial)
        self.assertFalse(partial.vtpm_host_ready)
        self.assertIn("New-VM", reason)
        self.assertIn("Enable-VMTPM", reason)
        self.assertIn("missing", reason)

        all_missing = make_host(hyperv_cmdlets_missing=HYPERV_REQUIRED_CMDLETS)
        self.assertFalse(all_missing.vtpm_host_ready)
        for name in HYPERV_REQUIRED_CMDLETS:
            self.assertIn(name, vtpm_readiness_reason(all_missing))

        for single in HYPERV_REQUIRED_CMDLETS:
            host = make_host(hyperv_cmdlets_missing=(single,))
            self.assertFalse(host.vtpm_host_ready, msg=single)
            self.assertIn(single, vtpm_readiness_reason(host))

    def test_cpu_flags_and_hypervisor_override(self):
        disabled = make_host(
            hypervisor_present=False,
            virtualization_firmware_enabled=False,
            slat_supported=True,
        )
        self.assertFalse(disabled.cpu_virtualization_ready)
        self.assertFalse(disabled.vtpm_host_ready)
        self.assertIn("firmware", vtpm_readiness_reason(disabled))

        no_slat = make_host(
            hypervisor_present=False,
            virtualization_firmware_enabled=True,
            slat_supported=False,
        )
        self.assertFalse(no_slat.cpu_virtualization_ready)
        self.assertFalse(no_slat.vtpm_host_ready)
        self.assertIn("SLAT", vtpm_readiness_reason(no_slat))

        unknown = make_host(
            hypervisor_present=False,
            virtualization_firmware_enabled=None,
            slat_supported=None,
        )
        self.assertTrue(unknown.cpu_virtualization_ready)
        self.assertTrue(unknown.vtpm_host_ready)

        # A present hypervisor overrides the legacy Win32_Processor flags.
        for firmware, slat in itertools.product((True, False, None), repeat=2):
            host = make_host(
                hypervisor_present=True,
                virtualization_firmware_enabled=firmware,
                slat_supported=slat,
            )
            self.assertTrue(host.cpu_virtualization_ready, msg=(firmware, slat))
            self.assertTrue(host.vtpm_host_ready, msg=(firmware, slat))

        # Without a hypervisor, either explicit False flag blocks readiness.
        for firmware, slat in itertools.product((True, False, None), repeat=2):
            host = make_host(
                hypervisor_present=False,
                virtualization_firmware_enabled=firmware,
                slat_supported=slat,
            )
            expected = firmware is not False and slat is not False
            self.assertEqual(host.cpu_virtualization_ready, expected, msg=(firmware, slat))

    def test_non_windows_and_missing_powershell_are_not_ready(self):
        non_windows = make_host(is_windows=False)
        self.assertFalse(non_windows.vtpm_host_ready)
        self.assertIn("Windows host", vtpm_readiness_reason(non_windows))

        no_powershell = make_host(powershell_available=False)
        self.assertFalse(no_powershell.vtpm_host_ready)
        self.assertIn("PowerShell", vtpm_readiness_reason(no_powershell))

        no_powershell_non_windows = make_host(is_windows=False, powershell_available=False)
        self.assertIn("Windows host", vtpm_readiness_reason(no_powershell_non_windows))

    def test_mock_capability_provider_variants(self):
        self.assertTrue(MockCapabilityProvider(hyperv_service="Running").collect().vtpm_host_ready)
        self.assertFalse(MockCapabilityProvider(hyperv_service="NotInstalled").collect().vtpm_host_ready)
        self.assertFalse(MockCapabilityProvider(hyperv_service="Stopped").collect().vtpm_host_ready)
        # In the mock provider None means "use the default for this service".
        self.assertTrue(
            MockCapabilityProvider(hyperv_service="Running", hyperv_cmdlets_missing=None).collect().vtpm_host_ready
        )
        self.assertFalse(
            MockCapabilityProvider(hyperv_service="Running", hyperv_cmdlets_missing=("Enable-VMTPM",)).collect().vtpm_host_ready
        )
        no_cmdlets = MockCapabilityProvider(hyperv_service="NotInstalled", hyperv_cmdlets_missing=()).collect()
        self.assertFalse(no_cmdlets.vtpm_host_ready)

    def test_unknown_edition_with_running_hyperv_names_the_edition(self):
        # DEFECT CHECK: an unknown edition cannot be reported ready, so the
        # readiness reason must name the edition instead of a generic message.
        host = make_host(edition_id="FutureEdition")
        self.assertFalse(host.vtpm_host_ready)
        reason = vtpm_readiness_reason(host)
        self.assertIn("edition", reason.lower(), msg=reason)


class CapabilityPayloadEdgeTests(unittest.TestCase):
    def ready_payload(self):
        return {
            "collected_at": "2026-12-30T10:00:00Z",
            "is_admin": False,
            "is_64bit": True,
            "os_caption": "Microsoft Windows 11 Pro (simulated)",
            "os_version": "10.0",
            "build": "26100",
            "architecture": "64-bit",
            "edition_id": "Professional",
            "hypervisor_present": True,
            "hyperv_service": "Running",
            "hyperv_cmdlets_missing": [],
            "virtualization_firmware_enabled": True,
            "slat_supported": True,
            "errors": [],
        }

    def test_non_object_payload_raises_provider_error(self):
        for payload in (None, [], "text", 12):
            with self.assertRaises(ProviderError):
                normalize_capability_payload(payload)  # type: ignore[arg-type]

    def test_missing_fields_get_safe_defaults_without_exception(self):
        host = normalize_capability_payload({})
        self.assertTrue(host.is_windows)
        self.assertTrue(host.powershell_available)
        self.assertFalse(host.is_64bit)
        self.assertFalse(host.is_admin)
        self.assertEqual(host.hyperv_service, "Unknown")
        self.assertIsNone(host.hyperv_cmdlets_missing)
        self.assertIsNone(host.virtualization_firmware_enabled)
        self.assertIsNone(host.slat_supported)
        self.assertFalse(host.hypervisor_present)
        self.assertEqual(host.errors, ())
        self.assertTrue(host.collected_at)
        self.assertFalse(host.vtpm_host_ready)
        self.assertTrue(vtpm_readiness_reason(host))

    def test_wrong_types_and_string_booleans(self):
        for raw, expected in (
            (True, True),
            (False, False),
            ("true", True),
            ("TRUE", True),
            ("1", True),
            ("false", False),
            ("0", False),
            ("yes", None),
            (1, True),
            (0, False),
            ([], None),
            (None, None),
        ):
            payload = self.ready_payload()
            payload["is_admin"] = raw
            payload["virtualization_firmware_enabled"] = raw
            host = normalize_capability_payload(payload)
            self.assertEqual(host.is_admin, bool(expected), msg=raw)
            self.assertEqual(host.virtualization_firmware_enabled, expected, msg=raw)

    def test_service_normalization(self):
        for raw, expected in (
            ("Running", "Running"),
            ("Stopped", "Stopped"),
            ("running", "Unknown"),  # service names are matched exactly
            ("Bogus", "Unknown"),
            (123, "Unknown"),
            ("", "Unknown"),
            (None, "Unknown"),
        ):
            payload = self.ready_payload()
            payload["hyperv_service"] = raw
            host = normalize_capability_payload(payload)
            self.assertEqual(host.hyperv_service, expected, msg=raw)
            self.assertEqual(host.vtpm_host_ready, expected == "Running", msg=raw)

    def test_cmdlet_list_edge_cases(self):
        cases = (
            ("Get-VM", None),  # not a list: not checked
            ({"a": 1}, None),
            (12, None),
            (None, None),
            ([], ()),
            (["", "   "], ()),
            ([" New-VM ", "New-VM"], ("New-VM", "New-VM")),  # trimmed, duplicates kept
            (["Enable-VMTPM", 7, None], ("Enable-VMTPM", "7")),
            (["x" * 200], ("x" * 80,)),
        )
        for raw, expected in cases:
            payload = self.ready_payload()
            payload["hyperv_cmdlets_missing"] = raw
            host = normalize_capability_payload(payload)
            self.assertEqual(host.hyperv_cmdlets_missing, expected, msg=repr(raw))
            self.assertEqual(host.vtpm_host_ready, expected == (), msg=repr(raw))

    def test_error_list_and_long_text_are_bounded(self):
        payload = self.ready_payload()
        payload["errors"] = [" first error ", "", "second\nerror", {"bad": 1}, 5]
        payload["os_caption"] = "C" * 500
        payload["os_version"] = "V" * 500
        payload["build"] = "B" * 500
        payload["architecture"] = "A" * 500
        payload["edition_id"] = "E" * 500
        host = normalize_capability_payload(payload)
        self.assertEqual(host.errors[0], "first error")
        self.assertEqual(host.errors[1], "second error")
        self.assertTrue(all(len(item) <= 240 for item in host.errors))
        self.assertEqual(len(host.os_caption), 100)
        self.assertEqual(len(host.os_version), 40)
        self.assertEqual(len(host.build), 40)
        self.assertEqual(len(host.architecture), 40)
        self.assertEqual(len(host.edition_id), 60)
        self.assertEqual(host.errors, tuple(host.errors))

        for raw, count in (("single failure", 1), (("not", "list"), 0), (None, 0), (42, 0)):
            payload = self.ready_payload()
            payload["errors"] = raw
            host = normalize_capability_payload(payload)
            self.assertEqual(len(host.errors), count, msg=repr(raw))

    def test_windows_provider_returns_normalized_payload_from_fake_runner(self):
        runner = FakeRunner(result=CommandResult(0, json.dumps(self.ready_payload()), ""))
        host = WindowsCapabilityProvider(runner=runner).collect()
        self.assertFalse(host.mock)
        self.assertTrue(host.vtpm_host_ready)
        self.assertEqual(len(runner.calls), 1)
        args, _timeout = runner.calls[0]
        self.assertEqual(args[0], "powershell.exe")
        self.assertIn("-EncodedCommand", args)

    def test_windows_provider_failures_fall_back_cleanly(self):
        cases = [
            FakeRunner(raises=ProviderError("simulated provider error")),
            FakeRunner(raises=FileNotFoundError("powershell.exe")),
            FakeRunner(raises=subprocess.TimeoutExpired(cmd="powershell.exe", timeout=1)),
            FakeRunner(raises=OSError("cannot start")),
            FakeRunner(raises=RuntimeError("unexpected failure")),
            FakeRunner(result=CommandResult(1, "", "simulated stderr")),
            FakeRunner(result=CommandResult(0, "", "")),
            FakeRunner(result=CommandResult(0, "not json", "")),
            FakeRunner(result=CommandResult(0, "[1,2,3]", "")),
            FakeRunner(result=CommandResult(0, '"a string"', "")),
            FakeRunner(result=None),
        ]
        for runner in cases:
            host = WindowsCapabilityProvider(runner=runner).collect()
            self.assertFalse(host.powershell_available)
            self.assertFalse(host.is_admin)
            self.assertFalse(host.vtpm_host_ready)
            self.assertEqual(host.hyperv_service, "Unknown")
            self.assertTrue(host.errors, msg=repr(runner.raises or runner.result))
            self.assertTrue(all(len(item) <= 240 for item in host.errors))
            self.assertTrue(vtpm_readiness_reason(host))
            # A fallback host can still be rendered in a compatibility report.
            checks = build_compatibility_report(host, None, make_profile())
            statuses = {check.check_id: check.status for check in checks}
            self.assertEqual(statuses["host_powershell"], FAIL)
            self.assertEqual(statuses["host_hyperv"], WARN)
            self.assertEqual(statuses["profile_tpm"], WARN)


class CompatibilityMatrixTests(unittest.TestCase):
    def setUp(self):
        self.inventory = MockInventoryProvider().collect()
        self.profile = make_profile()

    _DEFAULT = object()

    def _checks(self, host, profile=_DEFAULT, inventory="default"):
        inventory_value = self.inventory if inventory == "default" else inventory
        profile_value = self.profile if profile is self._DEFAULT else profile
        return build_compatibility_report(host, inventory_value, profile_value)

    def _by_id(self, checks):
        return {check.check_id: check for check in checks}

    def test_host_hyperv_pass_is_consistent_with_vtpm_readiness(self):
        # DEFECT CHECK: host_hyperv must not say PASS for a host that cannot run
        # the exported vTPM plan (unknown edition, or missing PowerShell).
        variants = [
            make_host(edition_id="FutureEdition"),
            make_host(edition_id=""),
            make_host(powershell_available=False),
            make_host(),
            make_host(edition_id="Core"),
            make_host(hyperv_service="Stopped"),
            make_host(hyperv_cmdlets_missing=None),
            make_host(hyperv_cmdlets_missing=("New-VM",)),
            make_host(hypervisor_present=False, virtualization_firmware_enabled=False),
            make_host(build="9000"),
        ]
        for host in variants:
            checks = self._by_id(self._checks(host))
            self.assertEqual(
                checks["host_hyperv"].status == PASS,
                host.vtpm_host_ready,
                msg=f"edition={host.edition_id!r} ps={host.powershell_available} "
                f"hyperv={host.hyperv_service} detail={checks['host_hyperv'].detail!r}",
            )

    def test_ready_host_passes_every_check_and_claims_plan_only(self):
        host = make_host()
        checks = self._checks(host)
        statuses = self._by_id(checks)
        self.assertEqual(statuses["host_os"].status, PASS)
        self.assertEqual(statuses["host_powershell"].status, PASS)
        self.assertEqual(statuses["host_hyperv"].status, PASS)
        self.assertEqual(statuses["profile_tpm"].status, PASS)
        self.assertEqual(statuses["host_admin"].status, INFO)
        self.assertEqual(overall_status(checks), (PASS, "All checks passed"))
        self.assertIn("ready in the export plan", statuses["profile_tpm"].detail)
        for check in checks:
            lowered = check.detail.lower()
            for claimed in ("successfully provisioned", "vtpm was enabled", "vm was created", "has been created"):
                self.assertNotIn(claimed, lowered, msg=f"{check.check_id}: {check.detail}")

    def test_not_ready_hosts_warn_and_explain_without_failing_the_sandbox(self):
        variants = [
            ("edition", make_host(edition_id="Core")),
            ("not installed", make_host(hyperv_service="NotInstalled")),
            ("not running", make_host(hyperv_service="Stopped")),
            ("were not checked", make_host(hyperv_cmdlets_missing=None)),
            ("missing", make_host(hyperv_cmdlets_missing=("Enable-VMTPM",))),
            ("older than Windows 10", make_host(build="9000")),
            ("firmware", make_host(hypervisor_present=False, virtualization_firmware_enabled=False)),
            ("SLAT", make_host(hypervisor_present=False, slat_supported=False)),
            ("PowerShell", make_host(powershell_available=False)),
        ]
        for keyword, host in variants:
            checks = self._checks(host)
            by_id = self._by_id(checks)
            self.assertFalse(host.vtpm_host_ready)
            self.assertEqual(by_id["host_hyperv"].status, WARN, msg=keyword)
            self.assertEqual(by_id["profile_tpm"].status, WARN, msg=keyword)
            self.assertIn("export is not ready on this host", by_id["profile_tpm"].detail)
            combined = (by_id["host_hyperv"].detail + " " + by_id["profile_tpm"].detail).lower()
            self.assertIn(keyword.lower(), combined, msg=f"{keyword}: {combined}")
            if keyword == "PowerShell":
                # Without PowerShell the physical inventory cannot be read, so
                # the host_powershell check is a genuine FAIL; the profile itself
                # is still valid and the vTPM plan is only a WARN.
                self.assertEqual(by_id["host_powershell"].status, FAIL, msg=keyword)
                self.assertEqual(overall_status(checks)[0], FAIL, msg=keyword)
            else:
                self.assertEqual(overall_status(checks)[0], WARN, msg=keyword)
            # The profile itself is still valid; only the host limits the export plan.
            self.assertEqual(by_id["profile_format"].status, PASS)
            self.assertEqual(by_id["profile_distinct"].status, PASS)

    def test_non_windows_host(self):
        host = make_host(is_windows=False, powershell_available=False)
        checks = self._checks(host)
        by_id = self._by_id(checks)
        self.assertEqual(by_id["host_os"].status, FAIL)
        self.assertEqual(by_id["host_powershell"].status, FAIL)
        self.assertEqual(by_id["host_hyperv"].status, WARN)
        self.assertEqual(by_id["profile_tpm"].status, WARN)
        self.assertIn("Windows host", by_id["profile_tpm"].detail)
        self.assertEqual(overall_status(checks)[0], FAIL)

    def test_no_profile_and_disabled_or_invalid_tpm(self):
        host = make_host()
        none_checks = self._checks(host, profile=None)
        by_id = self._by_id(none_checks)
        self.assertIn("profile_none", by_id)
        self.assertNotIn("profile_tpm", by_id)
        self.assertEqual(by_id["host_hyperv"].status, PASS)

        disabled = self._checks(host, profile=make_profile(tpm=False))
        tpm = self._by_id(disabled)["profile_tpm"]
        self.assertEqual(tpm.status, INFO)
        self.assertIn("disabled", tpm.detail.lower())
        # Even on a host that cannot run vTPM, a disabled plan is informational.
        disabled_host = self._by_id(self._checks(make_host(hyperv_service="NotInstalled"), profile=make_profile(tpm=False)))
        self.assertEqual(disabled_host["profile_tpm"].status, INFO)

        bad_tpm = make_profile()
        bad_tpm = replace(bad_tpm, tpm=TpmConfig(enabled=True, backend="unsupported"))
        tpm_check = self._by_id(self._checks(host, profile=bad_tpm))["profile_tpm"]
        self.assertIn(tpm_check.status, (FAIL, WARN))

    def test_collision_and_missing_inventory(self):
        profile = self.profile
        collision_inventory = PhysicalSnapshot(
            collected_at=utc_now(),
            rows=(
                PhysicalRow("board_serial", "Motherboard serial", profile.board_serial, "simulated collision", True),
            ),
            health="ok",
            errors=(),
            mock=True,
        )
        checks = self._checks(make_host(), inventory=collision_inventory)
        by_id = self._by_id(checks)
        self.assertEqual(by_id["profile_distinct"].status, FAIL)
        self.assertEqual(overall_status(checks), (FAIL, "Action needed"))

        missing = self._by_id(self._checks(make_host(), inventory=None))
        self.assertEqual(missing["profile_distinct"].status, INFO)
        self.assertEqual(missing["profile_tpm"].status, PASS)

    def test_missing_host_checks_are_pending_information(self):
        checks = build_compatibility_report(None, None, None)
        self.assertEqual([check.check_id for check in checks], ["host_pending", "profile_none"])
        self.assertTrue(all(check.status == INFO for check in checks))

    def test_profile_tpm_detail_matches_vtpm_readiness_reason(self):
        for host in (
            make_host(),
            make_host(hyperv_service="Stopped"),
            make_host(hyperv_cmdlets_missing=("New-VM",)),
            make_host(edition_id="Core"),
        ):
            reason = vtpm_readiness_reason(host)
            tpm = self._by_id(self._checks(host))["profile_tpm"]
            if host.vtpm_host_ready:
                self.assertEqual(tpm.status, PASS)
            else:
                first_sentence = reason.split(".")[0].replace("…", "").strip()
                self.assertTrue(
                    first_sentence[:60] in tpm.detail.replace("…", ""),
                    msg=f"{first_sentence!r} not in {tpm.detail!r}",
                )


class ProvisioningExportTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory(prefix="hwis-hyperv-mock-")
        self.addCleanup(self._temp.cleanup)
        self.base = Path(self._temp.name)
        self.profile = make_profile()

    def _script_required_commands(self, script: str) -> tuple[str, ...]:
        match = re.search(r"\$requiredCommands = @\((.*?)\)\s*\n", script)
        self.assertIsNotNone(match, "requiredCommands preflight list not found")
        return tuple(re.findall(r"'([^']+)'", match.group(1)))

    def test_script_preflight_cmdlet_list_matches_capability_constants(self):
        for tpm in (True, False):
            script = build_provisioning_script(make_profile(tpm=tpm))
            required = self._script_required_commands(script)
            self.assertEqual(required, HYPERV_REQUIRED_CMDLETS, msg=f"tpm={tpm}")
            self.assertEqual(len(required), 10)
            self.assertIn("New-SelfSignedCertificate", required)
            # CAPABILITY_SCRIPT checks the same list.
            from hw_identity_sandbox.capabilities import CAPABILITY_SCRIPT

            for name in HYPERV_REQUIRED_CMDLETS:
                self.assertIn(f"'{name}'", CAPABILITY_SCRIPT)

    def test_export_tpm_enabled_and_disabled_bundles(self):
        for tpm in (True, False):
            target = self.base / f"bundle-{tpm}"
            paths = export_bundle(make_profile(tpm=tpm), target)
            self.assertEqual({path.name for path in paths}, {"profile.json", "provision-hyperv.ps1", "README.txt"})
            self.assertEqual(sorted(item.name for item in target.iterdir()), ["README.txt", "profile.json", "provision-hyperv.ps1"])
            manifest = json.loads((target / "profile.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["provisioning_script"]["applies"]["virtual_tpm"]["enabled"], tpm)
            self.assertEqual(manifest["provisioning_script"]["applies"]["generation"], 2)
            script = (target / "provision-hyperv.ps1").read_text(encoding="utf-8")
            self.assertTrue(all(ord(char) < 128 for char in script))
            self.assertNotIn("@@", script)
            self.assertIn(f"$TpmEnabled = ${'true' if tpm else 'false'}", script)
            self.assertIn("[string]$SwitchName = 'HWIS-Isolated'", script)
            self.assertIn("[string]$VMPath = (Join-Path $env:ProgramData 'HWIS\\VMs')", script)
            self.assertRegex(script, r"\[string\]\$VMName = 'HWIS-[0-9A-F]{8}'")
            self.assertIn("New-VMSwitch -Name $SwitchName -SwitchType Internal", script)
            self.assertIn("if ([string]$switch.SwitchType -ne 'Internal')", script)
            self.assertIn("-Generation 2 -MemoryStartupBytes 2GB", script)
            self.assertIn("-StaticMacAddress $mac", script)
            # Both variants carry the same template; only the $TpmEnabled flag
            # decides whether the vTPM block runs.
            self.assertIn("if ($TpmEnabled) {", script)
            tpm_block = script.split("if ($TpmEnabled) {", 1)[1].split("} else {", 1)[0]
            self.assertIn("Set-VMKeyProtector -VMName $VMName -KeyProtector $keyProtector", tpm_block)
            self.assertIn("Enable-VMTPM -VMName $VMName", tpm_block)
            self.assertIn("New-SelfSignedCertificate -Type DocumentEncryptionCert", tpm_block)
            self.assertIn("Cert:\\LocalMachine\\My", tpm_block)
            self.assertIn("KeyProtectorPassword.Length -lt 8", tpm_block)
            disabled_marker = "} else {\n    Write-Host 'Virtual TPM is disabled for this profile"
            self.assertIn(disabled_marker, script)
            after_tpm_block = script.split(disabled_marker, 1)[1]
            self.assertNotIn("Set-VMKeyProtector", after_tpm_block)
            self.assertNotIn("Enable-VMTPM -VMName", after_tpm_block)
            readme = (target / "README.txt").read_text(encoding="utf-8")
            for token in (
                "never changes host firmware",
                "manifest-only test data",
                "provision-hyperv.ps1",
                "internal virtual switch",
                "certificate-protected virtual TPM",
            ):
                self.assertIn(token, readme)
            for field in ("Motherboard serial", "SMBIOS UUID", "storage serials", "machine ID", "computer name"):
                self.assertIn(field, readme)

    def test_manifest_and_readme_mark_manifest_only_fields(self):
        manifest = build_manifest(self.profile)
        applies = manifest["provisioning_script"]["applies"]
        self.assertEqual(set(applies), {"static_mac_addresses", "virtual_tpm", "generation", "network"})
        manifest_only = set(manifest["provisioning_script"]["manifest_only"])
        self.assertEqual(
            manifest_only, {"board_serial", "smbios_uuid", "storage_serials", "machine_id", "computer_name"}
        )
        # Install-root data is only in the manifest, never in the script.
        script = build_provisioning_script(self.profile)
        for value in (self.profile.board_serial, self.profile.smbios_uuid, *self.profile.storage_serials):
            self.assertNotIn(value, script)
        readme = build_bundle_readme(self.profile)
        self.assertIn("Simulated identifiers", readme)

    def test_vm_name_is_stable_and_safe(self):
        profile = self.profile
        name = vm_name_for(profile)
        self.assertEqual(name, vm_name_for(profile))
        self.assertRegex(name, r"^HWIS-[0-9A-F]{8}$")
        self.assertEqual(name, "HWIS-" + re.sub(r"[^0-9A-F]", "", profile.profile_id.upper())[:8])
        # The name depends only on the profile ID, never on free-text fields.
        renamed = replace(profile, name="Renamed ' profile $(x)")
        self.assertEqual(vm_name_for(renamed), name)
        self.assertNotIn("'", name)
        self.assertNotIn(";", name)
        self.assertNotIn(" ", name)

    def test_profile_name_cannot_inject_script_code(self):
        names = (
            "Rust's 'quoted' name",
            "Backtick ` and $(Write-Host PWNED)",
            "Close #> block <# comment",
            "Semi; colon & pipe | name",
            "Double \" quote and $env:PATH",
        )
        for index, name in enumerate(names):
            # index is used below for the export folder name.
            profile = make_profile(name=name)
            script = build_provisioning_script(profile)
            script.encode("ascii")
            self.assertNotIn("@@", script)
            self.assertNotIn("#> block", script)
            self.assertNotIn("<# comment", script)
            self.assertRegex(script, r"\[string\]\$VMName = 'HWIS-[0-9A-F]{8}'")
            # The free-text name appears only inside the block comment; the
            # comment is closed before any code (the first '#>' ends the header).
            comment_end = script.index("#>")
            code = script[comment_end:]
            self.assertNotIn("PWNED", code)
            self.assertNotIn(name, code, msg=name)
            # Export still works with a sanitized name and writes the same code.
            target = self.base / f"inject-{index}"
            paths = export_bundle(profile, target)
            self.assertEqual(len(paths), 3)
            exported = (target / "provision-hyperv.ps1").read_text(encoding="utf-8")
            self.assertEqual(exported, script)
            self.assertEqual(exported[exported.index("#>") :], code)

    def test_control_characters_in_name_are_rejected_before_export(self):
        for bad in ("line\nbreak", "carriage\rreturn", "tab\tname", "nul\x00name"):
            profile = make_profile(name=bad)
            with self.assertRaises(ExportError):
                build_provisioning_script(profile)
            with self.assertRaises(ExportError):
                export_bundle(profile, self.base / "bad-name")
            self.assertFalse((self.base / "bad-name").exists())

    def test_export_rolls_back_on_second_or_third_write_failure(self):
        import hw_identity_sandbox.provisioning as provisioning

        real_write = provisioning.atomic_write_text
        for fail_on in (2, 3):
            target = self.base / f"rollback-{fail_on}"
            calls = {"count": 0}

            def failing_write(path, text, _fail_on=fail_on, _calls=calls):
                _calls["count"] += 1
                if _calls["count"] == _fail_on:
                    raise OSError(f"simulated disk error on write {_fail_on}")
                return real_write(path, text)

            with patch.object(provisioning, "atomic_write_text", side_effect=failing_write):
                with self.assertRaises(ExportError) as caught:
                    export_bundle(self.profile, target)
            self.assertIn("Partial files were removed", str(caught.exception))
            self.assertEqual(list(target.iterdir()), [], msg=f"fail_on={fail_on}")

    def test_export_rolls_back_when_inner_write_raises_export_error(self):
        import hw_identity_sandbox.provisioning as provisioning

        real_write = provisioning.atomic_write_text
        calls = {"count": 0}

        def failing_write(path, text):
            calls["count"] += 1
            if calls["count"] == 2:
                raise ExportError("simulated export error")
            return real_write(path, text)

        target = self.base / "rollback-export-error"
        with patch.object(provisioning, "atomic_write_text", side_effect=failing_write):
            with self.assertRaises(ExportError) as caught:
                export_bundle(self.profile, target)
        self.assertIn("simulated export error", str(caught.exception))
        self.assertEqual(list(target.iterdir()), [])

    def test_export_refuses_existing_bundle_files_and_keeps_them(self):
        target = self.base / "existing"
        target.mkdir()
        for name in ("profile.json", "provision-hyperv.ps1", "README.txt"):
            (target / name).write_text(f"user {name}", encoding="utf-8")
        with self.assertRaises(ExportError) as caught:
            export_bundle(self.profile, target)
        message = str(caught.exception)
        for name in ("profile.json", "provision-hyperv.ps1", "README.txt"):
            self.assertIn(name, message)
            self.assertEqual((target / name).read_text(encoding="utf-8"), f"user {name}")

    def test_invalid_profiles_are_rejected_without_writing(self):
        valid = self.profile
        broken_profiles = [
            replace(valid, mac_addresses=("01:00:5E:00:00:01",)),
            replace(valid, name=""),
            replace(valid, name="x" * 65),
            replace(valid, board_serial=""),
        ]
        for index, broken in enumerate(broken_profiles):
            target = self.base / f"invalid-{index}"
            with self.assertRaises(ExportError):
                export_bundle(broken, target)
            self.assertFalse(target.exists())

    @unittest.skipUnless(os.name == "nt" and shutil.which("powershell.exe"), "Windows PowerShell parser not available")
    def test_generated_scripts_parse_for_all_variants_without_execution(self):
        targets = []
        for label, profile in (
            ("enabled", make_profile(tpm=True)),
            ("disabled", make_profile(tpm=False)),
            ("quoted-name", make_profile(name="Rust's 'quoted' $(name) #> test")),
        ):
            target = self.base / f"parse-{label}"
            export_bundle(profile, target)
            targets.append(target / "provision-hyperv.ps1")
        quoted = ",".join("'" + str(path.resolve()).replace("'", "''") + "'" for path in targets)
        command = (
            f"$files = @({quoted}); "
            "foreach ($f in $files) { $tokens = $null; $errors = $null; "
            "[System.Management.Automation.Language.Parser]::ParseFile($f, [ref]$tokens, [ref]$errors) | Out-Null; "
            "if ($errors.Count -gt 0) { $errors | ForEach-Object { Write-Output ($_.Message + ' in ' + $f) }; exit 1 } }; "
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
        # Parser only: the export folders still hold exactly the three bundle files.
        for label in ("enabled", "disabled", "quoted-name"):
            self.assertEqual(
                sorted(item.name for item in (self.base / f"parse-{label}").iterdir()),
                ["README.txt", "profile.json", "provision-hyperv.ps1"],
            )


if __name__ == "__main__":
    unittest.main()
