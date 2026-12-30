# Testing

Version 1.2.0, 2026-12-29. All automated tests use mock hardware data, mock host facts, temporary game-folder fixtures or parser-only PowerShell checks. They do not change hardware identifiers, firmware, TPM state, Windows features or real game installations.

## Commands

Recommended, using the local virtual environment:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1
```

From Git Bash or any shell with the virtual environment present:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests -v
```

Single test module:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m unittest tests.test_service -v
```

Headless mock diagnostics:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --mock-inventory --data-dir .verify-data
```

Real read-only diagnostics (prints no raw identifier values):

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --data-dir .verify-data
```

Remove `.verify-data` afterwards. The app never requires admin rights for these runs.

## Test suite map

| File | Tests | Focus |
|---|---|---|
| `tests/test_models_generator.py` | 12 | Profile validity, format rules, randomness/seed repeatability, forbidden physical values, collision exhaustion, names, dict round trip, bad data rejection, duplicate detection. |
| `tests/test_store_session.py` | 14 | Session open/close, temp expiry on new session, saved persistence, corrupt profile/session quarantine, atomic storage behavior through the public API, instance lock, saved-profile backup edit/delete restore round trips, malformed/missing backup safety. |
| `tests/test_inventory_capabilities.py` | 16 | Mock CIM payload normalization, placeholder filtering, MAC selection, provider error snapshots, PowerShell argument shape, timeout/missing/parse failures, capability mapping (Pro/Home/unknown), vTPM readiness (running+cmdlets ready, stopped service, missing cmdlets, unchecked cmdlets), fallback, mock providers. |
| `tests/test_compatibility_provisioning.py` | 21 | PASS/WARN/FAIL/INFO outcomes, collision failure, missing inventory, non-Windows host, pending host info, stopped Hyper-V service and missing cmdlets warnings; manifest scope, script ASCII/content/comment hardening, internal-switch guard, disabled vTPM, invalid profile export refusal, bundle overwrite refusal, partial-export rollback, PowerShell parser check (two tests). |
| `tests/test_service.py` | 29 | Environment lifecycle, temp expiry on restart/shutdown/close/stale session, physical-forbidden generation input, single temp draft, rename/save/edit/TPM toggle/load/reset/delete, export, diagnostics redaction, instance lock through the service, mock-ready host, CLI `--diagnostics` and `--report-out`, automatic backup before edit/delete, restore chains, backup failure blocks changes. |
| `tests/test_cleaner.py` | 25 | Detection (Steam default/custom library, registry Robrun, ROB RUN variant, host-verified `Rob Run` install with `LocalLow\Kefir\ROB RUN` logs), allow-list accuracy, protected files, permission failures, tampered root/path/rule/allow-list, backup/restore byte round trip, restore conflicts, manifest path checks and malformed manifests, interrupted-cleanup rollback before preview and conflict handling, sandbox temp/saved/leftover handling, 900-file performance guard, failed load/generate/restart regressions. |
| `tests/test_ui_smoke.py` | 8 | Real Tk window with mock providers and temp folder: all pages, generate, save, TPM toggle, environment stop/start, reset, load, delete, Saved-page backup restore, Cleaner preview/toggle/clean/restore/empty state, diagnostics cleaner section, close confirmation, GUI startup failure paths. Skips if Tk cannot create a window. |

Total: **125 tests**.

Helper: `tests/helpers.py` supplies `TempServiceCase`, which creates a `TemporaryDirectory` and registers `service.close()` cleanups. Cleanups run newest-first, so services close and release log files before the temp folder is removed.

## What is mocked and why

- `MockInventoryProvider`: fixed fake physical rows (`PHY-...`, mock UUIDs, mock MACs, "LAB-HOST-01"). Clearly marked `mock=True`. Used by service tests, UI tests and `--mock-inventory`.
- `MockCapabilityProvider`: Windows 11 Pro mock host. Default `hyperv_service="NotInstalled"` exercises the "sandbox works, vTPM needs setup" path. Pass `hyperv_service="Running"` for the ready path, or `hyperv_cmdlets_missing=(...)` for the missing-cmdlet path.
- `FakeRunner` in inventory/capability tests: returns `CommandResult` objects or raises `FileNotFoundError` / `TimeoutExpired` without starting a process.
- `RecordingGenerator` in service tests: records the `forbidden_values` passed by the service.
- UI test patches `messagebox.askyesno` to return `True`; it does not open modal dialogs. Folder dialogs are not exercised by the UI test; export is covered through the service.
- The PowerShell parser tests use the real `powershell.exe` only to parse generated script files with `[System.Management.Automation.Language.Parser]::ParseFile`. The script is not executed.

## Latest automated results

Run on 2026-12-29 on Windows 11 Home (build 26300), Python 3.12.10, from Git Bash:

```text
PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests
......................................................................................................................
----------------------------------------------------------------------
Ran 125 tests in 5.363s

OK
```

`scripts\build.ps1` ran the same 125 tests before the 1.2.0 PyInstaller build:

```text
Ran 125 tests in 5.403s
OK
Build complete: ...\dist\HWIdentitySandbox.exe (10.8 MB)
```

Additional checks on 2026-12-29:

- `ruff check src tests scripts/benchmark.py --select F,E9`: all checks passed.
- `python scripts/benchmark.py`: results recorded in `docs/benchmark-results.json` (4,001 files; GUI and headless packaged app measured from the PyInstaller child process). These timings were measured on the 1.1.0 build; no timing-critical code changed in 1.1.1/1.1.2.
- Built executable launched with temporary Cleaner fixture environment: Cleaner opened, scanned 5 fixture files, cleaned them with backup, refreshed preview to 0, restored all 5 files, disabled Restore, refreshed preview to 5. Window and UIA snapshots checked at 1280x860. This real-window review was on the 1.1.0 build; the final 1.1.1 executable was checked headless (`--version` = `Hardware Identity Sandbox 1.1.1`, diagnostics exit 0 with the `[Game Cleaner]` section).
- Read-only Robrun layout check on the host (1.1.1): detection returned the Steam install `...\steamapps\common\Rob Run` and data folder `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN`. A read-only scan returned one candidate: `Player.log` and `Player-prev.log` (2 files, 685,875 bytes). It listed no files in `settings`, `player_prefs`, `Media`, `Sentry`, the game install or other Robrun locations. No clean or restore was called.
- Host readiness check on the real host (1.1.2): `WindowsCapabilityProvider` returned `hyperv_service=NotInstalled`, `vtpm_host_ready=False`, `hyperv_cmdlets_missing` = all 9 required Hyper-V cmdlets, `errors=0`. This confirms the updated read-only script parses and reports missing cmdlets safely on Windows Home.
- Built executable headless diagnostic report (1.2.0): `--version` = `Hardware Identity Sandbox 1.2.0`; `--mock-inventory --diagnostics --report-out` returned exit 0 with `Build mode: frozen executable`, the `[Game Cleaner]` section, and `Saved-profile backups: 0` plus `Profile backup folder` in `[Storage]`. The executable is 11,277,338 bytes.

Performance summary (median of 3 packaged runs; details in `docs/QA_REPORT.md`): scan 914 ms, clean + backup 1,740 ms, restore 1,850 ms for 4,001 files; GUI window ready 664 ms; GUI peak working set 47.1 MB; headless diagnostics 875 ms and 36.4 MB; executable 10.75 MB. Revo Uninstaller was not available for comparison.

## Real read-only provider check

Command (source mode, real providers, temporary data folder):

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --data-dir .verify-data
```

Observed on the development computer:

- Physical inventory source: Windows CIM/WMI (read-only), health `partial`.
- Rows: 11 total, 9 available, 2 unavailable. Provider error: `Win32_Tpm: Access denied` (expected for a non-elevated TPM query).
- Host: Microsoft Windows 11 Home, build 26300, 64-bit; edition ID `Core`; PowerShell available; no admin; `vmms` not installed; all 9 required Hyper-V cmdlets missing; `vtpm_host_ready=False`; hypervisor present.
- Compatibility: PASS 2, WARN 1, FAIL 0, INFO 2. The warning correctly says this edition does not include Hyper-V and vTPM export needs Pro, Enterprise, Education or Server.
- Raw identifier values did not appear in stdout, the report, or the log. Logs contain only counts, states and availability.

This confirms the read-only PowerShell query scripts run on a real Windows host and degrade cleanly when TPM access or Hyper-V is unavailable.

## Built executable review

The final `dist\HWIdentitySandbox.exe` was launched with:

```powershell
.\dist\HWIdentitySandbox.exe --mock-inventory --data-dir "$env:TEMP\hwis-ui-review"
```

Reviewed in the real window (screenshots in `docs/screenshots/`):

1. Startup with mock data: title "Hardware Identity Sandbox - Mock data"; mock physical rows fit; Save/Reset/Export disabled with no profile; TPM check disabled.
2. Generate profile: eight simulated rows, temporary lifetime label, TPM plan text, Save/Reset/Export enabled, toast message.
3. Save profile: lifetime changes to "Saved profile | persists across restarts"; Save disabled; toast confirms the profile name.
4. Saved profiles page: library row, selected details with values and vTPM plan, scrollbar, Load/Export/Delete enabled. After a saved edit or delete, the count label includes backups and **Restore last backup** is enabled; restoring puts the previous version back and keeps a backup of the replaced version. These 1.2.0 controls were exercised in the Tk UI smoke test but were not visually reviewed in the built window.
5. Compatibility page: summary strip "Works with limits", counts PASS 4 / WARN 2 / FAIL 0 / INFO 2, vTPM callout "HYPER-V NOT READY", check rows; selecting a row shows its full detail in the footer.
6. Diagnostics page: report and activity log have visible scrollbars; report shows `Build mode: frozen executable`, mock host, 1 saved profile; activity log lists startup, inventory/capability refresh, generation and save.
7. Clean close: log recorded "Test environment shut down (application close). 0 temporary profile(s) expired." and "Service stopped."
8. Stale-session recovery: a previous review instance was forcibly stopped while it held a temporary profile. The next launch on the same data folder logged "1 temporary profile(s) from a previous run expired at startup." and started with an empty simulated card.

## Not verified yet

- Actual Hyper-V VM creation, static MAC assignment inside a running guest, vTPM enablement, and PFX-based key protector recovery. The development machine is Windows 11 Home without Hyper-V. Only PowerShell syntax parsing of the generated script was tested. See [HYPERV_VTPM.md](HYPERV_VTPM.md).
- Cleaner against real Rust or Robrun installations. All destructive tests used temporary fixture folders. No real game file was targeted.
- Revo Uninstaller comparison: Revo was not installed, so no side-by-side measurements or manual-click counts were taken.
- Robrun's vendor-specific folder layout beyond the verified `Rob Run` Steam install and `LocalLow\Kefir\ROB RUN` logs; other stores or versions are unverified.
- Real TPM data with elevation. The non-elevated query returned access denied, which is handled as partial inventory.
- DPI scaling above 100%. The UI uses scale-aware sizing; the visual review was at 1280x860 window size on a 100% display.
- Windows 10, Windows Server, ARM64, and non-English Windows display languages.
- Multiple simultaneous GUI instances on different data folders. Service-level tests cover separate folders and the same-folder lock.
- Code signing and SmartScreen behaviour on another computer.

## Manual checklist for a Hyper-V-capable host

1. Run `scripts\build.ps1`; confirm all tests pass and `dist\HWIdentitySandbox.exe` exists.
2. Launch without `--mock-inventory`. Confirm real physical rows appear, are not editable, and selecting each row shows a plausible source.
3. Generate a profile. In a separate PowerShell window, query the host's real UUID/serial/MAC and confirm the simulated values differ. Confirm nothing in host WMI/registry changed after generation.
4. Save, rename, toggle vTPM, Save changes, reset the workspace, load from the library, delete from the library.
5. Restart the environment: confirm the temporary profile disappears and saved profiles stay. Repeat with Shut down and app close.
6. Export a bundle. Inspect `profile.json` and confirm it has no physical values. Run the PowerShell parser or open the script for review.
7. On a Pro/Enterprise/Education/Server host with Hyper-V enabled, run `provision-hyperv.ps1` elevated. Confirm the VM is Generation 2, on an internal switch, has the static MACs, and `Get-VMTPM` reports vTPM enabled. Confirm host UUID/board serial/host MACs/host TPM status are unchanged.
8. Start the VM after installing a guest OS if available; verify the vTPM is visible in the guest and the key protector PFX backup restores access if tested.
9. Record results and any version-specific cmdlet differences in this file and `AI_HANDOVER.md`.
