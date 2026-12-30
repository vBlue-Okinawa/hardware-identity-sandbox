# Development, Testing and Quality Report

Version 1.8.1 (follow-up to the 1.4.0, 1.3.0 and 1.2.0 reports below), 2026-12-30. Development host: Windows 11 Home (build 26300), AMD64, Python 3.12.10. All automated tests used temporary directories and fixtures; no real game installation or personal file was cleaned in 1.7.0, 1.8.0 or 1.8.1 development. Sections 1-9 record the history of versions up to 1.2.0; section 10 records version 1.3.0, including its real-file deletion incident; section 11 records version 1.4.0; section 12 records version 1.5.0; sections 15-16 record versions 1.6.1 and 1.7.0; section 17 records version 1.8.0; section 18 records version 1.8.1.

> **Audit incident disclosure (1.3.0, still relevant):** during the independent 1.3.0 audit, an ad-hoc script used a temporary cleaner environment without a fake registry reader. It found the real Rust install and moved 102 real allow-listed log/media files into a temporary backup folder that was deleted on exit. Those files are not recoverable. Section 10 has the full disclosure. Version 1.4.0 adds fail-closed boundaries and regression tests; see section 11.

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

## 10. Backup management, cleaner accuracy and performance (1.3.0, 2026-12-30)

### Implemented changes

- **Settings:** `<data_dir>/settings.json` stores a shared `BackupPolicy(max_age_days=30, max_backups=100, max_total_mb=200)` and `custom_game_paths` for Rust and Robrun. `0` disables one limit; the newest backup is always kept. Missing files use defaults; invalid fields fall back per field with warnings. Writes are atomic.
- **Saved-profile backups:** wrappers now include `profile_sha256`; restore rejects a checksum mismatch. Legacy 1.2.0 backups without a checksum remain readable and show as `Legacy` (`verified=False`). Records include `size_bytes` and `verified`. Backups prune after create and restore; restore defers pruning until after the restored profile is written so a tight limit cannot remove the selected backup first. Added verify, delete, prune and policy-update APIs at store and service level.
- **Cleaner backups:** flat `files/<index:05d>-<basename>` layout (old nested layout is still parsed), microsecond transaction IDs, restore verifies backed-up file size against the manifest, fully restored transaction folders are removed, and backups prune under the shared policy after clean, after a full restore, on a service policy change and on **Remove expired now**.
- **Backups manager UI:** **Backups...** on the Saved profiles page opens a 900x660 dialog with a backup table (profile, created, reason, size, integrity), Restore selected, Delete selected, Verify all, Close, retention fields, Save limits, Remove expired now and a status line. Selected actions require a selected row.
- **Cleaner detection:** Rust reads Steam `SteamPath` (HKCU) and `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath`; `libraryfolders.vdf` is read from `steamapps` and `config`; uninstall locations are cleaned and quoted paths are handled. Custom paths come from `settings.json`; custom Rust paths require `RustClient.exe` or `RustClient_Data`, and custom Robrun paths require an executable or `_Data` folder and contribute to detection only. Case-folded de-duplication is retained.
- **Cleaner rules:** added non-recursive host-verified rules for Rust install-root `output_log*.txt` and `<Rust install>\temp` media cache (`*.webm`, `*.png`, `*.jpg`, `*.jpeg`). Robrun LocalLow log rule is unchanged. Anti-cheat, config, save and credential exclusions remain.
- **Scan/clean/restore optimisation:** scan stats each file once and keeps `(relative, size)` together, caches parent link checks and aggregates totals once. Clean uses the flat layout. Restore validates with a cached parent set. Allocation peak dropped from 0.89 MB to 0.41 MB.
- **Hardware identity/vTPM:** 10 required cmdlets including `New-SelfSignedCertificate`; provisioning preflight checks all 10 and lists missing ones. Readiness now also needs Windows 10+ and checks firmware virtualization and SLAT (explicit `False` only, ignored when a hypervisor is already present). `vtpm_readiness_reason()` centralises the explanation and states that Windows Home has no supported Hyper-V alternative. Compatibility warns about old builds and disabled virtualization/SLAT. Diagnostics adds policy, storage, integrity, startup recovery and readiness detail; startup recovery notes show as a toast. Generation rejects collisions with saved-profile values; invalid delete IDs raise `ValidationError`.
- **Audit follow-up fixes:** saved-profile restore no longer runs retention pruning before the restored write; cleaner backups prune after full restore and when policy changes through the service/Backups manager; custom Rust/Robrun paths require install markers; `CleanerService` raises `ValueError` when given a custom `env` without `registry_reader`; integer backup settings reject fractions with a warning; a present hypervisor overrides the legacy disabled-virtualization flag for vTPM readiness.
- **UI stability:** Backups dialog height fixed after visual review found the status line clipped. Cleaner queue handlers catch cosmetic-update exceptions so `_cleaner_busy` cannot stick. UI tests collect Tk objects on the main thread after destroy; this removed a real deadlock where a cleaner worker ran `tkinter.Variable.__del__` and blocked on a Tcl call.
- **Packaging:** PyInstaller excludes unused standard-library modules and uses `optimize=1`; executable shrank from 10.75 MB to 10.56 MB. Version is 1.3.0 in code, PyInstaller resource and docs.

### Tests

- Full suite: **154 tests**, `OK` (about 7-9 s). `ruff check src tests scripts/benchmark.py --select F,E9` passed.
- New tests cover: settings validation and custom paths, fraction rejection, backup checksum/legacy/mismatch, retention by age/count/size with newest kept, restore ordering under tight retention, policy update and immediate prune, selected restore/delete, verify report, Backups manager dialog; Steam registry roots, valid custom Rust/Robrun paths, custom path marker validation, fixture registry guard, Rust root logs and `temp` cache, protected files in those roots, size-mismatch restore, flat layout, cleaner prune after restore and policy update; 10-cmdlet readiness, old Windows build, firmware virtualization/SLAT, present-hypervisor override, readiness reason; saved-value collision avoidance, invalid delete ID, diagnostics backup/readiness lines, startup recovery notes; isolated 150% DPI layout subprocess.

### Built executable and visual review

- `scripts\build.ps1` ran all 154 tests in 6.875 s and built the final 1.3.0 executable (11,073,197 bytes, 10.56 MB, unsigned). `--version` returned `Hardware Identity Sandbox 1.3.0`. Headless `--mock-inventory --diagnostics --report-out` exited 0 with `Build mode: frozen executable`, backup policy/storage/integrity lines and vTPM readiness detail. The final executable was launched from the build output with `--mock-inventory` and temporary data; its Workspace page and clean close were re-checked after the audit rebuild.
- Real-window review at 1280x860, 100% scaling: Workspace, Saved profiles, Backups manager, Cleaner, Compatibility and Diagnostics pages. The first Backups review showed the bottom status line clipped; after the height fix the rebuilt executable showed the full status line and retention buttons, and **Verify all** reported `4 verified, 0 legacy, 0 failed`. Selecting a backup enabled Restore/Delete. The Cleaner fixture run unchecked Rust (the real uninstall entry was read-only detected), cleaned 2 fixture Robrun LocalLow log files (3.0 KB) with a backup, refreshed the preview to 0, restored the files and removed the backup. Diagnostics showed version 1.3.0 and the expected activity. The app closed cleanly. The dialog layout and page code did not change after the visually reviewed build; later changes were internal handler ordering, tests and docs.
- Safety review: the development fixture review unchecked Rust before cleaning, so only fixture files were touched. The real host read-only cleaner scan listed Rust root `output_log.txt` (34 KB) and `temp` media (101 files, 45.2 MB) plus Robrun LocalLow logs (2 files, 669.8 KB).
- **Audit incident (must remain disclosed):** during the independent audit, an ad-hoc script constructed `CleanerService` with a temporary `env` but no `registry_reader`, so detection read the real uninstall registry. The script then called `clean` and moved 102 real, allow-listed Rust files (`output_log.txt` in the Rust install root and 101 media files in `<Rust>\temp`) into its temporary data folder, which was removed when the script exited. Those cache/log files are not recoverable. No game binary, configuration, save or anti-cheat file was affected. As a result, `CleanerService` now raises `ValueError` for a custom `env` without an explicit `registry_reader`; fixture code and tests must pass a fake/empty registry. The incident happened after the app's own fixture and visual reviews; it was not caused by the shipped UI call paths, which do not pass a custom env without a registry.
- Real host readiness: edition `Core`, Hyper-V `NotInstalled`, 9 of 10 cmdlets missing (`New-SelfSignedCertificate` present), `vtpm_host_ready=False`.

### Benchmark (median of 3 packaged runs; 4,001 fixture files)

| Measurement | 1.2.0 baseline | 1.3.0 | Note |
|---|---:|---:|---|
| Executable size | 10.75 MB | 10.56 MB | smaller after spec excludes/optimize |
| Cleaner scan | 914 ms | 933.8 ms | within run noise; allocation peak 0.41 MB (was 0.89 MB) |
| Cleanup + backup | 1,740 ms | 1,500.8 ms | faster |
| Restore | 1,850 ms | 1,543.3 ms | faster |
| GUI window ready | 664 ms | 670.9 ms | within run noise |
| GUI peak working set | 47.1 MB | 47.2 MB | unchanged |
| Headless diagnostics | 875 ms / 36.4 MB | 961.8 ms / 36.5 MB | within run noise |

Revo Uninstaller is not installed; no side-by-side comparison was measured. Numbers are machine-specific and include filesystem and security-scanner overhead.

### Remaining limits in 1.3.0

- Hyper-V provisioning script still not executed (Windows 11 Home host, no Hyper-V).
- Windows 10, Pro/Enterprise, administrator versus non-administrator runs beyond the information flag, real elevated TPM reads, ARM64 and non-English Windows were not tested.
- DPI above 100% was checked with a programmatic layout test, not by eye.
- Rust and Robrun layouts were verified read-only on one host install each; other stores/versions remain unverified. Custom paths require editing `settings.json` (no folder picker).
- Backups are plain JSON/plain files, not encrypted. Cleaner restore checks size, not a cryptographic checksum. Cleaner backup selection is available through `restore_backup(backup_id)` in the API, while the Cleaner page restores the latest backup; individual selection in the UI is implemented for saved-profile backups.
- Session recovery expires stale temporary profiles and logs notes; it does not resume a session.
- No Revo comparison. Executable unsigned.

## 11. Version 1.4.0 (2026-12-30)

Version 1.4.0 follows the 1.3.0 incident. The main goal is fail-closed test/audit isolation, backup integrity and safer, clearer backup management.

### Implemented changes

- **Fail-closed fixture isolation (`isolation.py`, `CleanerService`):** `env=...` now means isolated mode and requires an explicit `registry_reader` (empty/fake registry); otherwise the constructor raises `ValueError`. The cleaner computes one narrow boundary from the data folder's parent and all environment roots before creating its store. The boundary must be inside the system temporary folder in a unique subfolder; a fixture pointed at a permanent folder (for example Documents or a real game folder) raises `IsolationError`. Broad or mixed roots (system temp root itself, a user profile, separate temp trees) raise `IsolationError`. Rules, detected installs, custom paths, manifests and restore targets outside the boundary are ignored or refused. Isolated manifests record `isolation_root`.
- **Cross-boundary backup refusal:** backups from another boundary, with non-string fields or item roots outside the current boundary are never listed, restored, pruned, deleted or auto-recovered; the folder is kept untouched. This is the direct regression protection for the 1.3.0 incident, where a temporary-env cleaner used the real registry and cleaned 102 real Rust files into a temp backup. Regression tests reproduce that scenario with a fake registry that points outside the fixture boundary and assert the outside files are untouched.
- **Real-host cleaning authorization:** real-host `clean()` requires `confirm_real_host=True`; the UI asks for confirmation showing file count, size and locations. Real-host cleaning refuses if the backup folder is inside the system temporary directory, so temporary-directory cleanup cannot delete backups of real files.
- **SHA-256 cleaner backups:** every new backup item stores a plaintext SHA-256, content size, stored size and encryption flag; manifests record `checksum_algorithm: sha256`. Restore verifies size and SHA-256 (decrypting first if needed), and refuses damaged/tampered backups while keeping them. `verify_backups()` reports verified/legacy/failed counts, files, bytes and first issues. Legacy 1.3.0 backups with size only stay readable and show as `Legacy`.
- **Optional backup encryption (`backup_crypto.py`):** Windows DPAPI (`CryptProtectData`/`CryptUnprotectData` via ctypes), no third-party dependency. Off by default; `backup_security.encrypt_backups` or the **Encrypt new backups with Windows DPAPI** checkbox applies it to new saved-profile backups (full wrapper) and cleaner backup files. Payloads use `HWIS-ENC1` + base64; plaintext SHA-256 is verified after decryption. Per Windows user/computer only; no passphrase or cross-user recovery.
- **Cleaner backup management UI:** **Backups...** opens a dialog with Created, Game/option, Files, Content size, Stored size, Integrity (SHA-256 recorded or Legacy) and Encrypted, a detail area with original locations and storage consumption, and Restore selected / Delete selected / Verify all / Close. The dialog reads the UI-thread backup cache while a worker runs (it never calls the cleaner lock from the UI thread), so the window stays responsive. **Folders...** adds/removes custom Rust/Robrun folders via the graphical folder picker with marker validation, so `settings.json` editing is not needed. **Cancel scan** stops a read-only scan safely; cleanup/restore/verify/delete finish their transaction.
- **Reliability and performance:** `_sha256_file` uses `hashlib.file_digest`; restore/verify each open a backup file once (read head, seek, digest). Scan supports a cancel event. Atomic byte writes are used for encrypted/ciphertext backups. Session recovery notes now include the previous session start time. Error messages in the UI name the problem and a recovery step.
- **Tests:** 182 total (up from 154). New `tests/test_safety_backups.py` has 25 tests; UI smoke has 13; the 150% DPI layout subprocess now covers the new dialogs. Added regression tests for outside-boundary registry paths, missing registry reader, broad/mixed roots, boundary outside system temp, real-host confirmation and temp-backup refusal, cross-environment/tampered manifests, mismatched manifest IDs, custom folder validation, scan cancel, missing backup files, scan-then-grow-then-clean restore, interrupted rollback after a file grew, SHA-256 tamper/legacy/retention edges, stored-size retention, DPAPI round trips and tamper, selected Cleaner restore/verify/delete, busy-dialog cache rendering, and saved-profile encryption.
- **Incident disclosure:** preserved in this report (header, section 10, this section), `README.md`, `CHANGELOG.md`, `docs/CLEANER.md`, `docs/AI_HANDOVER.md` and `AGENTS.md`.

### Tests, build and visual review

- Full suite: **182 tests**, `OK` (`Ran 182 tests in 15.613s`). Final build: `scripts\build.ps1` ran all 182 tests in 15.531 s and built `dist\HWIdentitySandbox.exe` (11,113,338 bytes, 10.6 MB, version 1.4.0, unsigned). `ruff --select F,E9` passed. The final rebuild followed the independent audit fixes; Workspace and Cleaner page visuals were inspected on the earlier 1.4.0 build, and the audit fixes changed the cleaner service, isolation checks and dialog rendering (not the viewed page layout).
- `--version` returned `Hardware Identity Sandbox 1.4.0`. Headless `--mock-inventory --diagnostics --report-out` with a temporary data folder and mock inventory exited 0 with `Build mode: frozen executable`, profile/Cleaner backup-encryption lines, backup policy/storage/integrity lines, Cleaner fixture-isolation/checksum lines and vTPM readiness detail. The app closed cleanly.
- The 1.4.0 executable (pre-audit-fix build) was launched with `--mock-inventory` and a temporary fixture data folder at 1280x860, 100% scaling. **Viewed in the real window:** Workspace page and Cleaner page (new Backups.../Folders... buttons, backup summary, scan result, disabled Cancel scan control, fixture Cleaner backup and custom path entries). The app closed cleanly. The final post-audit rebuild was verified by build, 181 tests, `--version` and headless diagnostics but was not visually relaunched; the audit fixes changed cleaner service/isolation/dialog-render code, not the viewed page layout. **Not viewed in any 1.4.0 window:** the new Cleaner backups dialog, folder picker and saved-profile encryption checkbox (the desktop driver minimized the window before a dialog screenshot). Those controls are covered by real-Tk UI tests and the 150% layout test only.
- The Cleaner page also showed a real read-only host scan (Robrun LocalLow logs, 2 files, 669.8 KB; detected real custom fixture paths during review setup). No real game file was cleaned during 1.4.0 development.
- Real host readiness unchanged: Windows 11 Home / `Core`, Hyper-V `NotInstalled`, 9 of 10 cmdlets missing, `vtpm_host_ready=False`.

### Benchmark (median of 3 packaged runs; same 4,001-file fixture as earlier releases)

| Measurement | 1.2.0 baseline | 1.3.0 | 1.4.0 | Note |
|---|---:|---:|---:|---|
| Executable size | 10.75 MB | 10.56 MB | 10.6 MB | 11,113,338 bytes |
| Cleaner scan | 914 ms | 933.8 ms | 693.8 ms | faster; scan allocation peak 0.41 MB |
| Cleanup + backup | 1,740 ms | 1,500.8 ms | 2,546.5 ms | slower: per-file SHA-256 reads |
| Restore | 1,850 ms | 1,543.3 ms | 3,656.1 ms | slower: size + SHA-256 before each write |
| GUI window ready | 664 ms | 670.9 ms | 717.1 ms | within run noise |
| GUI peak working set | 47.1 MB | 47.2 MB | 47.5 MB | unchanged |
| Headless diagnostics | 875 ms / 36.4 MB | 961.8 ms / 36.5 MB | 897.0 ms / 36.7 MB | within run noise |

Cleanup and restore are slower than 1.3.0 because every backed-up file now gets a SHA-256 checksum read and restore verifies plaintext before writing. Numbers are machine-specific and include filesystem and security-scanner overhead. Revo Uninstaller was not installed, so no comparison was measured.

### Remaining limits in 1.4.0

- New Cleaner backups/folder/encryption dialogs were not visually inspected in the final built window; only Workspace and Cleaner pages were viewed.
- Backup encryption is optional and Windows-DPAPI-only (per user/computer, no passphrase, no cross-user recovery). Cleaner backups are unencrypted by default.
- SHA-256 adds measurable cleanup/restore time on thousands of files.
- Cancellation is safe for scans only. Cleanup, restore, verify and delete finish their current safe transaction.
- Hyper-V provisioning is still export-only and not executed; actual VM/vTPM creation is unverified. Windows 10, Pro/Enterprise, elevated TPM queries, ARM64, non-English Windows and DPI above 100% by eye remain unverified.
- Real Rust and Robrun layouts were verified on one host install each; other stores/launchers are unverified.
- Session recovery includes the previous session start time and quarantines corrupt files; it does not resume an interrupted editing session.
- Executable is unsigned. No Revo Uninstaller comparison was measured.

### Independent audit (1.4.0)

The first independent audit ran `ruff --select F,E9` (pass) and the 176-test suite (pass) with strictly isolated fixtures. It ran no ad-hoc cleaner scripts and touched no real files, registry, GUI or backups. Scores before fixes: SPEC 6/10, DESIGN 4/10, CORRECTNESS 5/10, QUALITY 5/10. A follow-up audit reviewed the fixes on the 181-test tree (pass) and found one remaining pre-existing cleaner defect, fixed before the final build (now 182 tests). All five real defects were fixed and regression-tested:

1. **Fixture boundary could point at a permanent folder:** `isolation.py` accepted deep paths outside the system temp folder (for example a real game folder). Now the boundary must be inside the system temp folder in a unique subfolder; a test asserts a non-temp boundary raises `IsolationError` without creating anything.
2. **Missing backup file treated as restored:** a missing stored file was skipped, and when nothing remained the backup was marked restored and its folder deleted. Now a missing/non-regular backup file records an error; missing items stay in the backup record and the backup folder is kept. A backup with errors and no remaining items is marked `needs_attention`, never `restored`.
3. **Crash rollback failed after a file grew:** an in-progress manifest held the scan-time size. Rollback of an in-progress transaction now trusts the backed-up plaintext size when no checksum exists yet, after still enforcing the boundary and path rules. Completed builds/legacy backups still enforce manifest size; completed backups enforce SHA-256. Test simulates an interrupted move with a stale size.
4. **Cleaner backups dialog could freeze the UI:** rendering called `cleaner.list_backups()` while a worker held the cleaner lock. It now uses the UI-thread backup cache while busy; a UI test patches `list_backups` to raise if called while busy.

5. **Unencrypted clean stored a stale size for a file that grew after scan:** the unencrypted clean branch kept the scan-time size, so a log that grew before cleanup was backed up with a wrong manifest size and then failed its own size check on verify/restore. Clean now records the file size from the move-time stat before hashing/moving. Test scans, grows the file, cleans, verifies and restores the exact grown bytes; in-progress rollback also reports an item when both original and backup are missing instead of silently skipping it.

Additional fixes: manifest `transaction_id` must equal its transaction folder name; Cleaner retention size uses stored backup bytes (encryption overhead included) with fallback to content bytes for legacy manifests; the Integrity column now says `SHA-256 recorded` (or `Legacy (size)`) and the detail text says to run Verify all, instead of implying a verified result before verification. Audit-noted refactoring ideas (splitting the large UI/cleaner modules, deduplicating settings builders and backup-read helpers) were not done in this release; they are quality suggestions, not correctness defects. Documentation field names were corrected (`removed_bytes`, `size`, `backup_size`, `stored_bytes`).

## 12. Version 1.5.0 (2026-12-30)

Version 1.5.0 adds portable passphrase backups, safe cancellation with restore checkpoints, isolated install-layout tests, simulated Hyper-V/vTPM tests and a safe packaged-exe mock Cleaner mode. The 1.3.0 incident disclosure is unchanged (sections 10-11 and the header).

### Implemented changes

- **Passphrase backup encryption (`backup_crypto.py`):** Cleaner backups can use an optional passphrase (masked field on the Cleaner page, never saved). Payload `HWIS-ENC2` = magic + ASCII JSON header + nonce + AES-256-GCM ciphertext from `cryptography==51.0.1`; scrypt N=32768, r=8, p=1, 16-byte salt; header authenticated as AAD. New passphrases need 8-1024 characters. Wrong, empty or damaged passphrases fail closed and keep the backup. DPAPI (`HWIS-ENC1`) is unchanged; saved-profile backups remain DPAPI-only. Diagnostics `backup_encryption_self_test()` runs an in-memory round trip with wrong and empty passphrase checks.
- **Restore preflight:** `restore_backup` checks the key on the first encrypted backup file before writing the `restoring` checkpoint or changing the manifest. A wrong passphrase returns one `RestoreResult` error (`The backup passphrase is incorrect, or the backup is damaged.`), leaves the backup `completed` and ready for retry. The Cleaner backups dialog shows `Restore problem: ...` in a sticky status line.
- **Cancellation and checkpoints:** Cancel works for scan, cleanup, restore and verification; delete stays atomic. Clean cancels between files and rolls back already moved files. Restore writes `state: restoring`, cancels between files, removes restored files from the backup and reports remaining files. Verify cancels read-only. Startup/scan recovery reconciles `restoring` manifests (remaining, restored, or `needs_attention`) and removes `*.restore-part` leftovers.
- **Install compatibility fixtures (`tests/test_install_compatibility.py`, 20 tests):** custom directories, alternative drive-like layouts, missing files, unusual directory structures, permission restrictions and corrupt settings files, all inside isolated temp boundaries with fake registries. Detector fix: non-string registry values and malformed uninstall entries no longer fail a scan.
- **Simulated Hyper-V/vTPM (`tests/test_hyperv_mock.py`, 36 tests):** provisioning logic, preflight cmdlet checks, error paths, script content and compatibility reporting. Real Hyper-V execution is still not verified. Compatibility readiness fix: the Hyper-V/vTPM check warns with the single readiness reason when the host is not ready; unknown edition reasons name the edition.
- **`--mock-cleaner` fixture (`cleaner/fixture.py`):** synthetic Rust/Robrun files under `<data_dir>/fixture-env`; boundary = parent of `--data-dir`; CLI refuses any data folder not below a unique system-temp folder. Used for packaged-exe UI checks so the real host is never cleaned.
- **UI:** passphrase field in the Cleaner options header; preview/detail heights reduced; 150% layout test asserts option rows, passphrase field, Cancel button and result card stay inside their containers. Cleaner backups dialog Game/option column widened to 290. Built-exe UI defect found and fixed during visual review: the initial passphrase row pushed the progress row and option text out of the card; fixed by moving the field into the header row.
- **Signing notes:** `docs/SIGNING.md` lists legitimate unsigned/low-cost options (SignPath Foundation, Certum OSS, Azure Trusted Signing, Store/MSIX). No purchase, certificate or trust change was made; the exe remains unsigned.

### Tests, build and visual review

- Full suite: **269 tests**, `OK` (`Ran 269 tests in 29.676s`). `ruff check src tests --select F,E9` passed. Final build after audit fixes: `scripts\build.ps1` ran all 269 tests and built `dist\HWIdentitySandbox.exe` (14,996,682 bytes, 14.3 MB, version 1.5.0, unsigned).
- `--version` returned `Hardware Identity Sandbox 1.5.0`. Headless `--mock-inventory --diagnostics --report-out` with a temporary data folder exited 0 and included `Build mode: frozen executable`, `Passphrase backup encryption: available (self-test ok)`, `Backup encryption: off; passphrase encryption: available; checksum: SHA-256` and the vTPM readiness detail. Logs and reports contained no raw physical identifiers.
- **Packaged 1.5.0 visual review (100% scaling, 1920x1080 display, temp data folders only):**
  - Mock inventory: Workspace page; generated a temporary profile; saved and edited a saved profile; Saved profiles and **Backups...** dialog showed one backup and `Integrity check: 1 verified, 0 legacy, 0 failed (1.1 KB)`.
  - Host-mode read-only Cleaner scan listed 1 item (Robrun LocalLow logs, 669.8 KB) and did not clean anything.
  - `--mock-cleaner` mode: Cleaner page showed the fixture Rust and Robrun items (14 files, 1.7 KB); typed a masked passphrase; **Clean selected** completed in about 650 ms, created a passphrase backup and refreshed the preview.
  - Cleaner backups dialog: row showed `SHA-256 recorded` and `Passphrase`; detail showed encryption `passphrase (portable AES-256-GCM; the passphrase is not stored)` and original locations.
  - **Verify all** opened the masked passphrase prompt; correct passphrase gave `Integrity check: 1 verified, 0 legacy, 0 locked, 0 failed`, wrong passphrase for restore gave an error result, backup kept. **Restore selected** opened the Yes/No confirmation and the passphrase prompt; correct passphrase restored all 14 files and removed the completed transaction folder (checked on disk).
  - Wrong passphrase in the built exe now shows one message in the dialog: `Restore problem: No files were restored. The backup passphrase is incorrect, or the backup is damaged. The backup was kept and was not changed.` The backup row remained and a later correct attempt restored all files.
  - **Folders...** dialog opened, listed no saved folders, showed Add Rust/Robrun folder, disabled Remove and Close. Session recovery after a forced process stop showed `Session recovery: 1 temporary profile(s) ... expired at startup`.
  - Window resized to 1060x720, maximized to 1920x1032 and restored; steady-state screenshots showed no clipping. The app closed cleanly (WM_CLOSE and Close button), no process remained, and temp data folders were removed.
  - **Not viewed in the packaged window:** the real-host Clean confirmation dialog (fixture mode skips it by design; covered by real-Tk tests), the folder picker dialog itself (only the Folders dialog was opened), the Error dialogs for short passphrase or failed jobs, and DPI above 100% by eye. Immediate post-click screenshots often caught a transient redraw frame; a second capture was clean.

### Benchmark (median of 3 packaged runs; same 4,001-file fixture as 1.4.0)

| Measurement | 1.2.0 | 1.3.0 | 1.4.0 | 1.5.0 | Note |
|---|---:|---:|---:|---:|---|
| Executable size | 10.75 MB | 10.56 MB | 10.6 MB | 14.3 MB | `cryptography` bundled; 14,996,682 bytes |
| Cleaner scan | 914 ms | 933.8 ms | 693.8 ms | 709.1 ms | within run noise of 1.4.0 |
| Cleanup + backup | 1,740 ms | 1,500.8 ms | 2,546.5 ms | 3,335.8 ms | per-file SHA-256 + per-file journal write |
| Restore | 1,850 ms | 1,543.3 ms | 3,656.1 ms | 4,155.1 ms | per-file SHA-256 verification |
| GUI window ready | 664 ms | 670.9 ms | 717.1 ms | 666.6 ms | diagnostics deferred until its page opens |
| GUI peak working set | 47.1 MB | 47.2 MB | 47.5 MB | 44.3 MB | `cryptography` not loaded at startup |
| Headless diagnostics | 875 ms / 36.4 MB | 961.8 ms / 36.5 MB | 897.0 ms / 36.7 MB | 1,283.2 ms / 71.5 MB | archive extraction + encryption self-test |

These numbers are machine-specific. Earlier 1.5.0 measurements before the audit fixes (scan 933.9 ms, clean 3,581.7 ms, restore 5,489.4 ms, GUI ready 1,023.5 ms, GUI peak 82.6 MB, headless 1,411.2 ms / 71.6 MB) included a startup diagnostics render that loaded `cryptography`; the final build renders diagnostics only on the Diagnostics page, so GUI startup and memory are at or below 1.4.0. Clean and restore remain slower than 1.4.0 because every clean writes per-file SHA-256 metadata and a journal line and restore verifies SHA-256. Passphrase encryption is explicit (only runs when a passphrase is supplied).

### Remaining limits in 1.5.0

- Passphrase encryption derives a separate scrypt key per file (about 40-50 ms per file on the development PC); a passphrase clean, restore or verify of thousands of files takes minutes. Benchmarks cover unencrypted backups only.
- A single backup file is read fully into memory during encryption or decryption, so very large backup files are not supported.
- Verify all accepts one passphrase. A backup created with a different passphrase counts as failed, not locked.
- Clean and restore are slower than 1.4.0, headless diagnostics is slower and uses more memory because it runs the encryption self-test, and the executable grew from 10.6 MB to 14.3 MB because of `cryptography`.
- Saved-profile backups still lack passphrase support; no password-strength meter; anyone with the passphrase can decrypt the backup.
- Cancellation is between files only; a single large-file encryption/hash/move cannot be interrupted mid-step; encryption of a single huge file can block its job until done.
- A crash between restoring an encrypted file and removing its backup file can leave both; recovery keeps the backup item and the next restore reports a conflict instead of overwriting (safe, not exact).
- Real Hyper-V/vTPM execution, real non-100% DPI by eye, real Rust/Robrun layouts beyond the verified installs and the install fixtures, and non-English Windows remain unverified.
- The packaged exe was not exercised against a real game folder with the real-host confirmation dialog; all clean operations used fixture data.
- The executable is unsigned. No purchase or certificate was made.

### Independent audit (1.5.0)

An independent auditor ran at HEAD `3d23b7e` before the fixes above. It ran only `ruff check src tests --select F,E9` (passed) and the full unittest suite (263 tests, OK), plus read-only file and git inspection; it ran no cleaner scripts, no GUI and no exe. Scores: SPEC 6/10, DESIGN 4/10, CORRECTNESS 5/10, QUALITY 5/10.

Defects fixed after the audit:

- **P1 data-recovery dead end:** a forced stop during a passphrase-encrypted cleanup left `needs_attention` files that the app could not restore. Clean now writes a per-file `journal.jsonl` entry; recovery promotes moved files to a completed, restorable passphrase backup, leaves never-moved files in place, and messages the user to enter the passphrase. Covered by two tests with and without a journal line.
- **Empty files failed with encryption on:** passphrase and DPAPI encryption rejected 0-byte data. Both now encrypt/decrypt empty data, and a test cleans and restores empty and non-empty files with passphrase and DPAPI.
- **Fixture boundary:** `mock_cleaner_paths()` refused nothing itself. It now calls `mock_cleaner_data_dir_problem()` before creating any folder; covered by a test. The module docstring boundary text was corrected.
- **Passphrase retained in the entry:** the Cleaner passphrase field is now cleared after a completed cleanup; the UI test asserts this.
- **Startup regression:** diagnostics now render only on the Diagnostics page, removing the startup `cryptography` import (GUI ready 1,023.5 -> 666.6 ms, GUI peak 82.6 -> 44.3 MB).
- **Docs:** corrected the claim that the real-host Clean confirmation was inspected in the packaged app; the native dialog inspected there was Restore. Removed the unused `_MAX_PAYLOAD_BYTES` constant.

Audit findings left open and documented above: per-file scrypt derivation cost, whole-file memory use, single-passphrase Verify all, restore crash window after writing the destination, duplicated backup-file crypto paths across preflight/restore/verify, and large-module structure (`service.py`, `ui/app.py`).

Follow-up regression audit at `24d4d1a` (ruff passed; 267 tests OK in 28.443 s): scores SPEC 7/10, DESIGN 4/10, CORRECTNESS 6/10, QUALITY 5/10. It verified the fixes above and reported two new small gaps, both fixed in the final commit: journal values were merged without type checks (a corrupt journal could stop startup), and the interrupted-cleanup test did not simulate a real mid-clean stop. `_promote_interrupted_passphrase_locked` now accepts only valid integer sizes and 64-character SHA-256 strings and clamps totals; two tests were added: a real `KeyboardInterrupt` stop during a passphrase clean (journal written by `clean()`, then promoted, verified and restored) and a corrupt journal value test. Final test count is 269. The audit's remaining suggestions (one shared backup-file inspection helper and one scrypt key per backup) were left open and are recorded in the remaining limits above.

## 13. Version 1.6.0 - game-first redesign

Version 1.6.0 replaces the default tabbed start with a game-first workflow while keeping the 1.5.0 detailed pages under **Advanced**. The 1.3.0 incident disclosure above is unchanged.

- **Theme and assets:** matte black/charcoal palette with muted purple accents and amber warnings in `ui/theme.py`. Bundled abstract cover art in `ui/assets/` packed through `HWIdentitySandbox.spec` datas. The requested mockup and ROB RUN artwork files were not present in the workspace; the covers are original placeholders and are documented as such in README and CHANGELOG.
- **Flow (`ui/flow.py`):** home game cards with background installation detection; game screen with independent Cleaner and Identity Sandbox cards and explanations; progress screen driven by real backend progress with safe Cancel; result screen with honest status, files, bytes, backup, skipped, warnings and errors; Profiles & Backups page.
- **Persistent risk acknowledgement:** amber modal warning with the required checkbox text; Continue is disabled until checked; activation from management, Advanced Workspace save, Saved profiles load and backup restore all go through the same dialog; the warning is modal and cannot be bypassed.
- **Safety:** cleaner flow checks free disk space before moving files; operations are mutually exclusive; workers never call Tk (main-thread queue polling); all destructive tests use temp fixtures and fake registries.
- **Tests and build:** 279 tests pass (37.222 s in the final build); ruff F,E9 passes. Packaged exe 15,194,260 bytes (14.5 MB), version 1.6.0, copied outside the project and verified in mock mode. Initial independent audit findings were fixed in section 14.
- **Limitations:** persistent profiles are simulated app profiles, not real host changes. Real Hyper-V/vTPM execution, real non-fixture cleaning and non-100% DPI by eye remain unverified. The exe is unsigned. GitHub release publication was not possible because no remote or GitHub credentials are available in this workspace.

## 14. Post-implementation audit and fixes (1.6.0)

An independent audit at commit `8e181c9` reviewed the new flow UI, threading, persistent-profile consent, cleaner independence, packaging and documentation. The auditor ran ruff (pass) and the unittest suite (then 278 tests, OK) plus read-only inspection; no cleaner scripts, GUI or exe were run.

Findings fixed before the final build:

1. **Consent bypass through Advanced pages (high):** saving a temporary profile in Workspace, loading a saved profile in Saved profiles and restoring a saved-profile backup (Saved profiles or backup manager) could activate a persistent profile without the warning. All four paths now call `_show_persistent_warning`, and `test_advanced_save_and_load_also_require_persistent_warning` checks the blocked state, Cancel and acknowledged Continue. If a warning is already open, a new request replaces the pending callback and resets the checkbox.
2. **Literal backslash-n text:** four user-visible error/detail strings in `flow.py` showed `\n`. Fixed.
3. **Stale result after Close environment:** the Identity result now updates the status to "Environment closed" and adds a warning; details are updated too.
4. **Game status after custom folder changes:** `_refresh_game_status_after_folders` re-runs read-only detection when folders are added or removed and when the Folders dialog closes.
5. **Progress screen:** now keeps completed stages (✓), marks the current stage, and shows scan warnings reported by the backend queue. Unused management variables and dead code removed.
6. **Existing UI tests:** updated to acknowledge the persistent warning where needed (`_maybe_consent` helper); `test_ui_flow.py` now has 10 tests.

Final checks after fixes: **279 tests OK** (`Ran 279 tests in 37.222s`), ruff F,E9 pass, `scripts/build.ps1` exit 0. New exe 15,194,260 bytes, version 1.6.0, SHA-256 `f2b439e43d0f82f891d9c9717fe8460806bf0824732d433e62155fce0fa40db7`. ZIP 14,903,228 bytes, SHA-256 `182967f4c48260e69678e237ba9e1c82e3d050e9f357e492f87cb56a42225deb`. Packaged exe copied to a temp folder outside the project: `--version` printed 1.6.0, headless diagnostics exited 0 with frozen build mode and passphrase backup self-test OK, no leftover process.

Remaining limitations: the attached mockup and ROB RUN artwork were unavailable, so bundled covers are original placeholder art; no GitHub remote or credentials exist, so no push/tag/release was published; real Hyper-V/vTPM runs, real-host cleaner runs and non-100% DPI by eye remain unverified on this Windows 11 Home host.
## 15. Lifecycle review and scope correction (1.6.1)

A lifecycle review checked whether the Cleaner, temporary profile and persistent profile deliver their advertised behaviour rather than only app messages, generated identifiers or configuration files.

### Findings before the fix

- **Cleaner:** genuine file operations exist (scan, allow-listed move into a transaction folder, SHA-256 manifest, restore, tamper check, rollback). It runs synchronously as one operation and leaves no background process. Confirmed by the new independent script: 14 fixture files removed in a child process, backup files matched original hashes, a second process restored all files byte-identically, a damaged backup byte was refused and the backup kept. Restore is per file (intact files may be restored), now documented accurately.
- **Temporary profile:** only an app-session record in `session/session.json`; expiry on close/restart works, but no isolated environment existed and no independent diagnostic inside an environment could observe its identity. It was presented too strongly as an isolated testing environment.
- **Persistent profile:** only a saved JSON record in `profiles/`; persistence and the risk warning worked, but no VM/OS isolation existed and no software observed the simulated identifiers. Previous UI text implied an isolated environment.
- **Hyper-V export:** export-only and unverified; applies only MAC addresses and vTPM, not serials/UUID/machine ID/computer name inside a guest. This limitation existed in `HYPERV_VTPM.md` but was not clear enough in the main flow.

### Corrections in 1.6.1

- UI: Identity card now shows `SIMULATION ONLY — NO VM OR OS ISOLATION`, explains that no VM or OS is isolated and games/Windows do not see the values; buttons use **Activate**; identity results use status **Simulated only**, add a Scope row and simulation/export warnings; **End session** replaces **Close environment**; Profiles & Backups and Advanced pages use app-session/simulated wording.
- Persistent warning: states that the app does not create a VM or isolated OS; frames compatibility, licensing, authentication, virtualization, data-loss, reboot, backup and ToS limits as applying to later use of an exported profile in a Hyper-V VM; states Hyper-V export is unverified and limited to MACs and vTPM.
- README: added a Function status table classifying Cleaner as fully implemented (fixture-verified), temporary/persistent profiles as simulated only, a real isolated environment as unsupported in this app, Hyper-V export as export-only/unverified, and real-game cleaning as implemented but not run in automated tests.
- Added `scripts/verify_lifecycles.py` and `docs/LIFECYCLE_VERIFICATION.md`.
- Fixed sidebar status clipping and updated UI tests.

### Verification

- Final build: **279 tests OK** (`Ran 279 tests in 43.019s`), `ruff check src tests scripts --select F,E9` pass. `scripts/verify_lifecycles.py` exit 0 (3 Cleaner checks + 1 simulated profile storage check).
- Packaged exe: 15,193,639 bytes, version 1.6.1, SHA-256 `705009becf7f5c793c7cd5aa1fe976e04799d1a256641da9cf394c7a42c8095f`; archive 14,903,165 bytes, SHA-256 `3251e5ef145ef4d35578ed84c0e08fa7ac7f01badc8a531a9ba8e2a4bdf6a8e2`. Copied outside the project: `--version` 1.6.1, headless diagnostics exit 0. Mock-mode screenshots recaptured for all five flow screens from the 1.6.1 exe.
- Remaining classification: Cleaner fully implemented (real-host run not done by tests); temporary/persistent profile = simulated functionality (storage lifecycle implemented and verified); real isolated environment = unsupported; Hyper-V execution and guest-side identity observation = unverified. The app does not claim a working isolated identity environment.

## 16. Reference-faithful UI redesign (1.7.0)

### Scope

- Redesign the game-first UI to closely match the supplied definitive reference, keep every control functional against existing backends, and preserve simulation-only honesty.
- Preserve the three lifecycles and do not fabricate progress, stages, backups, profiles or success statuses.

### Delivered

- New theme-faithful window chrome: 1160x740 (minimum 1040x680) borderless window, custom title bar with brand mark, title/subtitle, minimize and close, drag-to-move, Windows taskbar/Alt+Tab presence, footer with live status, Profiles/Backups/Settings links and version pill.
- Primary screens rebuilt in `ui/flow.py` with `RoundedCard` panels and canvas line icons: game selection (real read-only detection, ROB RUN/Rust artwork, status, arrow), game function screen (banner, equal Cleaner/Identity Sandbox cards, info strip), identity profile choice (temporary vs persistent, simulation-only explanation), persistent-risk modal (seven risk rows, unchecked acknowledgement, disabled Continue until checked, Cancel), operation progress (real stage markers, lightweight ring/bar animation, indeterminate while scanning or for identity operations, measured determinate bar only for Cleaner file processing, Cancel safely for Cleaner), and completion (green icon only for genuine success; real fields; purple fingerprint/Simulated only for identity; failed/cancelled variants; View Details, Return to Game/Backups).
- Management pages with minimal sidebar: Profiles (active session and End session, real saved profiles, Open/Restore/Remove, statuses, dates, types), Backups (real Cleaner and profile safety backups, metadata, Verify integrity with SHA-256, Restore, Delete, confirmation, real error reporting), Settings (app session, folders/backup settings, legacy Advanced tools, honest about text).
- Fixes found during development: FlowMixin restore callback collision renamed to `_backup_restore_done`; unused/dead UI helper and unused test variable removed; cleaner result adds explicit Verified changes and Errors rows; backup tests aligned with real restore semantics (consumed restored backups disappear; profile restore/delete create safety backups).
- Artwork cropped from the supplied reference into `ui/assets/`; no Roblox logo; Pillow used only as a development tool for cropping and screenshot capture.

### Verification

- **283 tests OK** (`Ran 283 tests in 48.904s` during the final build), `ruff check src tests scripts --select F,E9` pass. `tests/test_ui_flow.py` has 14 tests covering all flow and management paths named above; legacy 14 UI smoke tests including 150% layout pass.
- `scripts/verify_lifecycles.py` exit 0 with unchanged results (14 fixture files cleaned and matched by SHA-256, byte-identical restore, tamper refused, temporary simulated storage discarded across processes, persistent simulated storage reloaded).
- Visual QA: every redesigned screen was captured at 100% scaling from the actual Tk app in mock mode via a temporary PrintWindow driver, inspected and iterated against the reference (home shield/card alignment, banner fit, card corners, progress centering, warning layout, result rows, profiles/backups/settings). `docs/screenshots/` replaced with the 1.7.0 captures; stale screenshots removed.
- Packaged 1.7.0 exe: 15,621,724 bytes, SHA-256 `aec2cf28f138b0985542db98cb5642f86ebb8867c7d36bba06d9fcc60afcbff1`; zip 15,330,833 bytes, SHA-256 `55d58126908eba5f16de15f8883a3a6496bc6e008e9a7e2e0a005a4f8ffa8624`. Copied outside the project: `--version` = 1.7.0; headless mock diagnostics exit 0; mock-mode GUI launched and its actual 1160x740 home window captured from outside the process with bundled artwork and v1.7.0 footer.
- Limits: packaged-exe interaction beyond the home screen was not driven by hand; clicking the Windows taskbar minimize/restore button by hand was not exercised (the minimize/deiconify round-trip and frameless/taskbar style restoration were checked programmatically in the real Tk app); real-host Cleaner cleaning, real Hyper-V/vTPM execution and guest-side identity observation remain unverified/unsupported as before; non-100% DPI by eye was not checked. GitHub push/release was not possible because no remote or credentials exist.

### Independent audit follow-up (1.7.0)

An independent auditor reviewed the worktree before commit. Findings fixed and re-verified:

- **Stale binary:** source fixes and the final package were rebuilt and re-verified after the audit; hashes above are final.
- **False restore copy:** Cleaner restore results now state whether files remain in the backup or the empty backup entry was removed, and the cancelled-restore subtitle states that restored files stay in place while unrestored files stay in the backup. Profile restore results state that the consumed backup was removed and that a safety backup of any replaced profile stays under Backups. Failure copy no longer claims a backup was kept.
- **Diagnostics reload cost:** Cleaner completion now renders diagnostics only when the Diagnostics page is visible, preserving the startup-cost fix.
- **Failed stage indicator:** an error now marks the failed stage on the progress screen, updates the title/detail, and keeps that state visible for 0.9 s before the result screen opens.
- **CLI help crash:** unescaped `%TEMP%` in argparse help was fixed; `--help` exits 0 in source and packaged builds.
- **Dead code and coupling:** removed unused legacy sidebar methods (`_build_sidebar`, `_nav_button`), `_set_progress_steps`, `_game_status_info`, dead ring-icon logic, unused state fields, and unused `_action_btn`/`_pill`/`_back_btn` parameters; UI installation detection now uses public `CleanerService.detect_installations()`.
- **Not changed in this pass (quality follow-up, not release-blocking):** `ui/app.py` and `ui/flow.py` remain large mixed modules with some duplicated card/status scaffolding and a single busy flag shared across mixins. A future refactor should split page modules, centralize the operation gate and add 150% layout assertions for the new management pages.
- **Audit scope note:** the structured scores from the auditor were low on design/quality because of the monolith size and dead code; the functional, honesty and packaging findings above were fixed, and the remaining refactor was deferred to avoid replacing working backend behavior late in the release.

## 17. Version 1.8.0 visual refinement pass

Version 1.8.0 is a visual refinement only. No Cleaner, profile storage, backup or CLI behaviour changed. The layout, navigation, black/purple scheme, compact 1160x740 (minimum 1040x680) window, wording, risk dialogue, progress/result screens and management pages are preserved.

### Changes

- 30 local artwork PNGs: `ui/assets/{robrun,rust}/{card,banner,logo}@{1x,1.25x,1.5x,1.75x,2x}.png`, with DPI-scale selection at runtime. Original ROB RUN desert/traveler scene and white italic split wordmark; original Rust misty outpost scene with public-domain Wikimedia Rust logo mark; compact game logos in headers and cleaner backup rows. Old four cropped PNGs removed. No runtime URLs; Pillow development-only; deterministic `scripts/generate_artwork.py`.
- `RoundedCard`: border width scales with radius, arcs drawn inside the border, body inset inside corners, added `refresh()` to repaint after hidden colour changes; rounded sidebar pills refreshed on page change; stable hover highlight over child controls; fixed action slots; restored full backups content width; rounded warning risk panel, result table and result note; visible secondary/danger button edges and consistent disabled colours; scaled padding and radii.
- Licensing limitation: official Kefir (ROB RUN) and Facepunch (Rust) artwork is not redistributed because no clear redistribution permission exists. Original permitted stand-ins are used and disclosed in README, CHANGELOG, packaged README.txt and the README Artwork section; no game branding is reused for another game and no Roblox logo is used.

### Checks

- `ruff check src tests scripts --select F,E9`: pass.
- Full suite: **289 tests**, OK (`Ran 289 tests in 78.589s`), including new `tests/test_art_assets.py` (4 tests) and two new flow tests (hover stability, minimum-width banner clipping/centering); existing image tests now check all 30 variants and higher-DPI dimensions.
- `scripts/verify_lifecycles.py`: exit 0 with unchanged results (14 fixture files cleaned and SHA-256 matched, byte-identical restore, tamper refused, simulated profile storage across processes).
- Actual Tk app in mock mode with fixture data (PrintWindow development driver): all ten primary/management captures inspected at 100%; home and ROB RUN/Rust game screens inspected at 125% and 150%; minimum-width home/game inspected at 1040x680. Screenshots refreshed in `docs/screenshots/`; 1.7.0 copies kept in `docs/screenshots/before/`; comparison sheet `docs/screenshots/before-after.jpg`; scaling/minimum-width evidence in `docs/screenshots/qa/`.
- Visual defects found and fixed during the pass: square child frames covering rounded card corners; game card artwork clipping its own corners; secondary button boundaries invisible against cards; cramped/misaligned profile and backup action columns; backups content width squeezed from 940 px to 838 px by a misplaced header action frame; stale purple nav border pixels after the sidebar was hidden during the flow; square warning risk panel and result table; no compact game branding on identity/progress/result headers and cleaner backup rows.
- Build and package: `dist\HWIdentitySandbox.exe` 18,351,376 bytes (17.5 MB), SHA-256 `3fcf8f5ac6cd8e3c2ec5d994050a7b138f4c899014e0c3d57f51bf2a48dd0e6b`; `dist\HWIdentitySandbox-1.8.0-win64.zip` 18,058,556 bytes, SHA-256 `ca0753866295e6414b86c96af37dde642ecc654d8e1afeed967e3faf87da9692`; `dist\SHA256SUMS.txt` updated. ZIP integrity test passed. Extracted executable outside the project: `--version` = `Hardware Identity Sandbox 1.8.0`; `--help` exit 0; headless mock diagnostics exit 0; PyInstaller archive listing shows 30 artwork entries; packaged GUI launched, home captured with both card artworks and `v1.8.0`, ROB RUN card click loaded bundled banner, Identity Sandbox click loaded compact ROB RUN logo.

### Limits and not verified

- Official Kefir/Facepunch artwork is not bundled; original artwork is used instead.
- Tk canvas shapes are not anti-aliased; rounded borders show slight pixel stepping on close inspection while remaining geometrically aligned.
- 175%/200% artwork variants exist and pass static dimension checks; they were not viewed on a matching display.
- Rust banner and compact logos in the packaged window, and packaged interaction beyond home, ROB RUN game and identity screens, were not clicked through; they are covered by unit tests and source-app captures.
- GitHub publication: version 1.8.0 is published in the public repository `https://github.com/vBlue-Okinawa/hardware-identity-sandbox` (account `vBlue-Okinawa`, tag `v1.8.0` at commit `b624a3f`, release `v1.8.0`) after the audit found no credentials or personal data in tracked files or history. Release assets were downloaded from GitHub, matched local files byte-for-byte and passed `sha256sum -c`; `releases/latest` resolves to `v1.8.0`. After the repository was made public at the user's request, anonymous downloads were verified again with HTTP 200 and matching checksums; history, tags and release assets stayed unchanged.

## 18. Version 1.8.1 standalone packaging release

Version 1.8.1 changes packaging only: a custom application icon and version 1.8.1. The UI, backend, layout, artwork and behaviour are unchanged from 1.8.0.

### Implemented

- Original purple layers icon on a dark rounded tile, generated by development-only `scripts/generate_icon.py` into `src/hw_identity_sandbox/resources/app.ico` (16, 24, 32, 48, 64, 128, 256 px frames; 41,791 bytes).
- `HWIdentitySandbox.spec`: `icon=` exe resource and `app.ico` bundled as data; unchanged PyInstaller one-file windowed release settings (`console=False`, `debug=False`, `optimize=1`, unused-module excludes, no UPX).
- `ui/app.py`: `_resource_path()` finds bundled/local resources; the Tk root window sets the icon for current and default windows. Version 1.8.1 set in `__init__.py`, `packaging/version_info.txt` and `pyproject.toml`.
- New ICO structure test in `tests/test_art_assets.py`.
- README screenshots recaptured from the 1.8.1 source application in mock mode with fixture data at 100% scaling (development PrintWindow driver): all eleven main captures were viewed and now show the `v1.8.1` footer, and the settings card shows `Hardware Identity Sandbox 1.8.1`. `docs/screenshots/before/`, `docs/screenshots/before-after.jpg` and `docs/screenshots/qa/` were kept unchanged; the persistent warning dialog capture stayed byte-identical because the dialog shows no version text.

### Results

- Full suite: **290 tests**, OK (`Ran 290 tests in 76.051s`); focused artwork/UI flow run after the final icon wiring: 21 tests OK in 21.106 s; `ruff check src tests scripts --select F,E9` pass; `scripts/verify_lifecycles.py` exit 0 with unchanged results.
- `dist/HWIdentitySandbox.exe`: 18,377,251 bytes (17.5 MB), version 1.8.1, SHA-256 `2d5d574ae34c9f2b3095865b0a7db392156d8b377eba93c5c756a4018ac1a4f1`. `dist/HWIdentitySandbox-1.8.1-win64.zip`: 18,095,006 bytes, SHA-256 `ce92abfdaed13e5c86b49dfab9fbc6f3913f662dac40b02443ec55f6ed2f0fd5`. Checksums pass `sha256sum -c`.
- PE checks: x64 machine `0x8664`, PE32+ magic `0x20b`, subsystem `2` (Windows GUI, no console window). Extracted shell icon is the purple layers tray; PyInstaller archive listing contains 30 artwork files plus `app.ico`; running Tk window has non-zero small and large icon handles (`WM_GETICON`).
- Independent run from the extracted ZIP outside the project: `--version` returned `Hardware Identity Sandbox 1.8.1`; `--help` exit 0; headless mock diagnostics exit 0 and wrote a diagnostic report in frozen mode. GUI in mock mode showed one visible 1160x740 window with both card artworks and `v1.8.1`; clicking ROB RUN opened the banner and game-function screen. No console window appeared.
- Published as release `v1.8.1`; release `v1.8.0` at commit `b624a3f`, its tag and assets remain unchanged.

### Limits

- The executable is unsigned, so Windows SmartScreen may warn.
- The one-file executable extracts bundled files to a temporary folder at startup (normal PyInstaller one-file behaviour); startup cost of the new icon is negligible, and the build is about 26 KB larger than 1.8.0.
- Rust banner/compact logo and screens beyond home and the ROB RUN game screen were not clicked through in the packaged 1.8.1 window; they remain covered by tests and earlier packaged/source captures.
- Official Kefir/Facepunch artwork is still not bundled; identity profiles remain simulation data only.
- `docs/screenshots/before/`, `docs/screenshots/before-after.jpg` and `docs/screenshots/qa/` keep the earlier captures (1.7.0 before/after and 1.8.0 QA) unchanged by request, so those images still show the earlier footer version.
