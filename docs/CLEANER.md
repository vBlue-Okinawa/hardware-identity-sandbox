# Game Cleaner

Version 1.3.0, 2026-12-30. The Cleaner is a tab inside Hardware Identity Sandbox. It supports **Rust**, **Robrun (ROB RUN)** and the sandbox's own temporary test data. It does not support Roblox and does not scan the whole disk.

## What it does

- Detects Rust and Robrun from known folders and read-only uninstall registry entries.
- Scans only explicit, allow-listed temp, cache, log and crash-dump folders.
- Shows a preview with each cleanup item, its file count, recoverable size and location.
- Cleans with one click after the automatic preview scan. Every file removal is backed up.
- Restores the latest backup with one click. Existing files are never overwritten. Restored files are checked against the manifest size first.
- Prunes expired backups automatically under the shared retention policy (default 30 days, 100 backups, 200 MB total).
- Expires temporary sandbox profiles and removes old quarantined or incomplete sandbox files.
- Rolls back an interrupted cleanup automatically on the next Cleaner start.
- Adds a Game Cleaner section to the Diagnostics report.

## Detected installations

| Game | Detection sources (read-only) |
|---|---|
| Rust | Steam `SteamPath` from `HKCU\Software\Valve\Steam`, `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath`, default Steam libraries under `Program Files` / `Program Files (x86)`, `libraryfolders.vdf` in `steamapps` and `config` (`steamapps\common\Rust`), uninstall registry entries named Rust, custom paths from `settings.json` (`custom_game_paths.rust`), and `%LOCALAPPDATA%\Rust` as a data folder. |
| Robrun (ROB RUN) | Uninstall registry entries whose name contains `robrun`, folders named `Robrun`, `Rob Run`, `ROB RUN` or `ROBRUN` under `%LOCALAPPDATA%\Programs`, `%LOCALAPPDATA%`, `%APPDATA%` and `Program Files`, `%LOCALAPPDATA%\<variant>` data folders, custom paths from `settings.json` (`custom_game_paths.robrun`), and the verified Unity data folder `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN` (plus `Robrun`, `Rob Run` and `ROBRUN` product-name variants under `LocalLow\Kefir`). |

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
4. The manifest's original path must stay inside an approved root. Backup paths must be inside the transaction folder and under `files/`.
5. Restore never overwrites an existing path; conflicting items stay backed up.

A `needs_attention` transaction keeps its backup and keeps warning on later scans until the user resolves the conflict and removes the folder.

## Backups and restore

Data layout:

```text
<data dir>\cleaner\transactions\<timestamp>-<id>\
    manifest.json
    files\00000-<basename>      flat backed-up files
```

Backup and transaction IDs use a microsecond timestamp plus a random suffix. The manifest parser still accepts the older nested `files\<index>\<relative path>` layout from earlier versions.

- Before any file moves, `manifest.json` is written with `state: "in_progress"`, the approved roots, relative paths, backup paths and sizes.
- Each file is moved with an atomic same-volume `os.replace`. On a different drive, the file is copied to a `.part` file, renamed into the backup, then the source is removed.
- After all items are processed, the manifest is switched to `state: "completed"`.
- If a file is locked or permission is denied, that file is reported as an error and stays in place. Other files are still cleaned.
- Restore (Restore last backup) checks the backed-up file size against the manifest, then moves files back only if the original path is free. A size mismatch is reported as an error and the file stays backed up. If something already exists at the original path, it is left untouched and reported as a conflict. Remaining backup items stay available for another restore.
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

- Opening the Cleaner tab starts a target scan automatically.
- All three options are selected by default. One click on **Clean selected** performs the cleanup.
- Rust and Robrun are detected automatically; no folder selection is required.
- Advanced filtering is intentionally small: unchecking an option is the only scan option. Custom install directories are read from `settings.json` under `custom_game_paths.rust` and `custom_game_paths.robrun`; there is no folder-picker dialog. A custom Rust folder is used only when it contains `RustClient.exe` or `RustClient_Data`; a custom Robrun folder must contain a Robrun executable or `_Data` folder and helps detection only. Uninstall entries, Steam registry roots and `libraryfolders.vdf` are used automatically.

## Fixture and QA isolation

`CleanerService(env=...)` overrides folder locations but does **not** disable real registry reads by itself. The constructor rejects that combination unless `registry_reader` is also supplied. Tests, benchmarks and QA scripts must pass an empty or fake `registry_reader` together with a temporary `env` and data folder. Never call `clean()` on a plan made with the real registry outside an explicit user request.

## Sandbox integration

- Temporary profiles are expired through `SandboxService.purge_temporary_profiles()`, which clears session state and the workspace draft, keeps saved profiles and updates the sidebar status.
- Corrupt files and orphan `.tmp` files under `session\` and `profiles\` are backed up and cleaned like normal files.
- Stale sessions left by a crash are still expired at startup by the existing sandbox session logic.

## Limitations

- Cleanup rules are deliberately conservative. Some caches without the listed extensions are not cleaned.
- Robrun's layout was verified read-only on one Steam install (`Kefir`, `LocalLow\Kefir\ROB RUN`). From that real layout, only log files directly under `LocalLow\Kefir\ROB RUN` are cleaned. `settings`, `player_prefs`, `Media`, `Sentry`, the install folder and the empty `LocalLow\Unity\Kefir_ROB RUN` folder are not cleaned. Other stores, languages or future game versions may use different paths. Verify read-only before adding rules in `cleaner/detector.py` and fixtures in `tests/test_cleaner.py`.
- A file opened without delete sharing by another process is reported as an error and remains.
- Cross-drive cleanup is slower because it copies before removing.
- Backups are not encrypted. They are stored under the app data folder and can contain deleted temp/log content.
- Backups are limited by the shared retention policy, but `0` limits can let them grow. Backups with restore conflicts are kept. Restore validates file size against the manifest, not a separate checksum.
- Rust's verified layout was checked on one Steam install. Other stores, versions or custom launchers may differ; add custom paths in `settings.json` after a read-only check.
- Revo Uninstaller is not installed on the QA machine, so no direct comparative benchmark was run.
