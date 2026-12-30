# Hardware Identity Sandbox

A lightweight Windows desktop app for safe game maintenance and isolated identity testing.

**Minimalistic in operation. Informative in presentation. Reliable underneath.**

Version 1.6.0. Windows 10 or 11, 64-bit. No Python installation is needed for the packaged app.

![Game selection screen](docs/screenshots/home.png)

## Overview

Hardware Identity Sandbox has two independent tools for supported games:

1. **Cleaner** removes approved temporary files, logs and ordinary caches. It creates a checksummed backup first and can restore it.
2. **Identity Sandbox** creates an isolated simulated hardware profile for testing. It never changes your physical PC, TPM, MAC addresses or Windows settings.

The app never edits your host hardware identity. It does not bypass anti-cheat, licensing or platform checks. Use isolated profiles only in authorised test environments.

## Download and launch

1. Download `HWIdentitySandbox-1.6.0-win64.zip` from the latest GitHub release.
2. Extract the ZIP to any folder (for example `Desktop\HWIdentitySandbox`).
3. Run `HWIdentitySandbox.exe`.

Windows may show a SmartScreen warning because the executable is **unsigned**. Choose "More info" and "Run anyway" only if you downloaded it from the official release page. No installer, admin rights or separate Python is needed.

Requirements: Windows 10 or 11 (64-bit), about 100 MB free disk space for the app and its working data, and an internet connection only for downloading. Hardware identity testing is simulated in the app; real Hyper-V/vTPM provisioning is export-only and needs a suitable Pro/Enterprise host.

## Screenshots

| Game selection | Game functions |
|---|---|
| ![Games](docs/screenshots/home.png) | ![Functions](docs/screenshots/game-functions.png) |

| Persistent profile warning | Completion screen |
|---|---|
| ![Warning](docs/screenshots/persistent-warning.png) | ![Result](docs/screenshots/result.png) |

![Profiles and backups](docs/screenshots/profiles-backups.png)

Screenshots show mock mode with `--mock-cleaner` fixture data. No real game files or physical identifiers are shown.

## How to use

Normal workflow: **Open app → Select game → Select function → View result**.

1. On **Choose a game**, check the status badge: `Ready`, `Not Installed`, `Requires Attention` or `Unavailable`.
2. Open a game card to see its two independent tools.
3. For cleaning, check the explanation, choose **Run Cleaner** and confirm on a real host. A Backup is created first. Read the result screen.
4. For identity testing, choose **Temporary Profile** or **Persistent Profile** and press the launch button.
5. Use **Profiles & Backups** in the sidebar to view or close active environments, activate or remove persistent profiles, and restore or delete backups.
6. **Advanced** (Workspace, Cleaner, Saved profiles, Compatibility, Diagnostics) keeps the detailed controls from earlier versions.

### Cleaner

- **What it does:** scans approved locations for the selected game and removes matching temporary files and ordinary caches.
- **Rust:** install-root `output_log*.txt`, downloaded media under `<Rust install>\temp`, Rust temp files, cache logs and Rust crash dumps.
- **Robrun (ROB RUN):** `LocalLow\Kefir\ROB RUN` player logs, Robrun cache files, temp files and crash dumps.
- **Protected:** saves, settings, credentials, game binaries, anti-cheat folders and unrelated apps.
- **Backup:** created automatically with per-file SHA-256 checksums before any file is removed.
- **Undo:** restore the backup from **Profiles & Backups → Cleaner backups...**. Backups stay until you delete them or a retention limit removes them.
- **Restart:** not required. **Reversible:** yes, while the backup exists.

### Identity Sandbox

- **Temporary Profile:** isolated simulated profile for the current session. It is discarded when the environment closes, the app restarts or the session expires. No risk acknowledgement is needed.
- **Persistent Profile:** saved in the app's profile library and kept across sessions until you explicitly remove it. It requires the risk acknowledgement below each time you activate it.
- Both profiles only change data stored by this app. They do not modify the physical host.
- **Close environment** in Profiles & Backups or on the result screen discards temporary profiles. Persistent profiles stay in the library.

### Persistent profile risk acknowledgement

Before a persistent profile is activated, the app shows a warning with these points and requires you to tick:

> I understand the risks and limitations associated with persistent identity profiles.

The **I Understand — Continue** button stays disabled until the box is ticked. The warning explains:

- differences between temporary and persistent profiles;
- possible software compatibility problems with virtualised hardware;
- licensing or activation checks that may fail or treat the environment as a new device;
- sign-in and authentication challenges;
- extra disk, memory and virtualization requirements;
- possible loss of data inside the isolated environment;
- restart needs after virtualization or vTPM changes;
- backup limits (app profiles and cleaner files only, not guest systems or saves);
- possible conflicts with third-party terms of service.

The warning cannot be bypassed through ordinary navigation. This app does not claim persistent profiles are universally compatible or risk-free.

### Backups and restoration

- **Cleaner backups:** verified by SHA-256 before restore; restore never overwrites an existing file. A wrong passphrase or damaged backup fails safely and keeps the backup.
- **Profile backups:** saved automatically before a persistent profile is edited or removed; restore from **Profiles & Backups → Profile backups...**.
- Backups stay on disk across app restarts. They are not silently deleted.
- Insufficient disk space is checked before a cleaner run starts.
- Backups are stored in the app data folder (`%LOCALAPPDATA%\HWIdentitySandbox` by default, or the folder chosen with `--data-dir`).

## Supported games

| Game | Detection | Cleaner | Identity Sandbox |
|---|---|---|---|
| Rust | Steam registry, `SteamPath`, library folders, uninstall entries, known folders, custom folders | Yes | Yes |
| Robrun (ROB RUN) | Registry install entries, common folders (`Robrun`, `Rob Run`, `ROB RUN`, `ROBRUN`), LocalLow data, custom folders | Yes | Yes |

If automatic detection fails, use **Folders...** on the game screen to add a custom installation folder. The folder must contain the game's install markers.

## Artwork

The bundled cover images in `src/hw_identity_sandbox/ui/assets/` (`rust.png`, `robrun.png`) are original abstract placeholder art made for this repository because the provided mockup and ROB RUN artwork files were not present in the working environment. They are bundled locally, loaded without internet access and shown at their original 16:9 aspect ratio. Replace these two files with the approved artwork (same file names, 16:9) to change the covers; no code change is needed.

## Security and privacy

- No telemetry, network calls, accounts or tokens.
- No admin rights required.
- Logs, reports and screenshots never contain raw physical identifiers. Use `--mock-inventory` for demos and screenshots.
- The app reads the registry only to detect game installations. It does not change registry identity values, firmware, TPM state, security settings or Windows edition.
- Profiles and backups stay on your computer in the data folder.
- Cleaner changes are restricted to explicitly approved temporary and cache locations. Cleaning a real installation requires an explicit confirmation.
- The executable is unsigned. Signing options are described in [docs/SIGNING.md](docs/SIGNING.md).

## Troubleshooting

- **SmartScreen warning:** the exe is unsigned. Verify the SHA-256 checksum from the release before running.
- **Game shows "Not Installed":** automatic detection did not find an approved folder. Use **Folders...** and select the game folder that contains `RustClient.exe` or `Robrun.exe`.
- **Restore refuses to overwrite:** a file at the original path now exists. Move or rename it, then restore again. The backup is kept.
- **Persistent profile warning will not continue:** tick the acknowledgement checkbox first.
- **App says an operation is running:** wait for it to finish or use Cancel on the progress screen. Only one operation runs at a time.
- **Reset app data:** close the app and remove `%LOCALAPPDATA%\HWIdentitySandbox`. This deletes profiles and backups.
- **Diagnostics:** open **Advanced → Diagnostics** or run `HWIdentitySandbox.exe --diagnostics --report-out report.txt`.

## Report a bug

Open an issue on the GitHub repository with: app version (from `HWIdentitySandbox.exe --version`), Windows version, steps to reproduce, what you expected and what happened, and the diagnostic report if possible. Do not attach raw hardware identifier dumps or personal files.

## Build from source (developers)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1
```

Python 3.12, PyInstaller 6.22.3 and `cryptography==51.0.1` (see `requirements-build.txt`). Output: `dist\HWIdentitySandbox.exe`.

Test-only options: `--mock-inventory` uses fake hardware data. `--mock-cleaner` runs the Cleaner against synthetic Rust/Robrun files under `<data_dir>/fixture-env`; `--data-dir` must be inside a unique folder below the system temporary folder. Never point it at real game files.

## Verification status

Version 1.6.0: **279 automated tests pass** (`Ran 279 tests in 37.222s ... OK` in the build), `ruff --select F,E9` passes. The packaged 1.6.0 executable was copied outside the project folder, launched with mock data and `--mock-cleaner`, and visually checked: game selection, game functions, persistent warning dialog, cleaner result, Profiles & Backups. `--version` returned `Hardware Identity Sandbox 1.6.0`. Headless diagnostics exited 0. Build SHA-256: `f2b439e43d0f82f891d9c9717fe8460806bf0824732d433e62155fce0fa40db7` (`HWIdentitySandbox.exe`, 15,194,260 bytes); archive SHA-256: `182967f4c48260e69678e237ba9e1c82e3d050e9f357e492f87cb56a42225deb` (`HWIdentitySandbox-1.6.0-win64.zip`, 14,903,228 bytes). Real Hyper-V/vTPM execution, real non-fixture cleaning and non-100% DPI by eye are not verified here; see [docs/TESTING.md](docs/TESTING.md) and [docs/QA_REPORT.md](docs/QA_REPORT.md).

## Documentation

- [CHANGELOG.md](CHANGELOG.md) - version history.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - structure and data flow.
- [docs/TESTING.md](docs/TESTING.md) - test map and results.
- [docs/QA_REPORT.md](docs/QA_REPORT.md) - QA history, audits and incident disclosure.
- [docs/CLEANER.md](docs/CLEANER.md) - Cleaner rules and backup format.
- [docs/SIGNING.md](docs/SIGNING.md) - executable signing options.
- [docs/AI_HANDOVER.md](docs/AI_HANDOVER.md) and [AGENTS.md](AGENTS.md) - developer handover notes.
