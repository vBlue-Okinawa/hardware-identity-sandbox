# Testing

Version 1.3.0, 2026-12-30. All automated tests use mock hardware data, mock host facts, temporary game-folder fixtures or parser-only PowerShell checks. They do not change hardware identifiers, firmware, TPM state, Windows features or real game installations.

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
| `tests/test_store_session.py` | 22 | Session open/close, temp expiry on new session, saved persistence, corrupt profile/session quarantine, atomic storage behavior through the public API, instance lock, saved-profile backup edit/delete restore round trips, malformed/missing backup safety, checksum creation and mismatch rejection, legacy backups, retention limits, restore ordering under tight limits, selected restore and delete, backup policy validation/persistence, fraction rejection for integer settings, settings parsing. |
| `tests/test_inventory_capabilities.py` | 20 | Mock CIM payload normalization, placeholder filtering, MAC selection, provider error snapshots, PowerShell argument shape, timeout/missing/parse failures, capability mapping (Pro/Home/unknown), vTPM readiness (running + 10 cmdlets ready, stopped service, missing cmdlets, unchecked cmdlets, old Windows build, firmware virtualization/SLAT, present-hypervisor override), readiness reason text, fallback, mock providers. |
| `tests/test_compatibility_provisioning.py` | 23 | PASS/WARN/FAIL/INFO outcomes, collision failure, missing inventory, non-Windows host, pending host info, stopped Hyper-V service, missing cmdlets, old Windows build and CPU virtualization/SLAT warnings; manifest scope, script ASCII/content/comment hardening, internal-switch guard, 10-cmdlet preflight, disabled vTPM, invalid profile export refusal, bundle overwrite refusal, partial-export rollback, PowerShell parser check (two tests). |
| `tests/test_service.py` | 32 | Environment lifecycle, temp expiry on restart/shutdown/close/stale session, physical-forbidden generation input, single temp draft, saved-value collision avoidance, rename/save/edit/TPM toggle/load/reset/delete, invalid delete ID validation, export, diagnostics redaction and backup/vTPM detail, instance lock through the service, startup recovery notes, mock-ready host, CLI `--diagnostics` and `--report-out`, automatic backup before edit/delete, restore chains, backup failure blocks changes, policy update/prune/verify/delete APIs, selected restore. |
| `tests/test_cleaner.py` | 35 | Detection (Steam default/custom library, Steam registry roots, valid custom settings paths, custom path marker validation, registry Robrun, ROB RUN variant, host-verified `Rob Run` install with `LocalLow\Kefir\ROB RUN` logs, Rust root logs and `temp` media cache), fixture registry guard, allow-list accuracy, protected files, permission failures, tampered root/path/rule/allow-list, backup/restore byte round trip and size-mismatch rejection, flat backup layout, restore conflicts, manifest path checks and malformed manifests, interrupted-cleanup rollback before preview and conflict handling, backup pruning limits and prune after restore/policy update, sandbox temp/saved/leftover handling, 900-file performance guard, failed load/generate/restart regressions. |
| `tests/test_ui_smoke.py` | 10 | Real Tk window with mock providers and temp folder: all pages, generate, save, TPM toggle, environment stop/start, reset, load, delete, Saved-page backup restore, Backups manager (list, select, restore, verify, policy validation/save, delete, close), Cleaner preview/toggle/clean/restore/empty state, diagnostics cleaner section, close confirmation, GUI startup failure paths; isolated high-DPI layout subprocess. Skips if Tk cannot create a window. |

Total: **154 tests**.

Helper: `tests/helpers.py` supplies `TempServiceCase`, which creates a `TemporaryDirectory` and registers `service.close()` cleanups. Cleanups run newest-first, so services close and release log files before the temp folder is removed.

## What is mocked and why

- `MockInventoryProvider`: fixed fake physical rows (`PHY-...`, mock UUIDs, mock MACs, "LAB-HOST-01"). Clearly marked `mock=True`. Used by service tests, UI tests and `--mock-inventory`.
- `MockCapabilityProvider`: Windows 11 Pro mock host. Default `hyperv_service="NotInstalled"` exercises the "sandbox works, vTPM needs setup" path. Pass `hyperv_service="Running"` for the ready path, or `hyperv_cmdlets_missing=(...)` for the missing-cmdlet path.
- `FakeRunner` in inventory/capability tests: returns `CommandResult` objects or raises `FileNotFoundError` / `TimeoutExpired` without starting a process.
- `RecordingGenerator` in service tests: records the `forbidden_values` passed by the service.
- UI test patches `messagebox.askyesno` to return `True`; it does not open modal dialogs. Folder dialogs are not exercised by the UI test; export is covered through the service.
- The PowerShell parser tests use the real `powershell.exe` only to parse generated script files with `[System.Management.Automation.Language.Parser]::ParseFile`. The script is not executed.
- `CleanerService` fixture tests pass both a temporary `env` and an empty/fake `registry_reader`. A dedicated test asserts that a custom `env` without `registry_reader` raises `ValueError`, so fixture code cannot silently read the real uninstall/Steam registry.

## Latest automated results

Run on 2026-12-30 on Windows 11 Home (build 26300), Python 3.12.10, from Git Bash:

```text
PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests
----------------------------------------------------------------------
Ran 154 tests in about 7-9s

OK
```

The full suite passed 12 consecutive runs after the Tk cleanup fix. The final 1.3.0 build ran the expanded 154-test suite in 6.875 s and passed (see `docs/QA_REPORT.md` for the recorded build output).

Additional checks on 2026-12-30:

- `ruff check src tests scripts/benchmark.py --select F,E9`: all checks passed.
- `python scripts/benchmark.py`: results recorded in `docs/benchmark-results.json` (4,001 files; GUI and headless packaged app measured from the PyInstaller child process).
- Real read-only scan: Rust detected at `C:\Program Files (x86)\Steam\steamapps\common\Rust` from the uninstall entry; `output_log.txt` (34 KB) and `temp` downloaded media cache (101 files, 45.2 MB) were listed in fixture-env review. Robrun LocalLow logs: 2 files (669.8 KB). No real file was cleaned.
- Host readiness on the real host: edition `Core`, Hyper-V `NotInstalled`, 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` is present), `vtpm_host_ready=False`.
- Built executable 1.3.0: `--version` returns `Hardware Identity Sandbox 1.3.0`; headless `--mock-inventory --diagnostics --report-out` exits 0 with `Build mode: frozen executable`, backup policy/storage/integrity lines, Cleaner policy/custom-path lines and vTPM readiness detail. Size 11,073,197 bytes (10.56 MB).
- Real-window review of the built executable: Backups manager list, selection, **Verify all** (`4 verified, 0 legacy, 0 failed`), retention fields and status line; Cleaner fixture clean/restore (2 files, 3.0 KB) and backup removal; Saved profiles, Compatibility and Diagnostics pages; clean close. The dialog height was fixed after the first review clipped the status line. The final post-audit rebuild was launched and its Workspace page and clean close were re-checked; the dialog layout did not change after its reviewed build.

Performance summary (median of 3 packaged runs; details in `docs/benchmark-results.json`): scan 933.8 ms, clean + backup 1,500.8 ms, restore 1,543.3 ms for 4,001 files; scan allocation peak 0.41 MB; GUI window ready 670.9 ms; GUI peak working set 47.2 MB; headless diagnostics 961.8 ms and 36.5 MB; executable 10.56 MB. Revo Uninstaller was not available for comparison.

## Real read-only provider check

Command (source mode, real providers, temporary data folder):

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --data-dir .verify-data
```

Observed on the development computer:

- Physical inventory source: Windows CIM/WMI (read-only), health `partial`.
- Rows: 11 total, 9 available, 2 unavailable. Provider error: `Win32_Tpm: Access denied` (expected for a non-elevated TPM query).
- Host: Microsoft Windows 11 Home, build 26300, 64-bit; edition ID `Core`; PowerShell available; no admin; `vmms` not installed; 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` is present); `vtpm_host_ready=False`; hypervisor present.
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
4. Saved profiles page: library row, selected details with values and vTPM plan, scrollbar, Load/Export/Delete enabled. After a saved edit or delete, the count label includes backups and **Restore last backup** is enabled; restoring puts the previous version back and keeps a backup of the replaced version.
   - **1.3.0:** **Backups...** opens the backup manager. The first review found the bottom status line clipped; the dialog height was increased to 900x660. The rebuilt executable showed all four fixture backups, size and **Verified** state, a visible status line (`4 backup(s), 4.2 KB. Limits: age 30 day(s), count 100, total 200 MB.`), retention fields, **Save limits**, **Remove expired now**, and **Verify all** (`Integrity check: 4 verified, 0 legacy, 0 failed (4.2 KB).`). Selecting a row enabled **Restore selected** and **Delete selected**. The window closed normally.
5. Compatibility page: summary strip "Works with limits", counts PASS 4 / WARN 2 / FAIL 0 / INFO 2, vTPM callout "HYPER-V NOT READY", check rows; selecting a row shows its full detail in the footer.
6. Diagnostics page: report and activity log have visible scrollbars; report shows `Build mode: frozen executable`, mock host, 1 saved profile; activity log lists startup, inventory/capability refresh, generation and save.
7. Clean close: log recorded "Test environment shut down (application close). 0 temporary profile(s) expired." and "Service stopped."
8. Stale-session recovery: a previous review instance was forcibly stopped while it held a temporary profile. The next launch on the same data folder logged "1 temporary profile(s) from a previous run expired at startup." and started with an empty simulated card.

## Not verified yet

- Actual Hyper-V VM creation, static MAC assignment inside a running guest, vTPM enablement, and PFX-based key protector recovery. The development machine is Windows 11 Home without Hyper-V. Only PowerShell syntax parsing and the 10-cmdlet preflight check were tested. See [HYPERV_VTPM.md](HYPERV_VTPM.md).
- Cleaner against real Rust or Robrun installations. All destructive tests used temporary fixture folders. The real host scan listed Rust root `output_log.txt` and `temp` media cache plus Robrun LocalLow logs; the fixture review unchecked Rust before cleaning, so only fixture files were removed and restored.
- Revo Uninstaller comparison: Revo was not installed, so no side-by-side measurements or manual-click counts were taken.
- Robrun and Rust layout beyond the verified `Rob Run` install, `LocalLow\Kefir\ROB RUN` logs and one Rust Steam install; other stores, versions or custom launchers are unverified. Use `custom_game_paths` in `settings.json` after a read-only check.
- Real TPM data with elevation, administrator versus non-administrator runs beyond the information-only flag, and Windows 10 or Pro/Enterprise hosts.
- DPI scaling above 100% by eye. The layout calculation is tested at 150% in a subprocess, but the visual review was at 1280x860 on a 100% display.
- Windows Server, ARM64, and non-English Windows display languages.
- Multiple simultaneous GUI instances on different data folders. Service-level tests cover separate folders and the same-folder lock.
- Code signing and SmartScreen behaviour on another computer.
- Full resumption of an interrupted editing session. Startup recovery expires stale temporary profiles and reports notes; it does not resume a session.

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
