# Hardware Identity Sandbox

A lightweight Windows desktop app for safe game maintenance and simulated identity profiles.

**Minimalistic in operation. Informative in presentation. Reliable underneath.**

Version 1.8.1. Windows 10 or 11, 64-bit. No Python installation is needed for the packaged app.

![Game selection screen](docs/screenshots/home.png)

Version 1.7.0 introduced a redesigned game-first interface: a compact dark window with a custom title bar, near-black backgrounds, charcoal rounded panels, muted purple accents, a footer status line with the app version, and dedicated management pages for Profiles, Backups and Settings.

Version 1.8.0 is a visual refinement pass on that same design. It adds DPI-aware original artwork (higher-resolution cards, banners and compact logos), rounded selection and hover highlighting that follows the card corners, more consistent borders, alignment, spacing, typography and button sizing, and removes clipped or stale highlight artefacts. Layout, navigation, the black and purple colour scheme, window size, wording and all backend behaviour are unchanged.

Version 1.8.1 is a standalone packaging release. The application is unchanged except for a bundled application icon (purple layers mark on a dark tile), shown by Windows and in the window/taskbar, and the version 1.8.1. It is built as a single windowed executable with version information; double-click it to launch. No console window opens and no installer or Python is needed.

## Overview

Hardware Identity Sandbox has two independent tools for supported games:

1. **Cleaner** removes approved temporary files, logs and ordinary caches in one run, then stops. It creates a SHA-256 verified backup first and can restore it. No background service remains.
2. **Identity Sandbox** stores **simulated** hardware profiles as app data. It does not start a virtual machine, does not isolate an operating system or software, and does not change what Windows, games or other programs see. It never changes your physical PC, TPM, MAC addresses or Windows settings.

The app never edits your host hardware identity. It does not bypass anti-cheat, licensing or platform checks. Do not use it to evade game bans or platform restrictions.

![Game function screen](docs/screenshots/game-functions.png)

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

## Repository, releases and download

- **Repository:** [vBlue-Okinawa/hardware-identity-sandbox](https://github.com/vBlue-Okinawa/hardware-identity-sandbox). It is **public**; anyone can view the source and download releases without a GitHub account.
- **Latest release:** [releases/latest](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases/latest).
- **Direct ZIP download (latest release):** [HWIdentitySandbox-1.8.1-win64.zip](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases/latest/download/HWIdentitySandbox-1.8.1-win64.zip).
- **Direct executable download:** [HWIdentitySandbox.exe](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases/latest/download/HWIdentitySandbox.exe).
- **Checksums:** [SHA256SUMS.txt](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases/latest/download/SHA256SUMS.txt).
- **All releases:** [releases](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases).

### Download and launch

1. Download `HWIdentitySandbox-1.8.1-win64.zip` from the latest GitHub release (currently v1.8.1).
2. Extract the ZIP to any folder (for example `Desktop\HWIdentitySandbox`).
3. Run `HWIdentitySandbox.exe`.

Windows may show a SmartScreen warning because the executable is **unsigned**. Choose "More info" and "Run anyway" only if you downloaded it from the official release page. No installer, admin rights or separate Python is needed. Verify the downloaded ZIP or executable with `certutil -hashfile <file> SHA256` and compare it with the release checksums.

## System requirements

- Windows 10 or Windows 11, 64-bit (the packaged build is a Windows x64 executable).
- About 100 MB of free disk space for the application and its working data.
- No Python installation, separate runtime, installer or administrator rights are needed to run the packaged app.
- An internet connection is needed only to download the release, not to run the app. The app makes no network calls.
- The executable is unsigned, so Windows SmartScreen may show a warning.
- Optional Hyper-V provisioning script export is export-only and unverified. Running such a script separately needs a suitable Hyper-V-capable Windows Pro/Enterprise host and administrator rights.

Identity profiles are simulation data only. They do not create or change a virtual machine, OS isolation or any hardware identity seen by Windows or games.

## Screenshots

| Game selection | Game functions |
|---|---|
| ![Games](docs/screenshots/home.png) | ![Functions](docs/screenshots/game-functions.png) |

| Identity profile selection | Persistent profile warning |
|---|---|
| ![Identity profiles](docs/screenshots/identity-profiles.png) | ![Warning](docs/screenshots/persistent-warning.png) |

| Operation progress | Cleaner completion |
|---|---|
| ![Progress](docs/screenshots/progress.png) | ![Result](docs/screenshots/result.png) |

| Simulated identity result | Profiles |
|---|---|
| ![Identity result](docs/screenshots/result-identity.png) | ![Profiles](docs/screenshots/profiles.png) |

| Backups | Settings |
|---|---|
| ![Backups](docs/screenshots/backups.png) | ![Settings](docs/screenshots/settings.png) |

| Rust game screen | Before (1.7.0) and after (1.8.0) comparison |
|---|---|
| ![Rust game functions](docs/screenshots/game-functions-rust.png) | [![Before and after comparison](docs/screenshots/before-after.jpg)](docs/screenshots/before-after.jpg) |

Screenshots show the real Tk application in mock mode with `--mock-cleaner` fixture data, captured at 100% scaling from an actual run (development screenshot driver, not the packaged executable). No real game files or physical identifiers are shown. The main screenshots were recaptured from the 1.8.1 application, so their footer shows `v1.8.1`. `docs/screenshots/before/` keeps the previous 1.7.0 captures for comparison, and `docs/screenshots/qa/` contains captures at 125% and 150% Windows display scaling and at the minimum window size (1040x680) from 1.8.0; both sets are kept unchanged.

## How to use

Normal workflow: **Open app → Select game → Select function → View result**.

1. On **Choose a game**, check the card status (`Installed · Ready`, `Not installed` or a detection attention message). Installation status is detected read-only and is not hardcoded. The first ready game is highlighted.
2. Open a game card to see its banner and two independent cards: **Cleaner** and **Identity Sandbox**, plus the compact information strip beneath them.
3. For cleaning, open the Cleaner card. The progress screen shows real stages and a measured bar once files are being processed (indeterminate while scanning). Choose **Cancel safely** if needed, then read the completion screen.
4. For identity profiles, open the Identity Sandbox card and choose **Temporary Identity Profile** or **Persistent Identity Profile**. Temporary profiles are app-session records; persistent profiles require the risk acknowledgement. Both create simulated app data only.
5. Use the footer links or the management sidebar (**Games**, **Profiles**, **Backups**, **Settings**) to view or end the app session, open, restore or remove persistent simulated profiles, and verify, restore or delete backups.
6. Detailed legacy controls (Workspace, Cleaner, Saved profiles, Compatibility, Diagnostics) remain available under **Settings → Advanced tools**.

### Cleaner

- **What it does:** scans approved locations for the selected game and removes matching temporary files and ordinary caches.
- **Rust:** install-root `output_log*.txt`, downloaded media under `<Rust install>\temp`, Rust temp files, cache logs and Rust crash dumps.
- **Robrun (ROB RUN):** `LocalLow\Kefir\ROB RUN` player logs, Robrun cache files, temp files and crash dumps.
- **Protected:** saves, settings, credentials, game binaries, anti-cheat folders and unrelated apps.
- **Backup:** created automatically with per-file SHA-256 checksums before any file is removed.
- **Undo:** restore the backup from the **Backups** page. Restoring consumes the restored files from that backup; the backup entry is removed when fully consumed. Backups stay until you restore, delete them, or a retention limit removes them.
- **Restart:** not required. **Reversible:** yes, while the backup exists.

### Identity Sandbox (simulation only)

- **What it does:** stores a simulated hardware profile (board serial, SMBIOS UUID, storage serials, MAC addresses, machine ID, computer name and a vTPM plan) and lets you name it, save it and export a Hyper-V bundle manifest.
- **What it does not do:** it does **not** start a VM, isolate any process, redirect hardware queries, or change what games, Windows or other software see. It never changes physical hardware, TPM, MAC addresses or Windows settings.
- **Temporary Profile:** an app-session-only simulated record. It is discarded when you end the session, the app restarts or a stale session is found at startup. No risk acknowledgement is needed.
- **Persistent Profile:** a simulated record saved in the app's profile library. It persists across app restarts until you explicitly remove it. Activation requires the risk acknowledgement each time.
- **End session** on the **Profiles** page or the identity result screen discards temporary simulated profiles. Persistent profiles stay in the library.
- **Open / Restore / Remove:** the **Profiles** page activates an existing persistent simulated profile (with the risk acknowledgement), restores a profile from its latest safety backup, or removes it with confirmation. Removing or restoring creates a safety backup first.
- **Export:** the Hyper-V script under **Settings → Advanced tools → Workspace** is export-only and unverified. It applies only static MAC addresses and optional vTPM to a new empty VM; it does not set the other identifiers inside a guest OS. See [docs/HYPERV_VTPM.md](docs/HYPERV_VTPM.md).

### Persistent profile risk acknowledgement

Before a persistent profile is activated, the app shows a warning with these points and requires you to tick:

> I understand the risks and limitations associated with persistent identity profiles.

The **I Understand — Continue** button stays disabled until the box is ticked. The warning explains:

- **Compatibility:** simulated values are app data only; no VM or OS isolation exists, so game/software compatibility is neither provided nor tested.
- **Licensing:** nothing is written to Windows or firmware, so activation is unaffected. A separately exported VM may be treated as a new device and need re-activation.
- **Authentication:** games, anti-cheat and sign-in services do not see these values. A separate VM may be challenged as an unfamiliar device.
- **System and environment:** a separate VM needs Hyper-V, a vTPM, extra disk space, memory and administrator rights. Windows Home cannot run it. This app does not require a restart.
- **Data loss:** profiles can be removed or replaced by a restore. App backups cover simulated profiles and Cleaner files only; they do not protect a guest OS, game installs or game saves.
- **Backup and restoration:** backups stay local and can expire under retention limits. Restoring can replace current profile data. Hyper-V export is export-only and unverified; it applies only MAC addresses and vTPM to a new VM, not the other simulated identifiers inside a guest OS.
- **Third-party terms:** using modified or virtualised environments may conflict with third-party terms of service. You are responsible for how you use exported data.

The warning cannot be bypassed through ordinary navigation. This app does not claim persistent profiles are universally compatible or risk-free.

### Backups and restoration

- **Backups page:** lists real Cleaner backups and profile safety backups with game or environment, title, creation date, size, associated operation, and **Restore** and **Delete** buttons. **Verify integrity** checks every recorded SHA-256 checksum and reports Cleaner and profile counts and failures. No fictional or demonstration backup rows are created in production builds.
- **Cleaner backups:** verified by SHA-256 before restore; restore never overwrites an existing file. Restore is per file: intact files can be restored, a damaged file is refused with an error and left in the backup. Restored files are removed from the backup, so a fully restored backup disappears from the list. Use **Verify integrity** first to detect damage before restoring.
- **Profile backups:** saved automatically before a persistent profile is edited or removed; restore or delete them from the **Backups** page. Restoring a profile backup replaces the current profile (a safety backup is created first) and consumes the restored backup; deleting asks for confirmation and also keeps a safety backup.
- Backups stay on disk across app restarts unless restored or deleted. Retention limits apply to Cleaner backups.
- Insufficient disk space is checked before a cleaner run starts.
- Backups are stored in the app data folder (`%LOCALAPPDATA%\HWIdentitySandbox` by default, or the folder chosen with `--data-dir`).

## Supported games

| Game | Detection | Cleaner | Identity Sandbox |
|---|---|---|---|
| Rust | Steam registry, `SteamPath`, library folders, uninstall entries, known folders, custom folders | Yes (real files, backup + restore) | Simulated profile only |
| Robrun (ROB RUN) | Registry install entries, common folders (`Robrun`, `Rob Run`, `ROB RUN`, `ROBRUN`), LocalLow data, custom folders | Yes (real files, backup + restore) | Simulated profile only |

If automatic detection fails, use **Folders...** on the game screen to add a custom installation folder. The folder must contain the game's install markers.

## Artwork

All artwork is local and bundled in `src/hw_identity_sandbox/ui/assets/<game>/` for game ids `robrun` and `rust`. Each game has three kinds (`card`, `banner`, `logo`) at five DPI scales (`1x`, `1.25x`, `1.5x`, `1.75x`, `2x`): 30 PNG files in total. The UI chooses the nearest scale variant for the current Windows display scaling, so the artwork stays sharp at 100%, 125%, 150% and higher settings. Logical sizes are 330x74 for cards, 1100x220 for banners and 92x22 for compact logos. All variants keep the original aspect ratio. The image data is loaded by Tk `PhotoImage` at runtime; there are no external image URLs and Pillow is not a runtime or build dependency. All 30 files are included in the packaged executable.

**Game branding and source of each asset:**

- **ROB RUN (`robrun`):** the card and banner show an original warm desert/settlement scene with a lone traveler silhouette and the white italicised split `ROB RUN` wordmark. The compact logo is the same white italicised `ROB RUN` wordmark. No Roblox logo is used. The artwork is original and was generated locally with `scripts/generate_artwork.py`; it is not official Kefir artwork.
- **Rust (`rust`):** the card and banner show an original misty forest and industrial outpost scene combined with the Rust logo mark. The logo mark was rendered from the public-domain Wikimedia Commons `Rust_vector_logo.svg` source, stored locally as `scripts/artwork_sources/rust_logo.png` (14 KB) and composited into the local PNGs. The compact logo is the Rust wordmark. It is not official Facepunch key art.
- **Licensing limitation:** official Kefir (ROB RUN) and Facepunch (Rust) artwork is not bundled because this project has no permission or licence that clearly allows redistributing it. The bundled scenes and wordmarks are original permitted stand-ins. They are honest representations of each game, not copied store or press-kit artwork. No game's branding is reused for another game. The Profiles page stays app-branded because profile records are not tied to one game.

`scripts/generate_artwork.py` regenerates the 30 PNGs deterministically from original drawing code plus the Rust logo source. It uses Pillow in the development environment only; Pillow is not imported by the app or by the build. The old cropped files (`robrun.png`, `rust.png`, `robrun-banner.png`, `rust-banner.png`) were removed. To change the artwork, replace the files in the matching `<game>/<kind>@<scale>.png` paths (same sizes) or edit the generator; no UI code change is needed. `tests/test_art_assets.py` checks the directory structure, exact 30-file set, image dimensions, removed legacy names and absence of runtime URLs. The artwork generator draws no Roblox logo; no Roblox asset or name is used.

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
- **Navigation:** the footer always links to Profiles, Backups and Settings. On management pages, use the sidebar to switch between Games, Profiles, Backups and Settings.
- **Identity values are not visible in a game or diagnostic tool:** expected. Identity profiles are simulation data only; this app does not create an isolated OS or intercept hardware queries.
- **App says an operation is running:** wait for it to finish or use Cancel on the progress screen. Only one operation runs at a time.
- **Reset app data:** close the app and remove `%LOCALAPPDATA%\HWIdentitySandbox`. This deletes profiles and backups.
- **Diagnostics:** open **Advanced → Diagnostics** or run `HWIdentitySandbox.exe --diagnostics --report-out report.txt`.

## Known limitations

- **Identity profiles are simulated app data only.** The app does not start a VM, isolate an OS, redirect hardware queries, or change what Windows, games, anti-cheat or other software see. No isolated hardware environment exists in this app.
- **Hyper-V provisioning script export is export-only and unverified.** It was syntax-checked, not run on a Hyper-V host. It applies only static MAC addresses and optional vTPM to a new empty VM, not the other identifiers inside a guest OS.
- **Cleaner is verified on isolated fixture files only.** Automated tests never clean real game installations. A real cleanup needs explicit confirmation and a non-temp backup folder.
- **Official game artwork is not bundled.** Official Kefir (ROB RUN) and Facepunch (Rust) key art is not redistributed because the project has no clear redistribution permission. Bundled scenes and wordmarks are original permitted stand-in artwork; the Rust mark uses a public-domain Wikimedia Commons source. See [Artwork](#artwork).
- **Rounded borders are drawn by Tk canvas shapes without anti-aliasing.** At close inspection they show slight pixel stepping; geometry and highlights align to the rounded containers.
- **Some display scales were checked statically only.** Artwork variants exist for 175% and 200%, but visual review covered 100%, 125% and 150% scaling and the minimum 1040x680 window.
- **Packaged-window visual checks have a scope limit.** The packaged executable was visually checked on the home screen, the ROB RUN game screen and the identity choice screen. Rust banner/logo and the other screens are covered by unit tests and source-app captures.
- **The executable is unsigned.** SmartScreen may warn; verify the SHA-256 from the release.
- **The repository is public.** Anyone can view the source and download releases without a GitHub account. Release downloads were checked without a GitHub login.

## Report a bug

Open an issue on the [GitHub issue tracker](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/issues) with: app version (from `HWIdentitySandbox.exe --version`), Windows version, steps to reproduce, what you expected and what happened, and the diagnostic report if possible. Do not attach raw hardware identifier dumps or personal files.

## Lifecycle verification

`scripts/verify_lifecycles.py` checks actual files and hashes from outside the app in separate child processes. It confirms Cleaner one-shot behaviour, backup integrity, byte-identical restore and tamper refusal for isolated fixture files. It also confirms that temporary simulated profile storage is discarded across process exit and persistent simulated profile storage is reloaded, while explicitly labelling that as simulation only. Results and limits are in [docs/LIFECYCLE_VERIFICATION.md](docs/LIFECYCLE_VERIFICATION.md).

## Build from source (developers)

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1
```

Python 3.12, PyInstaller 6.22.3 and `cryptography==51.0.1` (see `requirements-build.txt`). Output: `dist\HWIdentitySandbox.exe`. After a successful build, the script also writes `dist\README.txt` (from `packaging/README.dist.txt` with the current version), `dist\HWIdentitySandbox-<version>-win64.zip` (exe + README.txt) and `dist\SHA256SUMS.txt`. To rebuild only those package files from an existing exe, run `.venv\Scripts\python.exe scripts\package_dist.py`.

Test-only options: `--mock-inventory` uses fake hardware data. `--mock-cleaner` runs the Cleaner against synthetic Rust/Robrun files under `<data_dir>/fixture-env`; `--data-dir` must be inside a unique folder below the system temporary folder. Never point it at real game files.

## Verification status

Version 1.8.1: **290 automated tests pass** (`Ran 290 tests in 76.051s ... OK`), `ruff check src tests scripts --select F,E9` passes, and `scripts/verify_lifecycles.py` exits 0 with unchanged results. `scripts/build.ps1` built the standalone release executable. The new app-icon test verifies that `src/hw_identity_sandbox/resources/app.ico` is a valid multi-size ICO with 16, 32, 48, 64, 128 and 256 px frames.

Release build verification: `dist\HWIdentitySandbox.exe` is 18,377,251 bytes (17.5 MB), version 1.8.1, SHA-256 `2d5d574ae34c9f2b3095865b0a7db392156d8b377eba93c5c756a4018ac1a4f1`. `dist\HWIdentitySandbox-1.8.1-win64.zip` is 18,095,006 bytes (17.3 MB), SHA-256 `ce92abfdaed13e5c86b49dfab9fbc6f3913f662dac40b02443ec55f6ed2f0fd5`. The exe is a 64-bit Windows GUI PE (machine `0x8664`, subsystem `2`, no console window), with FileVersion/ProductVersion 1.8.1 and icon resource. The PyInstaller archive contains all 30 artwork variants plus `app.ico`. The ZIP passed its integrity test; the extracted copy outside the project returned `Hardware Identity Sandbox 1.8.1` for `--version`, exited 0 for `--help` and exited 0 for headless `--mock-inventory --diagnostics --report-out`. The extracted GUI launched in mock mode as one visible 1160x740 window; the home screen showed bundled artwork and `v1.8.1`, clicking ROB RUN opened its game screen, Windows reported the executable icon, and `WM_GETICON` reported the running window icon handles as set. The icon adds about 26 KB to the one-file build.

Version 1.8.0: **289 automated tests pass** (`Ran 289 tests in 78.589s ... OK`), `ruff check src tests scripts --select F,E9` passes, and `scripts/build.ps1` ran the suite and built the executable. `scripts/verify_lifecycles.py` exited 0 with unchanged results: a child process cleaned 14 fixture files, all 14 backup files matched the original SHA-256 hashes, a second child process restored all 14 files byte-identically, a damaged backup file was refused with intact files restored byte-identically and the backup kept, and the profile storage check confirmed temporary simulated profile expiry and persistent simulated profile reload across two processes.

Visual QA for 1.8.0 used the actual Tk app in mock mode with fixture data (development PrintWindow driver; not the packaged executable): all primary and management screens were captured and inspected at 100% scaling (home, ROB RUN and Rust game functions, identity profile choice, persistent warning unchecked and checked, progress, Cleaner result, simulated identity result, profiles, backups after verification, settings). Home and both game-function screens were also inspected at 125% (1450x925) and 150% (1740x1020), and at the minimum window size (1040x680). See `docs/screenshots/`, `docs/screenshots/before/` and `docs/screenshots/qa/`.

The packaged 1.8.0 executable and ZIP were copied outside the project folder and verified. The ZIP test passed and contains `HWIdentitySandbox.exe` plus `README.txt`. PyInstaller archive listing shows all 30 artwork entries (15 ROB RUN, 15 Rust). `--version` returned `Hardware Identity Sandbox 1.8.0`; `--help` exited 0; headless `--mock-inventory --diagnostics --report-out` exited 0. The GUI launched in mock mode from the extracted ZIP, and its 1160x740 home window was captured from outside the process with both bundled card artworks and the `v1.8.0` footer. Clicking the ROB RUN card in the packaged window loaded the bundled ROB RUN banner and game screen; clicking Identity Sandbox loaded the compact ROB RUN logo in the title. The Rust banner and compact logos are covered by unit tests and source-app captures; they were not clicked through in the packaged window. Build: `dist\HWIdentitySandbox.exe` 18,351,376 bytes (17.5 MB), SHA-256 `3fcf8f5ac6cd8e3c2ec5d994050a7b138f4c899014e0c3d57f51bf2a48dd0e6b`. Archive: `dist\HWIdentitySandbox-1.8.0-win64.zip` 18,058,556 bytes (17.2 MB), SHA-256 `ca0753866295e6414b86c96af37dde642ecc654d8e1afeed967e3faf87da9692`. `dist\SHA256SUMS.txt` lists both hashes.

Publication: version 1.8.1 is the latest release in the public repository [vBlue-Okinawa/hardware-identity-sandbox](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases/tag/v1.8.1) (tag `v1.8.1`). Version 1.8.0 remains available at [v1.8.0](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases/tag/v1.8.0) with its original commit `b624a3f`, tag and assets unchanged. Release assets for the latest release are downloaded without a GitHub login, verified with `sha256sum -c`, and compared byte-for-byte with the local `dist/` files; the `releases/latest` endpoint points to the newest verified release, which is neither draft nor prerelease. See the 1.8.1 build results above and the changelog for hashes.

Limits: official Kefir and Facepunch artwork is not redistributed; original artwork is used and disclosed above. Tk canvas shapes are not anti-aliased, so rounded borders show slight pixel stepping at close inspection; geometry and highlights align to the rounded containers. 175% and 200% variants exist and pass static checks, but were not inspected visually. Real Hyper-V/vTPM execution, a real isolated identity environment, real non-fixture cleaning, manual taskbar minimize/restore by hand and packaged-exe interaction beyond home, ROB RUN game and identity screens are not verified here. See [docs/LIFECYCLE_VERIFICATION.md](docs/LIFECYCLE_VERIFICATION.md), [docs/TESTING.md](docs/TESTING.md) and [docs/QA_REPORT.md](docs/QA_REPORT.md).

## Documentation

- [Releases](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases) - downloadable builds and checksums.
- [CHANGELOG.md](CHANGELOG.md) - version history.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - structure and data flow.
- [docs/TESTING.md](docs/TESTING.md) - test map and results.
- [docs/QA_REPORT.md](docs/QA_REPORT.md) - QA history, audits and incident disclosure.
- [docs/CLEANER.md](docs/CLEANER.md) - Cleaner rules and backup format.
- [docs/LIFECYCLE_VERIFICATION.md](docs/LIFECYCLE_VERIFICATION.md) - independent Cleaner and profile storage lifecycle checks and function classification.
- [docs/SIGNING.md](docs/SIGNING.md) - executable signing options.
- [docs/AI_HANDOVER.md](docs/AI_HANDOVER.md) and [AGENTS.md](AGENTS.md) - developer handover notes.
