# Changelog

All notable changes to Hardware Identity Sandbox. Version numbers match the application, the executable resource and the documentation.

## 1.3.0 - 2026-12-30

### Backup management

- Added `<data_dir>/settings.json` with a shared backup retention policy (`max_age_days=30`, `max_backups=100`, `max_total_mb=200`; `0` disables one limit). The newest backup is always kept.
- Saved-profile and Cleaner backups now prune automatically after a backup is created, after a restore and after a cleanup. Invalid settings fall back to defaults with a warning.
- Saved-profile backups store a SHA-256 checksum (`profile_sha256`). Restore rejects a backup with a checksum mismatch. Legacy 1.2.0 backups without a checksum stay readable and are labelled "Legacy" instead of "Verified".
- Restore defers backup pruning until after the restored profile is written, so a tight retention limit cannot remove the selected backup before write or cause a false cleanup warning.
- `max_backups` in `settings.json` rejects fractional values with a warning instead of silently truncating.
- Saved-profile backup records include size and verification state. Added `verify_profile_backups`, `delete_profile_backup`, `prune_profile_backups` and `update_backup_policy` to the store and service.
- Added **Backups...** on the Saved profiles page. The manager lists every backup, restores or deletes the selected backup, runs **Verify all**, edits retention limits and runs **Remove expired now**.
- Cleaner backups use a flat `files/<index:05d>-<basename>` layout. Restore verifies the backed-up file size against the manifest before moving it. Fully restored transaction folders are removed, and older cleaner backups prune after a full restore, after cleanup, on a policy change and on **Remove expired now**.
- Cleaner backup policy and custom path counts appear in the Diagnostics report.
- Backup and transaction IDs use microsecond timestamps plus a random suffix for deterministic newest-first ordering.

### Game Cleaner

- Rust detection now reads Steam's `SteamPath` (HKCU) and `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath`, plus `libraryfolders.vdf` in `steamapps` and `config`.
- Added custom installation directories from `settings.json` (`custom_game_paths.rust` and `custom_game_paths.robrun`). Custom Rust paths must contain `RustClient.exe` or `RustClient_Data`; custom Robrun paths must contain a Robrun executable or `_Data` folder. Custom Robrun paths help detection only; cleanup stays on verified data/log rules.
- `CleanerService` rejects a custom `env` without an explicit `registry_reader`. This stops fixture or QA scripts from accidentally reading the real registry and cleaning real install paths.
- Added host-verified Rust rules: `output_log*.txt` directly in the install root (not recursive) and downloaded media cache in `<Rust install>\temp` (`*.webm`, `*.png`, `*.jpg`, `*.jpeg`, not recursive).
- Optimised scanning: one `stat` per file, cached link checks for parent folders, and fewer allocations. Scan allocation peak dropped from 0.89 MB to 0.41 MB.
- Cleaner backup policy and custom path counts appear in the Diagnostics report.
- Restore now checks file size before moving and uses a cached parent-directory validation set.

### Hardware identity and compatibility

- `HYPERV_REQUIRED_CMDLETS` now has 10 entries and includes `New-SelfSignedCertificate`. The provisioning script preflight checks all 10 and reports the missing names.
- Readiness now also requires a supported Windows build (Windows 10 or newer) and checks firmware virtualization and SLAT. Unknown values are not treated as failures; explicit `False` blocks readiness with a specific message, unless a hypervisor is already present (then the legacy firmware flag is ignored).
- Added `vtpm_readiness_reason()` as the single source for readiness text used by the Compatibility page, the vTPM callout and diagnostics. It states that Windows Home has no supported Hyper-V alternative.
- Compatibility warns about old Windows builds and unavailable CPU virtualization/SLAT.
- Diagnostics includes backup policy, backup storage, integrity results, startup recovery details and vTPM readiness detail. Startup recovery notes are shown as a toast.
- Profile generation rejects collisions with saved-profile values in addition to physical values.
- Deleting an unknown saved-profile ID raises `ValidationError` instead of `ValueError`.

### UI and stability

- Fixed the Backups dialog height so the status line and retention buttons are fully visible at 100% scaling.
- Cleaner completion and progress handlers are guarded; a failed cosmetic update no longer leaves the page locked in a busy state.
- UI smoke tests now collect Tk objects on the main thread after destroying a window. This fixes a deadlock where a cleaner worker thread ran `tkinter.Variable.__del__` and blocked on a Tcl call.
- The high-DPI layout test runs in an isolated subprocess.
- Fixed a flaky diagnostics test that compared the `Generated (UTC)` timestamp line.

### Performance

- Executable size: 10.56 MB (from 10.75 MB). PyInstaller excludes unused standard-library modules and uses `optimize=1`.
- Cleaner scan (4,001 files): 933.8 ms wall, 0.41 MB allocation peak (baseline 914 ms, 0.89 MB peak).
- Cleanup + backup: 1,500.8 ms (baseline 1,740 ms). Restore: 1,543.3 ms (baseline 1,850 ms).
- Packaged GUI window ready: 670.9 ms median (baseline 664 ms). Packaged GUI peak working set: 47.2 MB (baseline 47.1 MB). Headless diagnostics: 961.8 ms and 36.5 MB (baseline 875 ms and 36.4 MB). Startup and memory are within run noise; timings are machine-specific.

### Tests and documentation

- Test suite grew from 125 to 154 tests. Added coverage for backup policy, checksums, legacy backups, pruning, verify/delete, backup manager dialog, restore ordering under tight retention, Steam registry detection, custom paths and marker validation, Rust `temp` cache and root logs, size-mismatch restore, cleaner prune after restore and policy change, fixture registry guard, 10 cmdlets, CPU virtualization/SLAT and present-hypervisor override, old Windows builds, generation collisions and invalid delete IDs.
- Version 1.3.0 is used in `__init__.py`, `pyproject.toml`, `packaging/version_info.txt` and the documentation.
- Added this changelog. Updated README, architecture, Cleaner, testing, QA report, vTPM notes and AI handover.

### Known limits in 1.3.0

- The Hyper-V provisioning script is still not executed. The development host is Windows 11 Home with no Hyper-V.
- Windows 10, Windows Pro/Enterprise, elevated TPM queries, ARM64 and non-English Windows were not tested.
- DPI above 100% was checked by a programmatic layout test, not by eye.
- Revo Uninstaller is not installed; no side-by-side comparison was measured.
- Backups are plain local files and are not encrypted. The executable is unsigned.
- Cleaner custom paths are file-based in `settings.json`; there is no folder-picker UI yet.
- Hyper-V remains the only vTPM backend. No supported alternative exists on Windows Home.

## 1.2.0 - 2026-12-29

- Added automatic saved-profile backups before edit, delete and restore in `profile-backups/<id>.json`.
- Added **Restore last backup** on the Saved profiles page. A restore backs up the replaced version first, so it can be undone.
- Backup failure now blocks the edit save or delete and leaves the library unchanged.
- Added tests for backup round trips, restore chains, malformed backups and the Saved-page restore path (125 tests total).
- Rebuilt the executable (10.75 MB).

## 1.1.2 - 2026-12-29

- vTPM readiness now requires a running `vmms` service and all 9 required Hyper-V cmdlets. Missing cmdlet data is not ready.
- The UI vTPM callout and diagnostics explain stopped-service, missing-cmdlet and unchecked states.
- Cleaner scans recover interrupted transactions before building the preview; cleanup rechecks rule ID, root, patterns, deny words, depth and minimum age; restore rejects linked parents and only trusts backup paths under `files/`.
- Malformed manifests are ignored with a warning. `needs_attention` transactions keep warning.
- The UI caches cleaner backup records so background refreshes do not block on the cleaner lock.
- Added tests for stopped service, missing cmdlets and unchecked cmdlets (118 tests total).

## 1.1.1 - 2026-12-29

- Verified the real Robrun layout read-only: install `Steam\steamapps\common\Rob Run`, logs under `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN`.
- Added the non-recursive `LocalLow\Kefir\<variant>` log rule. Settings, saves, media, Sentry and install files stay protected.
- Rebuilt the executable (10.75 MB, 110 tests).

## 1.1.0 - 2026-12-29

- Added the Game Cleaner page for Rust, Robrun (ROB RUN) and sandbox test data: targeted detection, cleanup preview, one-click clean with backup, one-click restore, crash-safe manifest, interrupted-cleanup rollback and Diagnostics section.
- Background scan/clean/restore uses a worker queue; workers never call Tk directly.
- Audit fixes: saved-profile load validates before expiring a temp draft; generation writes the replacement atomically; GUI startup closes a missing service safely; restart commits state only after the new session opens; exported Hyper-V script refuses an existing non-Internal switch; export refuses overwrite and rolls back partial files; duplicate case-folded rule roots are skipped.
- Same-volume atomic moves replaced copying for cleanup. Benchmark now measures the real child process.
- Added 27 tests (109 total).

## 1.0.0 - 2026-12-29

- Initial release: read-only physical hardware inventory, isolated simulated profiles, temporary and saved profile lifecycle, stale-session expiry, compatibility checks, redacted diagnostics, VM bundle export with optional user-run Hyper-V vTPM provisioner, and a standalone windowed executable.
