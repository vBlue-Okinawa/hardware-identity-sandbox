# AI handover

Version 1.3.0, 2026-12-30. Read this after `AGENTS.md` and before making changes. It records the current state, hard constraints, verified facts and the next useful work.

## 1. Current status

- Project is complete for version 1.3.0 and builds a standalone executable.
- `dist\HWIdentitySandbox.exe` (11,073,197 bytes, 10.56 MB, version 1.3.0, windowed one-file, unsigned) builds successfully with `scripts\build.ps1`; the final build ran 154 tests in 6.875 s.
- **154 automated tests pass** with mock providers and temporary folders. The full suite passed 12 consecutive runs after the Tk cleanup fix; the expanded suite passed before the final build.
- Shared settings live in `<data_dir>/settings.json`: backup retention (default 30 days / 100 backups / 200 MB, 0 disables one limit, newest always kept) and custom Rust/Robrun paths. Saved-profile and Cleaner backups prune automatically after backup, restore and cleanup.
- Saved-profile backups include `profile_sha256`; restore rejects a mismatch. Legacy 1.2.0 backups without a checksum stay readable and show as `Legacy`. The **Backups...** manager on Saved profiles lists backups, restores or deletes the selected backup, runs **Verify all**, edits retention limits and runs **Remove expired now**. Backup failure still aborts the edit save or delete.
- vTPM readiness requires a running Hyper-V service, all 10 required cmdlets (including `New-SelfSignedCertificate`), Windows 10 or newer, and firmware virtualization/SLAT not explicitly unavailable. `vtpm_readiness_reason(host)` is the single reason text used by the UI, compatibility checks and diagnostics. Home edition has no supported Hyper-V alternative.
- Real read-only CIM/capability scripts were run on the development machine and degrade cleanly.
- The built executable was launched with mock data and inspected in a real window; all five pages, the Backups manager and the Cleaner scan/clean/restore fixture cycle were exercised. The first Backups review found the status line clipped; the dialog was increased to 900x660 and re-reviewed in the rebuilt executable. Screenshots in `docs/screenshots/` are from earlier builds; the Backups dialog is not yet in a saved screenshot.
- Game Cleaner covers Rust, Robrun (ROB RUN) and sandbox data. Rust detection reads Steam's `SteamPath`, registry install path, `libraryfolders.vdf` in `steamapps` and `config`, uninstall entries, known folders and custom settings paths. Host-verified Rust rules cover non-recursive install-root `output_log*.txt` and `<Rust install>\temp` media (`*.webm`, `*.png`, `*.jpg`, `*.jpeg`). Robrun keeps the non-recursive `LocalLow\Kefir\<variant>` log rule. Rules, backup format and limitations are in `docs/CLEANER.md`; QA report is `docs/QA_REPORT.md`.
- Hyper-V provisioning is **export-only and not runtime-verified**. The dev machine is Windows 11 Home without Hyper-V. The generated script was syntax-parsed, not executed. The real host reports 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` present).

## 2. Hard constraints (do not violate)

1. Never modify the host's firmware, SMBIOS, ACPI, disk firmware, boot configuration, registry identity values, network adapter MACs, or physical TPM.
2. Never add driver/filter/WMI-provider replacement, DLL injection, kernel patching, or host-wide spoofing. Simulated identifiers stay in the app sandbox, its files and exports.
3. Never add security-control bypasses, activation/licensing tampering, anti-cheat evasion, or monitoring evasion.
4. The app must not run exported PowerShell, Hyper-V cmdlets, certificate creation, or network changes automatically. Export writes files only; the user runs the script.
5. The app must remain usable without administrator rights. Read-only TPM queries may fail without elevation; handle that as partial inventory, not a crash.
6. Do not send the user's real physical identifiers to logs, reports, tests, screenshots or this repository. UI display is allowed. Logs/reports include counts/states only. Tests and screenshots use mock data.
7. Keep tests isolated: temporary directories, mock providers, parser-only PowerShell checks. Do not run real provider tests against permanent data folders.
8. Do not commit, push, deploy or publish unless the user explicitly asks. Do not change the unrelated `rust-monitor/` folder in this workspace.
9. Keep English documentation in ASD-STE100 style where practical: short sentences, active voice, common words.

## 3. Where things are

| Path | Purpose |
|---|---|
| `src/hw_identity_sandbox/service.py` | The state owner. Start here to understand behavior. |
| `src/hw_identity_sandbox/settings.py` | `BackupPolicy`, `AppSettings`, atomic load/save of `<data_dir>/settings.json`, validation warnings. |
| `src/hw_identity_sandbox/store.py` | Atomic JSON storage, checksummed saved-profile backups/verify/delete/prune/restore, temp session, corrupt-file quarantine, instance lock. |
| `src/hw_identity_sandbox/models.py` | Immutable `HardwareProfile`, `TpmConfig`, validation rules. |
| `src/hw_identity_sandbox/generator.py` | Random generation with physical-collision filtering. |
| `src/hw_identity_sandbox/inventory.py` | `INVENTORY_SCRIPT` and normalization; mock provider. |
| `src/hw_identity_sandbox/capabilities.py` | `CAPABILITY_SCRIPT`, edition/Hyper-V logic; mock provider. |
| `src/hw_identity_sandbox/compatibility.py` | PASS/WARN/FAIL/INFO report. |
| `src/hw_identity_sandbox/provisioning.py` | Bundle manifest, `_PROVISION_TEMPLATE`, README, `export_bundle`. |
| `src/hw_identity_sandbox/cleaner/` | Game Cleaner package: `detector.py` (targeted detection + allow-listed rules), `models.py` (dataclasses/formatting), `service.py` (scan, flat backup clean, restore with size check, pruning, interrupted recovery, report). |
| `src/hw_identity_sandbox/ui/app.py` | Tkinter window. Thin over the services. Cleaner workers use a queue; they never call Tk from worker threads. Includes the Backups manager dialog. |
| `tests/` | 154 tests. See `docs/TESTING.md` for the map. |
| `scripts/build.ps1`, `scripts/test.ps1`, `scripts/benchmark.py` | Reproducible build, test and benchmark. |
| `docs/` | Architecture, vTPM notes, cleaner rules, QA report, testing, handover, benchmark JSON, screenshots. |
| `packaging/launcher.py` | **Required** PyInstaller entry point (absolute import). |
| `HWIdentitySandbox.spec` | PyInstaller spec; points at `packaging/launcher.py`. |

## 4. Commands

```powershell
# Build (creates .venv, installs pinned PyInstaller, runs tests, builds exe)
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1

# Rebuild without tests
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -SkipTests

# Tests only
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1

# Source GUI with mock data and an isolated data folder
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m hw_identity_sandbox --mock-inventory --data-dir "$env:TEMP\hwis-dev"

# Built exe with mock data
.\dist\HWIdentitySandbox.exe --mock-inventory --data-dir "$env:TEMP\hwis-demo"

# Headless report from the windowed exe
.\dist\HWIdentitySandbox.exe --diagnostics --report-out "$env:TEMP\hwis-report.txt"

# Clean Git Bash test command
PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests -v
```

The local build environment is `.venv` with Python 3.12.10 and PyInstaller 6.22.3. `python` on PATH is 3.12.10 with Tk 8.6. There is no .NET SDK, Rust, Go, Node or C compiler on this machine.

## 5. Behavior contract

- **Temporary profile**: stored only in `session/session.json`. Expires on Restart, Shut down, app close, or when a stale session is found at startup. Never listed in Saved profiles.
- **Saved profile**: stored in `profiles/<uuid>.json`. Survives restarts and shutdowns. Edits to name or vTPM mark it dirty; Save changes is required to persist. Save changes backs up the old file first. Delete backs up the profile first. Backups live in `profile-backups/<id>.json`, include `profile_sha256`, and are never scanned by saved-profile listing or the Cleaner. Restore verifies the checksum when present, backs up any replaced current version without pruning, writes the restored profile, removes the used backup, then prunes under the shared policy. Legacy backups without a checksum stay readable as `Legacy`.
- **Backup policy and settings**: `settings.json` holds `backups` limits and `custom_game_paths`. `0` disables one limit; the newest backup is always kept. Invalid values fall back to defaults with warnings; integer fields reject fractions. The Backups manager edits limits through `SandboxService.update_backup_policy`, which prunes profile backups and then attached cleaner backups. Custom Rust paths need `RustClient.exe` or `RustClient_Data`; custom Robrun paths need a Robrun executable or `_Data` folder and help detection only.
- **Workspace**: shows at most one profile. Only one temp draft is kept. Reset on a saved profile clears the workspace only; the library copy stays. Delete in Saved profiles removes the library copy (and clears the workspace if open); the backup allows restore. Restoring a saved profile that is open in the workspace replaces the workspace version and clears the dirty flag. If the workspace has unsaved edits for that profile, the UI asks first.
- **Environment**: starts on app launch. Shut down disables profile actions until Start environment. Restart opens a fresh session. `service.close()` is idempotent and releases lock and log files.
- **Generation**: uses `SystemRandom` by default; seeded RNG only in tests. Rejects any value that normalizes equal to a physical value or repeats inside the profile. Two storage serials and two MACs per generated profile.
- **TPM plan**: always `hyper-v` / `2.0` / `certificate`. Toggle changes `enabled` only. It never applies anything to the host.
- **Export**: three files only: `profile.json`, `provision-hyperv.ps1`, `README.txt`. No execution from the app.
- **Diagnostics**: never include raw physical or simulated identifier values. Provider error text and paths may appear.

## 6. Pitfalls already hit (do not reintroduce)

1. **PyInstaller entry and relative imports**: building `src/hw_identity_sandbox/__main__.py` directly fails at runtime with "attempted relative import with no known parent package". The spec must use `packaging/launcher.py`, which imports `hw_identity_sandbox.cli` absolutely. `python -m hw_identity_sandbox` still uses `__main__.py`.
2. **Open log files block Windows temp deletion**: a global logger shared by services caused WinError 32 in tests. Each service gets a random logger name, and `close()` calls `close_logging()` to remove/close handlers. If you add a service-level resource, close it in `close()` and make `close()` idempotent.
3. **Stale in-memory session**: `store.save_temporary` now returns the updated `SessionState`; after `remove_temporary`, call `_reload_session_locked()`. Missing this caused temp counts of 0 and temp profiles not expiring in tests. Test both in-memory properties and on-disk session state.
4. **Tk `textvariable` plus `text=`**: configuring `text=` on a Label bound to a `StringVar` is overridden by the variable. Set the variable (`compat_overall_var.set(label)`) and configure only colors on the widget.
5. **Tkinter UIA/pixel input**: Tk buttons have no accessible names, so UIA `Invoke` on them may be a no-op. Pixel clicks with `delivery_mode:"foreground"` worked for review. The Alt+F4 hotkey tool call stalled once even though the window closed; check the process/window and log before retrying. Do not move the user's mouse except for a requested visual review like the one done for this release.
6. **Tcl/Tk after callbacks after destroy**: cancel `_initial_refresh_id` in UI tests; the background worker catches errors when posting `_finish` to a closed window.
7. **Mock vs screenshot honesty**: all screenshots use mock data. The title bar says "Mock data" and the UI subtitle says mock. Keep that.
8. **Quarantine, not delete**: corrupt files are renamed with `.corrupt-<stamp>` and skipped. Do not change to silent deletion without user approval.
9. **`service.delete_saved` ID handling**: invalid IDs now raise `ValidationError` from `delete_saved`; keep that wrapping when editing the method.
10. **`Diagnostics` save errors**: `save_diagnostics_report` catches `SandboxError` and `OSError`; unexpected encoding errors are unlikely because text is plain.
11. **Tk Variables must be collected on the main thread**: `tkinter.Variable.__del__` calls Tcl. If a cleaner worker thread triggers garbage collection of old Tk variables, the Tcl call blocks and the worker never finishes. The UI smoke test destroys the app, clears `self.app`, deletes the local reference and runs `gc.collect()` on the main thread. Keep that cleanup. The production app has one root alive for its lifetime; do not create/destroy Tk roots inside worker threads.
12. **Backups dialog height**: Treeview requested height plus fixed rows can clip the last packed widget. The dialog uses 900x660 with a 7-row tree and minimum 760x590. Re-check at 100% scaling if you add rows.
13. **Cleaner queue ordering**: `_on_cleaner_scan`, `_on_cleaner_clean` and `_on_cleaner_restore` start the worker job before progress/render updates, and `_start_cleaner_job` catches handler exceptions and clears `_cleaner_busy`. Preserve this; otherwise a cosmetic exception leaves the page locked in a busy state.
14. **Fixture registry isolation (audit incident)**: passing `env` to `CleanerService` only overrides folder paths; it does not stop real uninstall/Steam registry reads. During the 1.3.0 audit an ad-hoc script omitted `registry_reader`, discovered the real Rust install and cleaned 102 real allow-listed log/temp-cache files into a temporary backup that was then removed. The constructor now raises `ValueError` when `env` is given without `registry_reader`. Always pass an empty/fake registry for fixtures and never call `clean()` on a real-registry plan outside an explicit user request.
15. **Restore pruning order**: `restore_profile_backup` calls `backup_saved(..., prune=False)` and prunes only after the restored file is written and the used backup is removed. Do not restore automatic pruning in `backup_saved` for the restore path; a tight `max_backups` would delete the selected backup before write.
16. **Custom path markers**: only folders with `RustClient.exe` or `RustClient_Data` get Rust install-root/temp rules. Do not relax this without real install verification; otherwise a misconfigured custom path could target personal media in a `temp` folder. Custom Robrun paths are detection-only.

## 7. What was verified (and how)

- 154 unit tests, mock providers only, temporary folders: pass. Static `ruff --select F,E9` passes. Build 1.3.0 and headless diagnostics pass (`--version` = `Hardware Identity Sandbox 1.3.0`, exit 0, backup policy/storage/integrity and vTPM readiness lines present).
- PowerShell parser check of exported script, vTPM on and off: pass (parse only, no execution). The generated and exported script preflight now checks all 10 required cmdlets.
- Real provider diagnostics on the dev host: pass. 11 rows, 9 available; `Win32_Tpm` access denied without elevation; Windows 11 Home / no Hyper-V correctly warned; 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` present); `vtpm_host_ready=False`.
- Built 1.3.0 exe launched with mock data and inspected in a real window: Workspace, Saved profiles, Backups manager (list, select, Verify all, retention fields, visible status line after height fix), Cleaner fixture clean/restore (2 files, 3.0 KB), Compatibility and Diagnostics pages, clean close. Screenshots saved under `docs/screenshots/` are from earlier builds.
- Real host read-only Cleaner scan: Rust at `C:\Program Files (x86)\Steam\steamapps\common\Rust` with install-root `output_log.txt` (34 KB) and `temp` media cache (101 files, 45.2 MB); Robrun LocalLow logs 2 files (669.8 KB). No real file was cleaned.
- Benchmark 1.3.0: scan 933.8 ms, clean + backup 1,500.8 ms, restore 1,543.3 ms (4,001 files); scan allocation peak 0.41 MB; GUI ready 670.9 ms; GUI peak 47.2 MB; headless 961.8 ms / 36.5 MB; exe 10.56 MB.

## 8. Known gaps and suggested next steps

Priority order:

1. **Validate the Hyper-V script on a Hyper-V-capable host.** Run `provision-hyperv.ps1` elevated on Windows 11 Pro/Enterprise/Education or Server with Hyper-V enabled. Confirm the 10-cmdlet preflight passes, `Set-VMKeyProtector -VMName $VMName -KeyProtector $keyProtector` accepts the exported PFX bytes in the target Windows version, `Enable-VMTPM` succeeds, and the VM starts with vTPM. Record cmdlet output and any parameter changes. Update `_PROVISION_TEMPLATE`, parser tests and `docs/HYPERV_VTPM.md`.
2. **Check real `Win32_Tpm` with elevation** and confirm the physical TPM row summary. Keep the non-elevated "Access denied" path as partial inventory.
3. **Visual check at 125%/150% DPI** and at the minimum window size, including the 900x660 Backups dialog. A programmatic 150% layout test exists; by-eye review is still 100% only. Adjust only `S()`-scaled sizes and wraplengths.
4. **Test on Windows 10 and Windows Pro/Enterprise**, including an elevated run and the Host/vTPM readiness paths. Do not claim these until recorded.
5. **Optional UX additions** (ask the user first; do not add unrequested scope):
   - a folder-picker for custom Rust/Robrun paths (currently `settings.json` only);
   - rename saved profiles directly in the library;
   - duplicate a saved profile;
   - JSON import with a validation preview (currently intentionally absent);
   - an explicit confirmation summary before exporting a dirty saved profile from the workspace (currently exports the current in-memory values; saved-page export uses the stored version).
6. **Code signing/installer** if distribution grows. Not needed for local use.
7. **Remaining known limits**: backups are not encrypted; Cleaner restore verifies size, not a cryptographic checksum; session recovery expires stale temporary profiles and logs notes but does not resume a session; no Revo comparison; real game layouts verified on one host install each.

## 12. Version 1.3.0 notes

- **New module:** `settings.py` (`SETTINGS_SCHEMA=1`, `BackupPolicy`, `AppSettings`, `load_settings`, `save_settings`, `settings_path`). `settings.json` is optional; default values apply when missing. Invalid fields warn and fall back per field. `save_settings` imports `atomic_write_json` lazily.
- **Store/service APIs:** `ProfileStore`/`SandboxService` expose `list_profile_backups`, `restore_profile_backup(backup_id=None)`, `prune_profile_backups()`, `verify_profile_backups() -> BackupIntegrityReport`, `delete_profile_backup(id)`, and `update_backup_policy(max_age_days=..., max_backups=..., max_total_mb=...)`. Store uses `profile.settings.backup_policy`; service loads settings at construction and catches store warnings. `backup_saved(profile_id, reason=..., prune=True)` writes `profile_sha256` and prunes after writing when `prune=True`; restore passes `prune=False`, writes the target, unlinks the used backup, then prunes. `_parse_profile_backup` rejects checksum mismatch and marks checksum-less legacy wrappers `verified=False`. Service policy updates/prunes call the attached cleaner after releasing the service lock (`_prune_cleaner_backups`).
- **Cleaner service:** `prune_backups(policy=None)` runs after completed clean, after a full restore with no errors, and on service policy update or **Remove expired now**. `restore_backup` checks backup file size against manifest before moving; fully restored folders are removed. New backups use flat `files/<index:05d>-<basename>`; parser still accepts old nested layout. Scan keeps `(relative, size)` per file from one stat, caches parent link checks and uses microsecond transaction IDs. Diagnostics lists policy, custom path counts, detected installations and backups. `CleanerService(env=..., registry_reader=None)` raises `ValueError`.
- **Detector:** Steam roots from `HKCU\Software\Valve\Steam` `SteamPath` and `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath`; `libraryfolders.vdf` in `steamapps` and `config`; cleaned quoted uninstall paths; custom `settings.custom_rust_paths` / `custom_robrun_paths`. Custom Rust needs `RustClient.exe`/`RustClient_Data`; custom Robrun needs an exe/`_Data`; custom Robrun is detection-only. Verified Rust rules: `rust_install_root_logs` (install root, `output_log*.txt`, non-recursive) and `rust_install_temp` (`<Rust>\temp`, `*.webm`, `*.png`, `*.jpg`, `*.jpeg`, non-recursive), applied only when the install folder has Rust markers.
- **Capabilities/compatibility:** `HYPERV_REQUIRED_CMDLETS` has 10 entries including `New-SelfSignedCertificate`. `windows_build_supported` requires build >= 10240 (unknown allowed). `cpu_virtualization_ready` is true when `hypervisor_present` is true; otherwise false only for explicit `False` firmware virtualization or SLAT. `vtpm_host_ready` combines Windows, PowerShell, build, edition, running service, all 10 cmdlets and CPU readiness. `vtpm_readiness_reason(host)` is shared by `compatibility.py`, `ui/app.py` and `service.diagnostics_report()`. `provisioning.py` preflight lists missing cmdlets.
- **UI:** `saved_backups_btn` opens `_open_backup_manager()` (900x660, min 760x590, 7-row tree). `_bm_tree`, `_bm_policy_vars`, `_render_backup_manager`, `_on_bm_select/restore/delete/verify/save_policy/prune`, `_close_backup_manager`. The manager calls service APIs and refreshes status in `_bm_status_var`. Startup recovery notes are shown as a toast after startup. Cleaner job ordering and handler guards are described in pitfall 13.
- **Spec:** `HWIdentitySandbox.spec` excludes unused stdlib modules and sets `optimize=1`; executable 10.56 MB. Version 1.3.0 is consistent in `__init__.py`, `pyproject.toml`, `packaging/version_info.txt` and docs.
- **Tests:** 154 total (test_models_generator 12, test_store_session 22, test_inventory_capabilities 20, test_compatibility_provisioning 23, test_service 32, test_cleaner 35, test_ui_smoke 10). `test_ui_smoke._destroy_app` clears `self.app`, deletes the local app reference and calls `gc.collect()` on the main thread. `_wait_cleaner` timeout is 20 s and reports `_cleaner_busy`, status and thread stacks on failure. The 150% DPI layout test runs in a subprocess. Newer tests cover tight-retention restore ordering, fraction rejection, present-hypervisor readiness, custom path marker rejection, fixture registry guard, cleaner prune after restore, and service policy prune of attached cleaner backups.
- **Audit incident:** the independent audit's ad-hoc fixture script omitted `registry_reader`, cleaned 102 real Rust log/temp-cache files and lost them with its temporary data folder. The constructor guard (pitfall 14) is the permanent mitigation. This is disclosed in `docs/QA_REPORT.md` section 10.

## 9. Definition of done for future changes

- `scripts\build.ps1` succeeds; all tests pass; exe is rebuilt if runtime code changed.
- UI changes were looked at in a real window or explicitly reported as not viewed.
- Docs updated: README for behavior/options, ARCHITECTURE for structure/schema, TESTING for new checks/results, this file for state/gaps.
- No raw physical identifiers in logs, reports, tests, docs or screenshots.
- If a vTPM or Hyper-V command was actually executed on a capable host, record exactly what ran and the result; otherwise keep the "not runtime-verified" note.

## 10. Game Cleaner and host-readiness notes (version 1.1.2)

- Entry points: `CleanerService(data_dir, sandbox_service=..., env=..., registry_reader=..., logger=...)`; `scan() -> ScanResult`; `clean(plan, groups, progress=...) -> CleanupResult`; `list_backups()`; `restore_backup(backup_id=None)`; `recover_interrupted()`; `diagnostics_report()`.
- UI creates a default `CleanerService` when one is not passed to `SandboxApp`; tests pass a fixture-env cleaner. `service.cleaner` is set by the UI so `SandboxService.diagnostics_report()` appends the cleaner section. CLI `run_diagnostics` also attaches a cleaner (no scan).
- Detection never scans the whole disk. Rust uses default Program Files Steam, `libraryfolders.vdf`, uninstall entries and `%LOCALAPPDATA%\Rust`. Robrun uses uninstall entries and `Robrun` / `Rob Run` / `ROB RUN` / `ROBRUN` folders, `%LOCALAPPDATA%\<variant>` data, and `EnvironmentPaths.local_low / Kefir / <variant>` data folders. Real host verification (read-only): `LocalLow\Kefir\ROB RUN` holds `Player.log` and `Player-prev.log`; `robrun_locallow_logs` targets only direct log files with `recursive=False`. All rules are built in `detector.build_rules`.
- Safety invariants: only files under current rule roots and matching the rule patterns; deny words/segments skip configs, saves, credentials, security and anti-cheat folders; symlinks/junctions are skipped; cleanup re-checks rule ID, root, pattern, deny words, depth and minimum age; restore re-checks roots, relative paths and every parent folder; backup paths must be under `files/`; restore never overwrites existing files. Scan recovers interrupted cleanups before building the preview; malformed manifests are ignored with a warning.
- UI backup cache: `_refresh_cleaner_backups()` updates `_cleaner_backups` on the UI thread only when no cleaner job is busy. `_render_cleaner()` uses the cache and never blocks on the cleaner lock during background system refreshes.
- Host readiness: `CAPABILITY_SCRIPT` reports `hyperv_service` and `hyperv_cmdlets_missing` for 9 Hyper-V cmdlets used by the provisioning script. `HostCapabilities.hyperv_installed` means service installed (including stopped); `hyperv_running` means exactly `Running`; `hyperv_cmdlets_ready` means missing tuple is empty; `vtpm_host_ready` requires Windows, PowerShell, a supporting edition, `Running`, and an empty missing-cmdlet tuple. `None` missing tuple means not checked and is not ready. Compatibility `host_hyperv` and `profile_tpm`, the UI callout and diagnostics explain stopped/missing states.
- Backup invariant: `cleaner/transactions/<id>/manifest.json` is written as `in_progress` before any move. Same-volume files move with `os.replace`; cross-volume copies to `.part` then replaces then unlinks. Success marks `completed`. Any `in_progress` manifest is rolled back on next `CleanerService` creation/scan; conflicts mark `needs_attention` and keep the backup.
- Sandbox cleanup: `CleanerService._purge_sandbox_temp()` calls `SandboxService.purge_temporary_profiles()` when the service is started; otherwise it calls `ProfileStore.clear_temporary()`. Saved profiles are never deleted. `Profiles/session` leftovers are `*.corrupt-*` and `.*.tmp` older than 10 minutes.
- Regression fixes: `SandboxService.load_saved` loads first then expires temp; `generate_profile` generates then uses `store.save_temporary(..., replace_all=True)`; environment open reads saved profiles and opens session before committing state; `run_gui` initializes `service=None`; export refuses existing bundle files and rolls back partial writes; Hyper-V script rejects non-Internal reused switches.
- Robrun layout verified read-only on this host (1.1.1): uninstall entry `ROB RUN` (Kefir) points to `Steam\steamapps\common\Rob Run`; `ROB RUN_Data\Cache` and `LocalLow\Unity\Kefir_ROB RUN` were empty; no `%LOCALAPPDATA%\Robrun` or Robrun `CrashDumps` files existed. A read-only scan listed only the two LocalLow logs. Real game files were not cleaned. Only one Steam install was checked; other stores/versions are unverified.
- Known gaps to address next: no Revo Uninstaller comparison was measured; Robrun cache/media/Sentry cleanup is intentionally not implemented; profile backups are not encrypted and are not pruned automatically; the Saved-page restore button restores only the newest backup (the service/store API accepts a selected backup ID); the 1.2.0 Saved-page restore button was Tk-smoke-tested but not visually reviewed in the built window; Hyper-V script still unexecuted; vTPM readiness checks cmdlet existence with `Get-Command`, not cmdlet execution or actual Hyper-V VM creation.

## 11. Saved-profile backup notes (version 1.2.0)

- `ProfileStore` owns `profile_backups_dir = data_dir / "profile-backups"`, `ProfileBackupRecord`, `backup_saved(profile_id, reason)`, `list_profile_backups()` and `restore_profile_backup(backup_id=None)`. Backup reasons are `edit`, `delete` and `restore`. Wrapper schema version is 1 and stores `profile_id`, full saved `HardwareProfile`, timestamp and backup ID.
- Invariants: the backup is written before `save_current` overwrites or `delete_saved` removes a saved file; a backup failure raises `StorageError` and leaves the library unchanged. Restore backs up any existing target first, writes the restored profile atomically, then removes the used backup. Malformed backup wrappers are skipped with a warning and never quarantined. `current_profile` is updated only when it is the same saved profile; temporary or other saved profiles in the workspace are not touched.
- Temporary-profile flows create no saved-profile backups. Unsaved workspace edits do not create backups until Save changes. Backups are stored separately so `profiles/*.json` scans and Cleaner rules ignore them.
- UI: `saved_restore_btn` on the Saved profiles page, `_saved_backups` cache refreshed in `_render_saved()`, `_on_restore_saved_backup()` confirms only when the open saved profile has unsaved edits. `saved_count_var` shows `N saved profiles` plus `· M backups` when backups exist. Delete text now says a backup is saved automatically.
