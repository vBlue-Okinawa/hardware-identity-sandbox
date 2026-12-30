# Changelog

All notable changes to Hardware Identity Sandbox. Version numbers match the application, the executable resource and the documentation.

## 1.4.0 - 2026-12-30

### Safety and test isolation

- Added `isolation.py` with a fail-closed fixture boundary. Any `CleanerService(env=...)` must also pass `registry_reader` and now computes one narrow boundary from the temporary data folder and environment roots. The boundary must be inside the system temporary folder in a unique subfolder; a fixture pointed at a permanent folder (for example Documents or a real game folder) raises `IsolationError`. Rules, custom paths, detected installs, backup folders and restore targets outside that boundary are ignored or refused.
- Fixture backups record their isolation boundary. Backups belonging to another environment, or whose manifest paths leave the boundary, are never listed, restored, pruned or deleted. Legacy fixture backups without the field are accepted only when every root is inside the current boundary.
- Real-host cleaning now requires explicit confirmation in the UI (`confirm_real_host=True` in the service API). The UI shows file count, size and locations in the confirmation dialog. A real-mode clean is refused when the cleaner backup folder is inside the system temporary folder, so temporary cleanup cannot delete real-file backups.
- Added regression tests for the 1.3.0 audit incident: a fixture environment plus a registry entry pointing at an outside install produces no candidates and never touches outside files; env without a registry reader and broad/mixed fixture roots fail before the store is created.
- Preserved the audit-incident disclosure in `docs/QA_REPORT.md`, `docs/AI_HANDOVER.md`, `docs/CLEANER.md`, `AGENTS.md` and this changelog.

### Backup management

- Cleaner backups now store a SHA-256 checksum of every backed-up file (plaintext before optional encryption) and record `checksum_algorithm`, `encryption`, per-item `backup_size`/`sha256` and total `stored_bytes`. Restore and `verify_backups()` check size and SHA-256. Tampered or damaged backups are refused and kept for inspection. Legacy 1.3.0 cleaner backups without checksums remain readable and are labelled legacy.
- Optional backup encryption with Windows DPAPI (`CryptProtectData`, per-user and per-computer) for new saved-profile and cleaner backups, controlled by `backup_security.encrypt_backups` in `settings.json` or the encryption checkbox in the Backups manager. Encrypted files start with `HWIS-ENC1` and are decrypted only for verified restore/read. Encryption is off by default. Encrypted backups cannot be opened by another Windows account or computer.
- Cleaner backups dialog (**Backups...** on the Cleaner page) lists creation date, game/option, file count, original content size, stored size, integrity state (SHA-256 or Legacy) and encryption state. The detail area shows original locations and storage use. Actions: Restore selected, Delete selected, Verify all, Close. Selected restore, verify and delete run on a worker thread.
- Clearer backup errors explain that the backup was kept and suggest the next step when integrity, decryption, file-lock or settings problems occur.
- Added edge-case tests for extremely restrictive retention limits (tiny age and size, count 1), newest-backup protection, zero limits disabling pruning, and encrypted/tampered/legacy cleaner backups.

### Cleaner and folder picker

- Added **Folders...** on the Cleaner page: a graphical dialog to add Rust or Robrun installation folders with the system folder picker, or remove a saved custom folder without deleting files. Folders are validated before saving (Rust needs `RustClient.exe` or `RustClient_Data`; Robrun needs an executable or `_Data` folder) and must be inside an isolated fixture boundary when the cleaner is isolated.
- Opening the Cleaner tab still scans automatically. **Cancel scan** stops a read-only scan safely; cleanup and restore keep their atomic rollback/backup guarantees and are not interrupted mid-transaction.
- Cleanup creates a backup before moving each file; the UI confirmation now lists real locations before a real-host cleanup. Error dialogs for scan, restore and delete now name recovery options.

### Reliability, session recovery and UI

- Session recovery notes now include the previous session start time when stale temporary profiles expire. Corrupt session/profile quarantine, interrupted cleaner rollback and startup notes remain. A session is still not resumed.
- New cleaner and folder dialogs are DPI-scaled, have minimum sizes, and were added to the 150% programmatic layout test. All cleaner jobs remain off the UI thread; new verify and delete jobs use the same guarded queue.
- Fixed Tk cleanup and worker-thread rules remain in force. No new blocking Tk calls run from worker threads.

### Performance (same 4,001-file fixture and script as 1.3.0)

- Scan: 693.8 ms (1.3.0: 933.8 ms; allocation peak 0.41 MB unchanged).
- Cleanup + backup: 2,546.5 ms (1.3.0: 1,500.8 ms). Restore: 3,656.1 ms (1.3.0: 1,543.3 ms). The increase is the mandatory per-file SHA-256 read of all 4,001 backup files, even after reducing restore/verify to one open per file and using `hashlib.file_digest`.
- Packaged GUI ready 717.1 ms (1.3.0: 670.9 ms), GUI peak 47.5 MB (47.2 MB), headless diagnostics 897.0 ms / 36.7 MB (1.3.0: 961.8 ms / 36.5 MB), executable 10.6 MB (10.56 MB). Timings are machine-specific.

### Tests and documentation

- Test suite grew from 154 to **182 tests**: new `tests/test_safety_backups.py` (25 tests), three new UI smoke tests (cleaner backups dialog metadata/selected restore/verify/delete, folder picker, encryption checkbox), an extended 150% DPI layout check for the new dialogs, and a previous-session-start recovery assertion. Final build ran all 182 tests in 15.531 s and produced `dist\HWIdentitySandbox.exe` (11,113,338 bytes, 10.6 MB).
- Version 1.4.0 is used in `__init__.py`, `pyproject.toml`, `packaging/version_info.txt` and the documentation. Updated README, architecture, Cleaner, testing, QA report, vTPM notes, AGENTS and AI handover.

### Independent audit follow-up

- The independent audits ran only `ruff --select F,E9` and the unittest suite on isolated fixtures (no ad-hoc cleaner scripts, no real files or registry). The first audit reported four defects; a follow-up audit found one remaining pre-existing size-record defect. All five are fixed and covered by tests.
- Fixture boundary must now be inside the system temporary folder. A non-temp fixture boundary (for example a permanent game or Documents folder) raises `IsolationError` before any store or folder is created.
- A missing or non-regular backup file is now an error. Missing items stay in the backup record and the backup folder is kept; a backup with errors and no remaining items becomes `needs_attention`, never `restored`.
- Interrupted-cleanup rollback now trusts the backed-up plaintext size when an in-progress manifest has only a stale scan-time size (for example a log that grew). Completed and legacy backups still enforce manifest size; completed backups enforce SHA-256.
- The Cleaner backups dialog now uses the UI-thread backup cache while a cleaner worker is busy instead of calling `list_backups()` on the UI thread, so opening it beside a scan/restore/verify/delete cannot freeze the window. A UI test checks this.
- Unencrypted cleanup now records each item's size from the move-time stat, not the scan-time size. A log that grows between scan and clean is backed up with the correct manifest size, so Verify all and restore succeed. A regression test scans, appends to the file, cleans, verifies and restores the exact grown bytes. Interrupted rollback also records an error if neither the original nor the backup exists for an in-progress item.
- Manifest `transaction_id` must match its transaction folder name. Cleaner retention now measures stored backup bytes (including encryption overhead), falling back to content bytes for legacy manifests. The dialog integrity column now reads `SHA-256 recorded` (or `Legacy (size)`) and the detail text tells the user to run Verify all instead of implying the backup was already verified.

### Known limits in 1.4.0

- Cleaner backup SHA-256 adds measurable time to cleanup and restore on large file counts (see performance above). It is required for integrity checking and cannot be disabled.
- Encryption uses Windows DPAPI only. There is no passphrase-based encryption and no cross-user/cross-computer recovery. Encryption is off by default; old unencrypted backups remain readable. The executable is unsigned.
- A scan can be cancelled. Cleanup, restore, verify and delete finish their current safe operation because they are transactional.
- The 1.4.0 new dialogs and Cleaner page were exercised by real-Tk tests and the 150% layout check; only the Workspace and Cleaner pages were visually inspected in the final built executable. The new dialogs still need a visual check on a normal desktop.
- Hyper-V provisioning is still not executed (Windows 11 Home host), and Windows 10, Pro/Enterprise, elevated TPM, ARM64, non-English Windows and visual DPI above 100% remain unverified.
- Session recovery reports stale-session details and quarantines corrupt files; it does not resume a session.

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
