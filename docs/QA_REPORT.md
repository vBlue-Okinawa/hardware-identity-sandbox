# Development, Testing and Quality Report

Version 1.2.0 (follow-up to the 1.1.0 report below), 2026-12-29. Development host: Windows 11 Home (build 26300), AMD64, Python 3.12.10. All automated tests used temporary directories and fixtures; no real game installation or personal file was cleaned.

## 1. Implemented functionality

### Hardware Identity Sandbox (preserved from 1.0.0)

- Read-only physical inventory through CIM/WMI and registry.
- Randomised simulated profiles with motherboard serial, SMBIOS UUID, BIOS serial, storage serials, MAC addresses, machine ID, computer name and vTPM plan.
- Temporary and saved profiles, restart/shutdown/close expiry, stale-session expiry.
- Compatibility checks, logs, redacted diagnostics, VM bundle export, optional Hyper-V provisioning script.

### Game Cleaner (new in 1.1.0)

- Dedicated Cleaner page with Rust, Robrun (ROB RUN) and sandbox options.
- Automatic targeted detection; no whole-disk scan.
- Cleanup preview with location, type, file count, size and file list per item.
- One-click cleaning with automatic backup transactions and one-click restore.
- Crash-safe manifest and automatic rollback of interrupted cleanups.
- Sandbox temporary-profile expiry and sandbox leftover cleanup that keeps saved profiles.
- Background scan/clean/restore using a queue; workers never call Tk directly.
- Diagnostics report section for the Cleaner.
- Targeted cleanup rules and protected-data boundaries listed in [CLEANER.md](CLEANER.md).

### Defects found by the independent audit and fixed

| Defect | Fix |
|---|---|
| Failed saved-profile load expired a temporary draft first, leaving the interface out of sync with session state. | Load and validate the saved profile before changing session state. Regression test added. |
| Failed profile generation removed the previous draft first. | Generate and write the replacement in one atomic session update (`replace_all=True`). Regression test added. |
| Starting the GUI with an invalid data folder could raise `UnboundLocalError` while closing a service that was never created. | Initialize the service to `None`; close only when created. Startup failure test added. |
| Failed environment restart could partly change in-memory state. | Session open and saved-profile read are done before state is committed. Regression test added. |
| Exported Hyper-V script reused any existing switch with the same name, including an External switch. | Refuses a reused switch unless its type is `Internal`. |
| Export silently overwrote an existing bundle and left partial files after a write error. | Refuses existing bundle files and rolls back files written by a failed export. Tests added. |
| Robrun rules could double-count the same folder on a case-insensitive disk (`Robrun` vs `ROBRUN`). | Rule roots are de-duplicated by case-folded path. Test fixture confirms exact counts. |
| First benchmark found slow cleanup (copying every file) and measured the PyInstaller bootloader window incorrectly. | Same-volume atomic move added; benchmark now measures the real child process/window. |

## 2. Automated test results

Command: `PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests`

Result: **125 tests passed** in about 5.4 s. Static check `ruff check --select F,E9` passed with no findings.

| Test file | Tests | Added |
|---|---:|---|
| `test_models_generator.py` | 12 | — |
| `test_store_session.py` | 14 | +3 in 1.2.0 (saved-profile backup edit/delete restore round trips, malformed/missing backup safety) |
| `test_inventory_capabilities.py` | 16 | +3 in 1.1.2 (stopped service, missing cmdlets, unchecked cmdlets) |
| `test_compatibility_provisioning.py` | 21 | +2 in 1.1.0 (overwrite refusal, partial-export rollback); +2 in 1.1.2 (stopped service, missing cmdlets) |
| `test_service.py` | 29 | +3 in 1.2.0 (automatic backup before edit/delete, restore chains, backup failure blocks changes) |
| `test_cleaner.py` | 25 | +21 in 1.1.0; +1 in 1.1.1 (host-verified Robrun LocalLow layout); +3 in 1.1.2 (clean allow-list recheck, malformed manifest, recovery before preview) |
| `test_ui_smoke.py` | 8 | +4 in 1.1.0 (Cleaner page scan/clean/restore, empty environment, GUI startup failures); +1 in 1.2.0 (Saved-page backup restore) |
| **Total** | **125** | **+27 in 1.1.0, +1 in 1.1.1, +8 in 1.1.2, +7 in 1.2.0** |

Cleaner test coverage:

- Detection: default Steam, custom Steam library (`libraryfolders.vdf`), uninstall entry custom Robrun install, `ROB RUN` data variant, host-verified `Rob Run` install with `LocalLow\Kefir\ROB RUN` logs, empty environment.
- Accuracy: expected files only; configs, saves, `.ini`, unrelated dumps, EasyAntiCheat folder, credential-named cache and binaries stay untouched.
- Cleanup: normal clean, file vanished after scan, permission failure leaves that file and backs up the rest, tampered root and `..` traversal rejected, and a tampered plan cannot clean a disallowed file inside an approved root or use a mismatched rule ID.
- Backup/restore: round trip with exact byte content, active backup removal after restore, conflict refusal that never overwrites, partial restore retry, backup-manifest path validation, malformed size/path manifests ignored.
- Interruption: simulated forced stop during cleanup is rolled back on the next service start and on the same service's next scan (before preview); conflict during recovery is kept as `needs_attention` and keeps warning on later scans; transaction without manifest is left alone with a warning.
- Sandbox: active temp profile expiry, saved profile kept, corrupt/orphan leftovers cleaned and restored, fresh `.tmp` skipped, stale-session temp profile detected without active environment.
- UI: real Tk window with temp fixtures scans Cleaner tab, toggles options, cleans, shows diagnostics, restores backup, refreshes preview, disables Clean when nothing is found; startup failure paths return code 2 and release the instance lock.
- Performance guard: 900 small files scan, clean and restore complete under the test thresholds.

## 3. Executable verification

- Build (1.1.0): `powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1` ran all 109 tests and built `dist\HWIdentitySandbox.exe` (10.75 MB, version 1.1.0, unsigned).
- Built exe launched with `--mock-inventory` and temporary Cleaner fixture environment. Real window review:
  - Cleaner page opened, auto-scanned and showed detected options, 5 cleanup items, 5 files / 1.3 KB recoverable and per-item file detail.
  - **Clean selected** removed the 5 fixture files only and showed completion summary, backup availability and automatic refreshed preview with 0 items.
  - **Restore last backup** restored all 5 files, disabled itself, updated summary and refreshed the preview to 5 items again.
  - Options, preview columns, progress bar, backup text and result card are readable at 1280x860, 100% scaling.
- One fixture run showed the Cleaner scanning the development host's real uninstall registry (read-only) while cleanup candidates stayed inside the temporary fixture paths. No real game file was targeted.
- `--mock-inventory --diagnostics --report-out` from the built executable returned exit 0, reported version 1.1.0 with `Build mode: frozen executable`, and included the `[Game Cleaner]` report section.
- **1.1.1 rebuild:** `scripts\build.ps1` ran all 110 tests and rebuilt `dist\HWIdentitySandbox.exe` (10.75 MB, version 1.1.1, unsigned). `--version` returned `Hardware Identity Sandbox 1.1.1`. Headless `--mock-inventory --diagnostics --report-out` returned exit 0, reported version 1.1.1 and `Build mode: frozen executable`, and included `[Game Cleaner]`. The GUI was not reopened for this small rule-only change; the new rule is covered by tests and a read-only scan.

## 4. Performance benchmark results

Script: `.venv\Scripts\python.exe scripts\benchmark.py` (results saved in `docs/benchmark-results.json`). Fixture: 4,001 removable files totaling 1,024,256 bytes across Rust and Robrun temp/cache/log paths, plus protected files. Median of 3 packaged-app runs.

| Measurement | Result |
|---|---:|
| Cleaner scan, 4,001 files | 914 ms wall / 906 ms CPU |
| Scan Python allocation peak (`tracemalloc`) | 0.9 MB |
| Cleaner cleanup + backup, 4,001 files | 1,740 ms wall / 1,688 ms CPU |
| Restore, 4,001 files | 1,850 ms wall / 1,813 ms CPU |
| Packaged GUI window ready (median of 3) | 664 ms |
| Packaged GUI peak working set (median) | 47.1 MB |
| Packaged headless diagnostics startup (median of 3) | 875 ms |
| Headless diagnostics peak working set (median) | 36.4 MB |
| Executable size | 10.75 MB |
| Opening Cleaner tab on real UI fixture with 5 files | 16 ms scan |

Same-volume atomic moves improved cleanup from 4,459 ms to about 1,700–2,000 ms for 4,001 files in local runs. These numbers are machine-specific and include Windows filesystem and security-scanner overhead.

### Revo Uninstaller comparison

Revo Uninstaller is not installed on this machine and no licensed copy was available. No comparative benchmark, startup/RAM claim or manual-click comparison against Revo was performed. The numbers above describe this application only. Do not claim it is faster or lighter than Revo until a side-by-side test with comparable workloads is recorded.

## 5. Compatibility and verification limits

- **Hyper-V vTPM script still not executed.** Host is Windows 11 Home without Hyper-V. Scripts are PowerShell-parser checked only. The internal-switch type guard is syntax-tested, not run on a Hyper-V host.
- **No real game installations were cleaned.** Rust and Robrun cleanup ran against temporary mock directories only. Registry detection was exercised read-only with fake entries in tests and real entries during the GUI review (no candidate from the real install was present).
- **Robrun was verified read-only on one Steam install.** The host has `ROB RUN` (publisher `Kefir`) in `Steam\steamapps\common\Rob Run`, with logs under `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN`. Cleanup now covers only direct log files there. `settings`, `player_prefs`, `Media`, `Sentry`, install files and the empty `LocalLow\Unity\Kefir_ROB RUN` folder are not cleaned. Other stores, languages or future versions are unverified.
- **Revo comparison absent**, as above.
- **CPU utilisation** is reported as process CPU time for benchmark operations. It was not sampled with a system performance monitor, and no background CPU was measured while idle (no background service or timer exists after scan/clean finishes).
- **DPI** reviewed at 100% only. Windows 10, Server, ARM64 and non-English UI were not checked.
- **Real TPM query** still shows `Win32_Tpm: Access denied` without elevation; handled as partial inventory.
- **Executable is unsigned**, so SmartScreen can warn on another computer.
- Minor remaining code concerns: `ui/app.py` remains a single large module; profile backups are not encrypted and are not pruned automatically; the Saved-page restore button restores only the newest backup; vTPM readiness checks that required Hyper-V cmdlets exist with `Get-Command`, but not that each cmdlet succeeds against a real Hyper-V host.

## 6. Safety verification

- Tests and benchmarks created only temp fixtures and used temporary data folders.
- Cleanup tests assert protected files remain with unchanged content.
- Test harness temp folders were removed after use; review fixture and data were removed after verification.
- No hardware identifier, firmware, TPM, service, registry value or real game file was changed during development.
- Read-only Robrun layout probe on the real host only listed registry values, directory names and file sizes. It wrote no file in the install or user-data folders. The post-fix real-host scan used a temporary data directory and called only `scan()`; no clean or restore call was made on real paths.
- Backup/restore tests verify original bytes are restored and existing user files are not overwritten.

## 7. Post-release Robrun verification (1.1.1, 2026-12-29, read-only)

- Read-only registry query found one uninstall entry: display name `ROB RUN`, publisher `Kefir`, install location `C:\Program Files (x86)\Steam\steamapps\common\Rob Run`.
- Install tree inspection found `ROB RUN.exe`, `EasyAntiCheat\`, `ROB RUN_Data\` (including an empty `ROB RUN_Data\Cache`), Unity files and no Robrun log files.
- The real user-data folder is `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN`, not `%LOCALAPPDATA%\Robrun`. It holds `Player.log` (150,673 bytes) and `Player-prev.log` (535,202 bytes), plus protected `settings\`, `player_prefs\`, `Sentry\`, `Media\` and `sentry-unity.lock`.
- `%LOCALAPPDATA%\Robrun`, `%APPDATA%\Robrun`, Robrun entries in `%LOCALAPPDATA%\CrashDumps` and `%LOCALAPPDATA%\Temp` were absent or empty. `%USERPROFILE%\AppData\LocalLow\Unity\Kefir_ROB RUN` existed but was empty and is not targeted.
- Rule update: added `EnvironmentPaths.local_low`; detection adds `Kefir\<ROB RUN, Rob Run, Robrun, ROBRUN>` under LocalLow as a data folder; `robrun_locallow_logs` allow-lists only direct `Player.log`, `Player-prev.log`, `*.log` and `*.log.*` files in that folder. Matching is non-recursive so protected subfolders are never entered. Added `Rob Run` to the recognized Robrun folder and crash-dump prefixes.
- Fixture test `test_host_verified_robrun_layout_uses_only_local_low_logs` builds the real folder shape in a temp folder, verifies detection basis and install/data paths, checks that only the two fixture logs are candidates, and verifies clean and restore round trip while settings/prefs/Sentry/Media/lock, game binary, EasyAntiCheat and install cache files stay unchanged. The shared fixture also includes these LocalLow files.
- Real-host read-only scan after the update: detected `Robrun`, basis `('Uninstall entry', 'LocalLow data folder')`; one candidate `robrun_locallow_logs` with 2 files and 685,875 bytes; 0 backups. No real file was removed, moved or changed.

## 8. vTPM readiness fix and Cleaner review follow-up (1.1.2, 2026-12-29)

- `CAPABILITY_SCRIPT` now runs a read-only `Get-Command` lookup for the 9 Hyper-V cmdlets used by the exported script (`Get-VM`, `New-VM`, `Get-VMSwitch`, `New-VMSwitch`, `Add-VMNetworkAdapter`, `Get-VMNetworkAdapter`, `Set-VMNetworkAdapter`, `Set-VMKeyProtector`, `Enable-VMTPM`) and reports `hyperv_cmdlets_missing`.
- `HostCapabilities` split installed from ready: `hyperv_installed` includes stopped states; `hyperv_running` requires `Running`; `hyperv_cmdlets_ready` requires an empty missing list; `vtpm_host_ready` requires Windows, PowerShell available, a supporting edition, `vmms` `Running` and all required cmdlets present. Missing cmdlet data (`None`) is treated as not checked and not ready.
- Compatibility `host_hyperv` and `profile_tpm` now warn for a stopped service, missing cmdlets or unchecked cmdlet data. The UI vTPM callout and diagnostics state the reason.
- New tests: stopped Hyper-V service is not ready (service status and compatibility), missing cmdlets are not ready (normalization and compatibility), unchecked cmdlets are not ready, ready host still passes, mock provider stopped/missing cases fail readiness, and mock provider running/ready still passes. Suite total: **118 tests**.
- Validation: full test suite passed (118 tests, about 5.2 s) and `ruff check --select F,E9` passed. On the real development host (Windows 11 Home, `vmms` NotInstalled), `WindowsCapabilityProvider` returned `service=NotInstalled, ready=False, missing=9 cmdlets, errors=0`, confirming the script parses and reports all required cmdlets missing without crashing.
- Cleaner review changes in the same build: scan now recovers interrupted transactions before building the preview; cleanup rechecks rule ID, root, patterns, deny words, depth and minimum age; restore rejects linked parents and only trusts backup paths under `files/`; malformed manifests are ignored with a warning; `needs_attention` transactions keep warning; the UI caches backups to avoid blocking on the cleaner lock; unused fields/branches and duplicate detector code were removed. Python requirement is now 3.12 because junction checks use `os.path.isjunction` / `DirEntry.is_junction`.
- Build 1.1.2: `scripts\build.ps1` ran all 118 tests and rebuilt `dist\HWIdentitySandbox.exe` (10.75 MB, version 1.1.2, unsigned). `--version` returned `Hardware Identity Sandbox 1.1.2`. Headless `--mock-inventory --diagnostics --report-out` returned exit 0, reported version 1.1.2 with `Build mode: frozen executable`, showed the mock host's missing 9 cmdlets and `vTPM plan can run on this host now: no`.
- Remaining limits: the exported Hyper-V script is still not executed on a Hyper-V host; `Get-Command` proves cmdlet availability only, not that `New-VM` or `Enable-VMTPM` succeeds. The GUI was not reopened for this logic-only change; host readiness is covered by tests and the real capability check.

## 9. Saved-profile automatic backups (1.2.0, 2026-12-29)

- `ProfileStore` adds `profile-backups/<timestamp>-<random>.json` outside `profiles/`. Each backup wrapper stores `schema_version: 1`, `backup_id`, `created_at`, `reason` (`edit`, `delete`, `restore`), `profile_id` and the full saved `HardwareProfile`. Writes use the existing atomic JSON write helper.
- `SandboxService.save_current` writes an `edit` backup of the current saved file before overwriting it. `SandboxService.delete_saved` writes a `delete` backup before removing it. If the backup write fails with `StorageError`, the save or delete aborts and the saved file is unchanged.
- `ProfileStore.restore_profile_backup(backup_id=None)` and `SandboxService.restore_profile_backup(backup_id=None)` restore the newest backup (or a selected ID). If the target exists, its current version is backed up first with reason `restore`, so a restore can also be undone. The restored profile is written atomically; the used backup is removed only after the write succeeds. Malformed wrappers are skipped with a warning and never quarantined.
- Service restore reloads the saved list and updates the workspace only if it holds that same saved profile, clearing the dirty flag. Temporary and other saved profiles are untouched. Deleting a saved profile still clears the workspace when it held that profile; restoring it then adds it back to the library only.
- Saved profiles page: **Restore last backup** button, enabled when a readable backup exists; count label shows backup count; Delete confirmation now says a backup is kept; restore confirms if the open saved profile has unsaved edits. Toast messages report restored profiles and backup creation on edit/delete.
- New tests (+7, total 125): store backup round trips for edit and delete, restore reversibility (restoring an edit keeps the edited version as a backup), missing/malformed backup safety, service edit restore chain, service delete restore, backup failure blocks edit and delete, and Tk Saved-page restore path. Existing temp-profile, Cleaner, and saved-profile behavior tests still pass; Cleaner sandbox rules keep backups out of their allow-list.
- Verification: full suite `Ran 125 tests in 5.363s` with `OK`; `ruff check src tests scripts/benchmark.py --select F,E9` passed.
- Build 1.2.0: `scripts\build.ps1` ran all 125 tests and rebuilt `dist\HWIdentitySandbox.exe` (11,277,338 bytes, version 1.2.0, unsigned). `--version` returned `Hardware Identity Sandbox 1.2.0`. Headless `--mock-inventory --diagnostics --report-out` returned exit 0, reported version 1.2.0 with `Build mode: frozen executable`, and listed `Saved-profile backups: 0` and the `profile-backups` folder in `[Storage]`.
- Limits: backups are plain JSON, not encrypted, and have no automatic retention limit. The UI restores only the newest backup; older backups can be selected through the service/store API. Reset on a saved profile still only clears the workspace and creates no backup. The 1.2.0 Saved-page controls were exercised by the Tk UI smoke test but were not visually reviewed in the built window.
