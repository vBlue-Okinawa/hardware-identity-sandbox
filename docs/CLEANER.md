# Game Cleaner

Version 1.5.0, 2026-12-30. The Cleaner is a tab inside Hardware Identity Sandbox. It supports **Rust**, **Robrun (ROB RUN)** and the sandbox's own temporary test data. It does not support Roblox and does not scan the whole disk.

## What it does

- Detects Rust and Robrun from known folders and read-only uninstall registry entries.
- Scans only explicit, allow-listed temp, cache, log and crash-dump folders.
- Shows a preview with each cleanup item, its file count, recoverable size and location.
- Cleans after the automatic preview scan. Every file removal is backed up with a per-file SHA-256 checksum. Real-host cleanup asks for explicit confirmation showing file count, size and locations.
- Restores the latest backup with one click, or opens **Backups...** to restore, verify or delete a selected backup. Existing files are never overwritten. Restore checks backed-up size and SHA-256 first. Passphrase-encrypted backups prompt for the passphrase (masked, never saved).
- An optional **New backup passphrase** field (8+ characters) creates portable passphrase-encrypted backups (scrypt + AES-256-GCM). Leave it empty to use the backup encryption setting (DPAPI or off). A wrong passphrase fails with one clear message and leaves the backup unchanged and ready for a retry.
- **Folders...** adds or removes custom Rust/Robrun installation folders with a graphical folder picker; no manual `settings.json` edit is needed.
- **Cancel** stops scan, cleanup, restore or verification safely between files. Cleanup rolls back files already moved; restore keeps restored files restored, keeps the remaining files in the backup and reports how many remain; verification only reads. Deleting a backup is atomic and cannot be cancelled. A single file move, hash or encryption step is not interrupted mid-way.
- Prunes expired backups automatically under the shared retention policy (default 30 days, 100 backups, 200 MB total).
- Expires temporary sandbox profiles and removes old quarantined or incomplete sandbox files.
- Rolls back an interrupted cleanup automatically on the next Cleaner start.
- Adds a Game Cleaner section to the Diagnostics report.

## Detected installations

| Game | Detection sources (read-only) |
|---|---|
| Rust | Steam `SteamPath` from `HKCU\Software\Valve\Steam`, `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath`, default Steam libraries under `Program Files` / `Program Files (x86)`, `libraryfolders.vdf` in `steamapps` and `config` (`steamapps\common\Rust`), uninstall registry entries named Rust, custom paths added with **Folders...** or `settings.json` (`custom_game_paths.rust`), and `%LOCALAPPDATA%\Rust` as a data folder. |
| Robrun (ROB RUN) | Uninstall registry entries whose name contains `robrun`, folders named `Robrun`, `Rob Run`, `ROB RUN` or `ROBRUN` under `%LOCALAPPDATA%\Programs`, `%LOCALAPPDATA%`, `%APPDATA%` and `Program Files`, `%LOCALAPPDATA%\<variant>` data folders, custom paths added with **Folders...** or `settings.json` (`custom_game_paths.robrun`), and the verified Unity data folder `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN` (plus `Robrun`, `Rob Run` and `ROBRUN` product-name variants under `LocalLow\Kefir`). |

Detection runs only when the Cleaner tab opens or Scan now is clicked. `Run checks` on the Compatibility page is unrelated.

## Supported cleanup operations

Only files matching these patterns are candidates. Matching is case-insensitive.

| Option | Location | Supported files | Type |
|---|---|---|---|
| Rust | `%TEMP%\Rust`, `%LOCALAPPDATA%\Temp\Rust` | `*.tmp`, `*.temp`, `*.log`, `*.log.*`, `*.dmp`, `*.mdmp`, `*.old`, `*.cache` | Temp files |
| Rust | `%LOCALAPPDATA%\Rust\cache` | `*.cache`, `*.tmp`, `*.temp`, `*.log`, `*.dmp`, `*.old` | Cache |
| Rust | `%LOCALAPPDATA%\Rust\logs` | `*.log`, `*.log.*`, `*.old`, `output_log*.txt` | Logs |
| Rust | `%LOCALAPPDATA%\Rust\CrashReports` | `*.dmp`, `*.mdmp` | Crash dumps |
| Rust | `%LOCALAPPDATA%\CrashDumps` | `RustClient*.dmp`, `Rust*.dmp` | Crash dumps |
| Rust (detected install only) | `<Rust install>\RustClient_Data` | `output_log*.txt` (not recursive) | Logs |
| Rust (detected install only, verified) | `<Rust install>` | `output_log*.txt` (not recursive) | Logs |
| Rust (detected install only, verified) | `<Rust install>\temp` | `*.webm`, `*.png`, `*.jpg`, `*.jpeg` (not recursive) | Temp files |
| Robrun | `%TEMP%\<Robrun, ROB RUN, Rob Run, ROBRUN>`, `%LOCALAPPDATA%\Temp\<same>` | `*.tmp`, `*.temp`, `*.log`, `*.log.*`, `*.dmp`, `*.mdmp`, `*.old`, `*.cache` | Temp files |
| Robrun | `%LOCALAPPDATA%\<variant>\cache`, `%APPDATA%\<variant>\cache` | `*.cache`, `*.tmp`, `*.temp`, `*.log`, `*.dmp`, `*.old` | Cache |
| Robrun | `%LOCALAPPDATA%\<variant>\logs`, `%APPDATA%\<variant>\logs` | `*.log`, `*.log.*`, `*.old`, `output_log*.txt` | Logs |
| Robrun (verified Unity layout) | `%USERPROFILE%\AppData\LocalLow\Kefir\<ROB RUN, Rob Run, Robrun, ROBRUN>` | `Player.log`, `Player-prev.log`, `*.log`, `*.log.*` (not recursive) | Logs |
| Robrun | `%LOCALAPPDATA%\<variant>\temp` | Temp patterns | Temp files |
| Robrun | `%LOCALAPPDATA%\<variant>\CrashReports` | `*.dmp`, `*.mdmp` | Crash dumps |
| Robrun | `%LOCALAPPDATA%\CrashDumps` | `Robrun*.dmp`, `ROBRUN*.dmp`, `ROB RUN*.dmp` and `.mdmp` forms | Crash dumps |
| Sandbox | `<data dir>\session`, `<data dir>\profiles` | `*.corrupt-*` quarantined files | Sandbox leftovers |
| Sandbox | `<data dir>\session`, `<data dir>\profiles` | `.*.tmp` atomic-write leftovers older than 10 minutes | Sandbox leftovers |
| Sandbox | Active or stale session state | Temporary simulated profiles (never saved profiles) | Sandbox profiles |

Recursive scans stop at depth 6. The `LocalLow\Kefir\<variant>` log rule is not recursive, so `settings`, `player_prefs`, `Sentry`, `Media` and other subfolders in the same data root are never scanned. On case-insensitive disks, folder-name variants such as `Robrun`, `ROB RUN` and `Rob Run` that resolve to the same folder are de-duplicated.

### Verified Rust layout (2026-12-30, read-only)

A read-only scan on the host found Rust through its uninstall entry at `C:\Program Files (x86)\Steam\steamapps\common\Rust`. No game file was cleaned, moved, renamed or changed.

- Install-root log: `output_log.txt` (about 34 KB) next to `RustClient.exe`. Rule `rust_install_root_logs` covers only `output_log*.txt` directly in the install root, not recursive.
- Downloaded media cache: `<Rust install>\temp` held 101 files (about 45.2 MB) with `.webm`, `.png`, `.jpg` and `.jpeg` extensions. Rule `rust_install_temp` covers only those extensions in that direct folder, not recursive, so other subfolders and install data are never entered.
- Other Rust rules (data cache/logs/crash reports under `%LOCALAPPDATA%\Rust`, temp folders and crash dumps) are unchanged. On this host those folders held no files.

### Verified Robrun layout (2026-12-29, read-only)

A read-only probe was run on the host where Robrun is installed. No game file was cleaned, moved, renamed or changed.

- Uninstall entry: display name `ROB RUN`, publisher `Kefir`, install folder `C:\Program Files (x86)\Steam\steamapps\common\Rob Run`.
- Unity user-data folder: `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN`.
- Log files found there: `Player.log` (150,673 bytes) and `Player-prev.log` (535,202 bytes).
- The same folder also contains `settings\`, `player_prefs\`, `Sentry\`, `Media\` and `sentry-unity.lock`. These are saves, settings, crash-reporting data, media or lock data and stay excluded.
- `%LOCALAPPDATA%\Robrun`, `%APPDATA%\Robrun`, the Robrun install folder's `ROB RUN_Data\Cache` and `%LOCALAPPDATA%\CrashDumps` for Robrun had no cleanup files. `ROB RUN_Data\Cache` and `%USERPROFILE%\AppData\LocalLow\Unity\Kefir_ROB RUN` were empty and are not targeted.
- A read-only scan after the rule update returned exactly one Robrun candidate: the two log files (685,875 bytes). No cleanup or restore was run on the real host.

## Protected data and boundaries

The cleaner never scans for or deletes arbitrary files. It never targets:

- Game binaries, installation data, saves, configuration files, screenshots or user documents.
- Saved sandbox profiles (`profiles\<uuid>.json`), saved-profile backups (`profile-backups\<id>.json`) or exported VM bundles.
- Credentials, tokens, cookies, account files or login data.
- Anti-cheat folders or records: paths containing `EasyAntiCheat`, `BattlEye`, `anticheat`, `security` and similar names are skipped.
- Windows components, registry keys, services, scheduled tasks, other applications' data or whole-drive searches.
- Symlinks or junctions. Linked folders are skipped in scans and restores.
- Files whose names contain protected words such as `config`, `save`, `credential`, `account`, `login`, `token`, `cookie`, `secret`, `security`, `anticheat` or `battleye`.

Path safety checks run again at cleanup and restore time:

1. The item's rule ID and root must match a currently approved rule.
2. Relative paths cannot contain `..`, `.` or be absolute, and must still match the rule's patterns, deny words, depth and minimum age.
3. Every parent between the root and the file must not be a symlink or junction.
4. The manifest's original path must stay inside an approved root. Backup paths must be inside the transaction folder and under `files/`. In isolated fixture mode, every manifest root and the recorded `isolation_root` must stay inside the current fixture boundary.
5. Restore never overwrites an existing path; conflicting items stay backed up. Restore verifies size and SHA-256 before writing; damaged backups are refused and kept.

A `needs_attention` transaction keeps its backup and keeps warning on later scans until the user resolves the conflict and removes the folder.

## Backups and restore

Data layout:

```text
<data dir>\cleaner\transactions\<timestamp>-<id>\
    manifest.json
    files\00000-<basename>      flat backed-up files
```

Backup and transaction IDs use a microsecond timestamp plus a random suffix. The manifest parser still accepts the older nested `files\<index>\<relative path>` layout from earlier versions.

- Before any file moves, `manifest.json` is written with `state: "in_progress"`, the approved roots, relative paths, backup paths and sizes. New manifests also record `isolation_root` (fixture only), `checksum_algorithm: "sha256"`, `encryption` and `stored_bytes`.
- Each file gets a SHA-256 of its plaintext content before it is moved or encrypted. Unencrypted files use atomic same-volume `os.replace`; cross-drive copies go to `.part`, rename, then remove the source. Encrypted files (including 0-byte files) are written atomically with `HWIS-ENC1` + Windows DPAPI ciphertext or `HWIS-ENC2` + passphrase ciphertext, then the source is removed. After each moved file, cleanup appends one JSON line to `journal.jsonl` in the transaction folder with the item path, size, SHA-256, encryption flag and stored size; a successful cleanup removes the journal. A cancellation between files rolls back files already moved and raises `CleanerCancelled`. If the process stops during a passphrase-encrypted cleanup, the next start or scan promotes the files that were moved to a completed, restorable passphrase backup (files never moved stay in place); items without a journal line are still restorable and verify as legacy. DPAPI and unencrypted interrupted cleanups roll back automatically as before.
- After all items are processed, the manifest is switched to `state: "completed"` with the stored items (only files that actually moved), `sha256`, `encrypted`, `backup_size` and totals.
- If a file is locked or permission is denied, that file is reported as an error and stays in place. Other files are still cleaned.
- Restore preflights the key on the first encrypted backup file before writing a checkpoint or changing the manifest: a wrong passphrase or unavailable DPAPI key returns one error, keeps the backup `completed` and changes no file. Otherwise it writes `state: "restoring"` before the first file, checks the backed-up file size and SHA-256 (decrypting with DPAPI or the passphrase), then moves or writes files back only if the original path is free. A backup restores one file at a time in memory; very large backup files are not supported, and passphrase encryption derives a new scrypt key per file (about 40-50 ms per file), so passphrase restores and verifications of thousands of files take minutes. A cancelled restore stops between files: restored files stay restored and leave the backup; the remaining files stay. A crash during restore leaves the `restoring` manifest; the next start or scan reconciles it (remaining files, finished restore, or `needs_attention` when both backup and destination are missing) and removes leftover `*.restore-part` files. A mismatch, decryption failure, damaged or missing file is reported as an error and the backup is kept; missing items stay in the record. If errors leave no remaining items, the backup becomes `needs_attention`, never `restored`, and its folder is kept. If something already exists at the original path, it is left untouched and reported as a conflict. Remaining backup items stay available for another restore. For interrupted `in_progress` rollback, a backed-up file with no checksum yet uses the actual backed-up plaintext size, so a log that grew after the scan still rolls back.
- **Backups...** lists Created, Game/option, Files, Content size, Stored size, Integrity (`SHA-256 recorded` or `Legacy (size)`) and Encrypted; the detail area shows original locations and storage use and says to run Verify all for a current check. Actions are Restore selected, Delete selected, Verify all and Close; `verify_backups()` reads every backup file and validates SHA-256. The dialog uses the backup cache while a worker runs, so it does not block the UI. Retention size uses stored backup bytes (`stored_bytes`, including encryption overhead), falling back to content bytes for legacy manifests.
- Optional encryption: enable **Encrypt new backups with Windows DPAPI** in the Saved-profile Backups manager or set `backup_security.encrypt_backups` to `true` in `settings.json`. Backups created afterward are encrypted for the current Windows user and computer only. To create a portable backup, enter a passphrase in the Cleaner page field: payload `HWIS-ENC2` = magic + authenticated ASCII JSON header (AES-256-GCM, scrypt n=32768 r=8 p=1, 16-byte salt) + 12-byte nonce + ciphertext. The passphrase is not stored and cannot be recovered. Older/legacy unencrypted backups remain readable.
- Development only: `--mock-cleaner` runs the Cleaner against synthetic Rust/Robrun files in `<data_dir>/fixture-env`. `--data-dir` must be inside a unique folder below the system temporary folder; the fixture boundary is its parent. Both the CLI and `mock_cleaner_paths()` refuse other data folders before any folder is created. Never use this mode on real game files.
- After a full restore with no errors, the transaction is marked `restored` and its folder is removed, so it no longer appears in the active backup count.
- Retention: saved-profile and Cleaner backups share the policy in `<data dir>\settings.json` (default 30 days, 100 backups, 200 MB total; `0` disables one limit; the newest backup is always kept). Cleaner backups prune after each completed cleanup, after a full restore with no errors, when the policy changes in the Backups manager and when **Remove expired now** is used. A backup with restore conflicts stays until the conflict is resolved and the folder is removed.

### Interrupted cleanup recovery

If the process stops mid-cleanup, the transaction stays `in_progress`. On the next `CleanerService` creation (application start) and on the next scan, the cleaner rolls the transaction back:

- Files already in the backup are moved back to their original paths.
- Files that never moved remain unchanged.
- If an original path is now occupied, nothing is overwritten. The manifest is marked `needs_attention`, the backup is kept, and the Cleaner scan shows a warning.
- A transaction folder without a readable manifest is left untouched and reported.

Temporary sandbox profiles are expired without a file backup. They are temporary by design and expire on environment restart, shutdown or app close as well.

## Automatic and manual input

- Opening the Cleaner tab starts a target scan automatically. **Cancel scan** stops a read-only scan; no files change.
- All three options are selected by default. One click on **Clean selected** performs cleanup on fixture/isolated runs; real-host runs first open a confirmation dialog listing file count, size and locations.
- Rust and Robrun are detected automatically; no folder selection is required.
- Advanced filtering is intentionally small: unchecking an option is the only scan option. Custom install directories are added or removed with **Folders...** (or `custom_game_paths` in `settings.json`). A custom Rust folder is used only when it contains `RustClient.exe` or `RustClient_Data`; a custom Robrun folder must contain a Robrun executable or `_Data` folder and helps detection only. Uninstall entries, Steam registry roots and `libraryfolders.vdf` are used automatically.

## Fixture and QA isolation

`CleanerService(env=...)` is **isolated fixture mode**. It requires an explicit `registry_reader` (an empty or fake registry) and computes one narrow boundary with `isolation.py` from the data folder's parent and all environment roots. The boundary must be inside the system temporary folder in a unique subfolder; a fixture pointed at a permanent folder (for example Documents or a real game folder), the system temp root itself, a user profile or mixed temp trees raises `IsolationError` before the store is created. Rules, detected installs, custom paths, backup folders and restore targets outside the boundary are ignored or refused.

Every isolated manifest records `isolation_root`. A backup copied from another boundary, or a manifest with a root outside the current boundary, is never listed, restored, deleted, pruned or auto-recovered; the folder is kept untouched. This is the regression protection for the 1.3.0 audit incident, where an ad-hoc script used a temporary `env` with the real registry and cleaned 102 real Rust log/cache files into a temporary backup that was then removed. The incident remains disclosed in `docs/QA_REPORT.md`, `docs/AI_HANDOVER.md`, `AGENTS.md` and `CHANGELOG.md`.

Real-host mode (`env=None`, used by the GUI) requires explicit confirmation passed to `clean(..., confirm_real_host=True)` and refuses to clean if the backup folder is inside the system temporary directory. Temporary-directory cleanup therefore cannot delete a backup of real files. Never call `clean()` on a real-registry plan outside an explicit user request.

Tests, benchmarks and audits must pass an empty/fake `registry_reader`, a temporary `env` and a temporary data folder inside the same unique boundary. Never call `clean()`, `restore_backup()` or `delete_backup()` against real information during automated checks.

## Sandbox integration

- Temporary profiles are expired through `SandboxService.purge_temporary_profiles()`, which clears session state and the workspace draft, keeps saved profiles and updates the sidebar status.
- Corrupt files and orphan `.tmp` files under `session\` and `profiles\` are backed up and cleaned like normal files.
- Stale sessions left by a crash are still expired at startup by the existing sandbox session logic.

## Limitations

- Cleanup rules are deliberately conservative. Some caches without the listed extensions are not cleaned.
- Robrun's layout was verified read-only on one Steam install (`Kefir`, `LocalLow\Kefir\ROB RUN`). From that real layout, only log files directly under `LocalLow\Kefir\ROB RUN` are cleaned. `settings`, `player_prefs`, `Media`, `Sentry`, the install folder and the empty `LocalLow\Unity\Kefir_ROB RUN` folder are not cleaned. Other stores, languages or future game versions may use different paths. Verify read-only before adding rules in `cleaner/detector.py` and fixtures in `tests/test_cleaner.py`.
- A file opened without delete sharing by another process is reported as an error and remains.
- Cross-drive cleanup is slower because it copies before removing.
- Backups are unencrypted by default. Optional Windows DPAPI encryption (per-user, per-computer) can protect new backups; there is no passphrase encryption or cross-user recovery. Backups can contain deleted temp/log content.
- Backups are limited by the shared retention policy, but `0` limits can let them grow. Backups with restore conflicts are kept. New backups verify SHA-256 and size; legacy 1.3.0 backups verify size only and show as Legacy.
- Per-file SHA-256 adds cleanup and restore time on thousands of files (about 2.5 s clean and 3.7 s restore for 4,001 fixture files on the development host).
- Scan cancellation is safe and read-only. Cleanup, restore, verify and delete are transactional and finish their current safe operation.
- Rust's verified layout was checked on one Steam install. Other stores, versions or custom launchers may differ; add custom paths with **Folders...** after a read-only check.
- Revo Uninstaller is not installed on the QA machine, so no direct comparative benchmark was run.
