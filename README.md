# Hardware Identity Sandbox

A lightweight Windows desktop app for safe game maintenance and simulated identity profiles.

**Minimalistic in operation. Informative in presentation. Reliable underneath.**

Version 1.6.1. Windows 10 or 11, 64-bit. No Python installation is needed for the packaged app.

![Game selection screen](docs/screenshots/home.png)

## Overview

Hardware Identity Sandbox has two independent tools for supported games:

1. **Cleaner** removes approved temporary files, logs and ordinary caches in one run, then stops. It creates a SHA-256 verified backup first and can restore it. No background service remains.
2. **Identity Sandbox** stores **simulated** hardware profiles as app data. It does not start a virtual machine, does not isolate an operating system or software, and does not change what Windows, games or other programs see. It never changes your physical PC, TPM, MAC addresses or Windows settings.

The app never edits your host hardware identity. It does not bypass anti-cheat, licensing or platform checks. Do not use it to evade game bans or platform restrictions.

## Function status (verified behaviour)

| Function | Status | What is verified and what is not |
|---|---|---|
| Cleaner | **Fully implemented** | Real file move/backup/restore on isolated fixture files, verified from outside the app by SHA-256: removed files matched backup hashes; restore returned byte-identical files; protected files stayed intact; a damaged backup file was refused; each run ends and leaves no process running. Automated tests never clean real game installs. |
| Temporary identity profile | **Simulated only** | The app stores a session-only simulated profile record and discards it when the session ends, the app closes or a stale session is found. Storage expiry was checked across separate processes. **No isolated environment exists, so no identity effect can be observed by Windows, games or independent OS tools.** |
| Persistent identity profile | **Simulated only** | The app saves a simulated profile record and reloads it across app restarts. Activation is blocked until the risk acknowledgement is checked. **No VM or isolated OS exists in this app; it is not a working hardware identity inside an environment.** |
| Real isolated hardware environment for games | **Unsupported in this app** | Would need Hyper-V, a Windows Pro/Enterprise/Education host, administrator rights and a guest OS. This app does not create, start or manage VMs or guest systems. |
| Hyper-V provisioning script export | **Export-only, unverified** | The script only creates an empty Gen 2 Hyper-V VM with static MAC addresses and optional vTPM. It was syntax-checked, not run. It does not apply board serial, SMBIOS UUID, storage serials, machine ID or computer name in a guest OS. |
| Cleaner on real game installs | **Implemented, not run in automated tests** | The same engine works on real paths and requires explicit confirmation and a non-temp backup folder. Read-only game detection was checked on this host earlier. No real game file is cleaned by test suites. |

Do not treat the identity profiles as a working spoofing or anti-cheat tool. They are test data and export manifests only.

## Download and launch

1. Download `HWIdentitySandbox-1.6.1-win64.zip` from the latest GitHub release (not yet published; see the handover notes).
2. Extract the ZIP to any folder (for example `Desktop\HWIdentitySandbox`).
3. Run `HWIdentitySandbox.exe`.

Windows may show a SmartScreen warning because the executable is **unsigned**. Choose "More info" and "Run anyway" only if you downloaded it from the official release page. No installer, admin rights or separate Python is needed.

Requirements: Windows 10 or 11 (64-bit), about 100 MB free disk space for the app and its working data, and an internet connection only for downloading. Identity profiles are simulation data only. Real Hyper-V/vTPM provisioning is export-only, unverified and needs a suitable Pro/Enterprise host.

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
4. For identity profiles, choose **Temporary Profile** or **Persistent Profile** and press **Activate**. This only creates or loads a simulated profile record in the app.
5. Use **Profiles & Backups** in the sidebar to view or end the app session, activate or remove persistent simulated profiles, and restore or delete backups.
6. **Advanced** (Workspace, Cleaner, Saved profiles, Compatibility, Diagnostics) keeps the detailed controls from earlier versions.

### Cleaner

- **What it does:** scans approved locations for the selected game and removes matching temporary files and ordinary caches.
- **Rust:** install-root `output_log*.txt`, downloaded media under `<Rust install>\temp`, Rust temp files, cache logs and Rust crash dumps.
- **Robrun (ROB RUN):** `LocalLow\Kefir\ROB RUN` player logs, Robrun cache files, temp files and crash dumps.
- **Protected:** saves, settings, credentials, game binaries, anti-cheat folders and unrelated apps.
- **Backup:** created automatically with per-file SHA-256 checksums before any file is removed.
- **Undo:** restore the backup from **Profiles & Backups → Cleaner backups...**. Backups stay until you delete them or a retention limit removes them.
- **Restart:** not required. **Reversible:** yes, while the backup exists.

### Identity Sandbox (simulation only)

- **What it does:** stores a simulated hardware profile (board serial, SMBIOS UUID, storage serials, MAC addresses, machine ID, computer name and a vTPM plan) and lets you name it, save it and export a Hyper-V bundle manifest.
- **What it does not do:** it does **not** start a VM, isolate any process, redirect hardware queries, or change what games, Windows or other software see. It never changes physical hardware, TPM, MAC addresses or Windows settings.
- **Temporary Profile:** an app-session-only simulated record. It is discarded when you end the session, the app restarts or a stale session is found at startup. No risk acknowledgement is needed.
- **Persistent Profile:** a simulated record saved in the app's profile library. It persists across app restarts until you explicitly remove it. Activation requires the risk acknowledgement each time.
- **End session** in Profiles & Backups or on the result screen discards temporary simulated profiles. Persistent profiles stay in the library.
- **Export:** the Hyper-V script under Advanced is export-only and unverified. It applies only static MAC addresses and optional vTPM to a new empty VM; it does not set the other identifiers inside a guest OS. See [docs/HYPERV_VTPM.md](docs/HYPERV_VTPM.md).

### Persistent profile risk acknowledgement

Before a persistent profile is activated, the app shows a warning with these points and requires you to tick:

> I understand the risks and limitations associated with persistent identity profiles.

The **I Understand — Continue** button stays disabled until the box is ticked. The warning explains:

- differences between temporary and persistent profiles, and the fact that this app does not create a VM or isolated OS;
- possible software compatibility problems if a profile is later used in a virtualised environment;
- licensing or activation checks that may fail or treat a virtual machine as a new device;
- sign-in and authentication challenges;
- extra disk, memory, admin and virtualization requirements for Hyper-V/vTPM on a suitable host;
- possible loss of data inside a virtual machine;
- reboot needs after virtualization or vTPM changes on that host;
- backup limits (app profiles and cleaner files only, not guest systems, game installs or saves);
- possible conflicts with third-party terms of service;
- that the Hyper-V export is unverified and applies only MAC addresses and vTPM, not the other simulated identifiers inside a guest OS.

The warning cannot be bypassed through ordinary navigation. This app does not claim persistent profiles are universally compatible or risk-free.

### Backups and restoration

- **Cleaner backups:** verified by SHA-256 before restore; restore never overwrites an existing file. Restore is per file: intact files can be restored, a damaged file is refused with an error and left in the backup, and the backup is kept. Use **Verify all** first to detect damage before restoring.
- **Profile backups:** saved automatically before a persistent profile is edited or removed; restore from **Profiles & Backups → Profile backups...**.
- Backups stay on disk across app restarts. They are not silently deleted.
- Insufficient disk space is checked before a cleaner run starts.
- Backups are stored in the app data folder (`%LOCALAPPDATA%\HWIdentitySandbox` by default, or the folder chosen with `--data-dir`).

## Supported games

| Game | Detection | Cleaner | Identity Sandbox |
|---|---|---|---|
| Rust | Steam registry, `SteamPath`, library folders, uninstall entries, known folders, custom folders | Yes (real files, backup + restore) | Simulated profile only |
| Robrun (ROB RUN) | Registry install entries, common folders (`Robrun`, `Rob Run`, `ROB RUN`, `ROBRUN`), LocalLow data, custom folders | Yes (real files, backup + restore) | Simulated profile only |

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
- **Identity values are not visible in a game or diagnostic tool:** expected. Identity profiles are simulation data only; this app does not create an isolated OS or intercept hardware queries.
- **App says an operation is running:** wait for it to finish or use Cancel on the progress screen. Only one operation runs at a time.
- **Reset app data:** close the app and remove `%LOCALAPPDATA%\HWIdentitySandbox`. This deletes profiles and backups.
- **Diagnostics:** open **Advanced → Diagnostics** or run `HWIdentitySandbox.exe --diagnostics --report-out report.txt`.

## Report a bug

Open an issue on the GitHub repository with: app version (from `HWIdentitySandbox.exe --version`), Windows version, steps to reproduce, what you expected and what happened, and the diagnostic report if possible. Do not attach raw hardware identifier dumps or personal files.

## Lifecycle verification

`scripts/verify_lifecycles.py` checks actual files and hashes from outside the app in separate child processes. It confirms Cleaner one-shot behaviour, backup integrity, byte-identical restore and tamper refusal for isolated fixture files. It also confirms that temporary simulated profile storage is discarded across process exit and persistent simulated profile storage is reloaded, while explicitly labelling that as simulation only. Results and limits are in [docs/LIFECYCLE_VERIFICATION.md](docs/LIFECYCLE_VERIFICATION.md).

## Build from source (developers)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1
```

Python 3.12, PyInstaller 6.22.3 and `cryptography==51.0.1` (see `requirements-build.txt`). Output: `dist\HWIdentitySandbox.exe`.

Test-only options: `--mock-inventory` uses fake hardware data. `--mock-cleaner` runs the Cleaner against synthetic Rust/Robrun files under `<data_dir>/fixture-env`; `--data-dir` must be inside a unique folder below the system temporary folder. Never point it at real game files.

## Verification status

Version 1.6.1: **279 automated tests pass** (`Ran 279 tests in 43.019s ... OK` in the final build), `ruff --select F,E9` passes. `scripts/verify_lifecycles.py` exited 0: a child process cleaned 14 fixture files, all 14 backup files matched the original SHA-256 hashes, a second child process restored all 14 files byte-identically, a damaged backup file was refused with intact files restored byte-identically and the backup kept, and the profile storage check confirmed temporary simulated profile expiry and persistent simulated profile reload across two processes. The packaged 1.6.1 executable was copied outside the project folder, launched with mock data and `--mock-cleaner`, and visually checked: game selection, game functions (SIMULATION ONLY label), persistent warning dialog, simulated-profile result screen and Profiles & Backups. `--version` returned `Hardware Identity Sandbox 1.6.1`. Headless diagnostics exited 0. Build SHA-256: `705009becf7f5c793c7cd5aa1fe976e04799d1a256641da9cf394c7a42c8095f` (`HWIdentitySandbox.exe`, 15,193,639 bytes); archive SHA-256: `3251e5ef145ef4d35578ed84c0e08fa7ac7f01badc8a531a9ba8e2a4bdf6a8e2` (`HWIdentitySandbox-1.6.1-win64.zip`, 14,903,165 bytes). Real Hyper-V/vTPM execution and a real isolated identity environment are not implemented or verified; real non-fixture cleaning and non-100% DPI by eye are not verified here. See [docs/LIFECYCLE_VERIFICATION.md](docs/LIFECYCLE_VERIFICATION.md), [docs/TESTING.md](docs/TESTING.md) and [docs/QA_REPORT.md](docs/QA_REPORT.md).

## Documentation

- [CHANGELOG.md](CHANGELOG.md) - version history.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - structure and data flow.
- [docs/TESTING.md](docs/TESTING.md) - test map and results.
- [docs/QA_REPORT.md](docs/QA_REPORT.md) - QA history, audits and incident disclosure.
- [docs/CLEANER.md](docs/CLEANER.md) - Cleaner rules and backup format.
- [docs/LIFECYCLE_VERIFICATION.md](docs/LIFECYCLE_VERIFICATION.md) - independent Cleaner and profile storage lifecycle checks and function classification.
- [docs/SIGNING.md](docs/SIGNING.md) - executable signing options.
- [docs/AI_HANDOVER.md](docs/AI_HANDOVER.md) and [AGENTS.md](AGENTS.md) - developer handover notes.
