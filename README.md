# Hardware Identity Sandbox

A standalone Windows desktop tool for hardware-identity testing. It shows this computer's real hardware identifiers in read-only mode and creates randomized, isolated simulated profiles for development and test work. Simulated values never touch the host firmware, host TPM, WMI providers or Windows identity stores.

![Workspace with a generated simulated profile](docs/screenshots/workspace-simulated.png)

> The screenshots were captured from the built executable with `--mock-inventory`. The title bar says "Mock data" so mock values cannot be mistaken for real hardware values.

## What it does

| Requirement | How the app meets it |
|---|---|
| Clean, minimal GUI | A Tkinter desktop window with five pages: Workspace, Cleaner, Saved profiles, Compatibility and Diagnostics. |
| Read-only physical identifiers | Reads CIM/WMI and the Windows MachineGuid registry value through one read-only PowerShell query per refresh. |
| Randomised profiles | Generates a motherboard serial, SMBIOS UUID, two storage serials, two locally administered unicast MAC addresses, a machine ID and a computer name. |
| Virtual TPM configuration | Every profile has a vTPM plan: Hyper-V Generation 2, TPM 2.0, certificate key protector. It can be toggled per profile. |
| Temporary profiles | A temporary profile expires on environment restart, shutdown, app close, or recovery from a crashed previous run. |
| Save and reset | Save converts a temporary profile into a durable library profile. Reset clears the workspace. Edits to saved profiles use Save changes, and the previous version is backed up automatically. Deleting a saved profile also keeps an automatic backup. |
| Clear separation | Physical values are in a teal "PHYSICAL HARDWARE / READ-ONLY" card. Simulated values are in an amber "SIMULATED PROFILE / SANDBOX ONLY" card. Export files and logs say the same. |
| Compatibility checks | Checks Windows/PowerShell availability, Windows edition, Hyper-V service, profile format, physical-value collisions and vTPM readiness. |
| Diagnostics and errors | Rotating log file, in-app activity log, redacted diagnostic report, and user-facing error dialogs. Corrupt files are quarantined, not deleted. |
| Game Cleaner | Dedicated Cleaner tab for Rust, Robrun (ROB RUN) and sandbox test data. It detects installations from Steam, registry and custom paths, previews supported leftovers, cleans with automatic SHA-256-checksummed backups, restores backups, selects individual backups, cancels scan, cleanup, restore and verification safely, and recovers interrupted cleanups and restores. Folders... adds custom install folders without editing files. See [docs/CLEANER.md](docs/CLEANER.md). |
| Backup management | Saved-profile and Cleaner backups are checksummed and pruned by age, count and total size. Optional Windows DPAPI encryption protects new backups for the current Windows user and computer. New Cleaner backups can also use an optional portable passphrase (scrypt + AES-256-GCM); the passphrase is never saved. The **Backups...** managers restore or delete a selected backup, verify all backups and edit retention limits. |
| Standalone executable | `dist\HWIdentitySandbox.exe`, built with PyInstaller as one windowed file (about 14.3 MB; includes `cryptography` for passphrase encryption). |

## Game Cleaner

Open the **Cleaner** tab. The app scans only approved temp, cache, log, crash-dump and sandbox leftover folders for Rust, Robrun (ROB RUN) and the sandbox itself. The tab opens with a preview scan. Select or clear the three options, enter an optional **New backup passphrase** (8+ characters, never saved) for portable encrypted backups, then click **Clean selected**. Every removed file is stored in a SHA-256-checksummed backup that **Restore last backup** or **Backups...** can put back. Saved sandbox profiles are never touched. Real-host cleanup asks for explicit confirmation and shows the folders and size first. **Cancel** stops scan, cleanup, restore or verification safely between files. **Folders...** opens a picker for custom Rust/Robrun installation folders.

Rust detection reads Steam's `SteamPath`, `libraryfolders.vdf` in `steamapps` and `config`, uninstall entries and known data folders. Validated real-host rules cover `output_log*.txt` in the Rust install root and downloaded media cache in `<Rust install>\temp` (`*.webm`, `*.png`, `*.jpg`, `*.jpeg`). Custom installation folders are added with **Folders...** (or `custom_game_paths` in `settings.json`) and validated for game markers.

- Cleanup boundaries, supported patterns and backup format: [docs/CLEANER.md](docs/CLEANER.md).
- Tests, benchmarks and limitations: [docs/QA_REPORT.md](docs/QA_REPORT.md).

## Safety and scope

This project is deliberately a **sandbox**, not a spoofer.

- The app **reads** hardware data. It does not write firmware, SMBIOS, ACPI, disk firmware, registry identity values, drivers or the host TPM.
- The app does not need administrator rights.
- The app does not bypass security controls, tamper with anti-cheat systems, or change licensing or activation state.
- Simulated identifiers exist only in the app's data folder, its interface, its diagnostic-safe state and exported bundles. They are **not** visible to other programs through WMI or Windows APIs.
- An optional exported PowerShell script can create a new Hyper-V Generation 2 VM on an internal switch, set the profile's static MAC addresses on that VM and enable a certificate-protected virtual TPM. It runs only when you review it and start it yourself from an elevated shell. It does not change host firmware, the host TPM or host Windows identifiers.
- The exported script does not inject motherboard serial, SMBIOS UUID, storage serial, machine ID or computer name values into the guest. Those remain manifest-only test data for a guest test harness.
- The Cleaner uses explicit allow-listed folders and filename patterns. It skips anti-cheat folders, configs, saves, credentials, binaries and linked folders. It never scans the whole disk, edits the registry, or uses uninstall scripts.
- Tests, benchmarks and QA fixture runs run inside a fail-closed temporary boundary. A fixture cleaner cannot read the real registry without an explicit fake registry, cannot use roots outside its boundary and cannot restore/delete another environment's backups. Real-host cleaning requires explicit confirmation and a permanent (non-temp) backup folder.

See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full boundary and [docs/HYPERV_VTPM.md](docs/HYPERV_VTPM.md) for the vTPM export details.

## Quick start

Run the built executable:

```powershell
.\dist\HWIdentitySandbox.exe
```

Try it with mock data in a temporary data folder:

```powershell
.\dist\HWIdentitySandbox.exe --mock-inventory --data-dir "$env:TEMP\hwis-demo"
```

By default the app stores data in `%LOCALAPPDATA%\HWIdentitySandbox`:

```text
settings.json            Optional settings: backup retention limits, backup encryption and custom game paths
profiles\<uuid>.json     Saved profiles (durable)
profile-backups\<id>.json Automatic checksummed backups of saved profiles before edits, deletion and restores
session\session.json     Temporary profiles for the running test environment
cleaner\transactions\    Cleaner backup transactions and manifests
logs\app.log             Rotating diagnostic log (1 MB x 4 files)
.instance.lock           Advisory lock; one instance per data folder
```

### Command-line options

| Option | Meaning |
|---|---|
| `--data-dir PATH` | Use a different data folder. Useful for demos, tests and side-by-side sessions. |
| `--mock-inventory` | Development and testing only. Uses deterministic fake physical and host data and marks the window title with "Mock data". |
| `--diagnostics` | Run read-only checks, print a diagnostic report and exit without opening the GUI. |
| `--report-out PATH` | Write the diagnostic report to a file and exit. Use this with the windowed executable, which has no console. |
| `--version` | Print the version and exit. |

Headless diagnostics from the packaged windowed executable:

```powershell
.\dist\HWIdentitySandbox.exe --diagnostics --report-out "$env:TEMP\hwis-report.txt"
Get-Content "$env:TEMP\hwis-report.txt"
```

From source, the report also prints to the console:

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe -m hw_identity_sandbox --diagnostics --data-dir "$env:TEMP\hwis-check"
```

## Using the app

### Workspace

1. The **Physical hardware** card shows real identifiers read from CIM/WMI and the registry. Values cannot be edited. Select a row to see its exact source in the footer. Missing firmware values and common placeholders such as "To be filled by O.E.M." show as "Not available".
2. Select **Generate profile** to create a temporary simulated profile. It gets random values in standard formats:
   - Motherboard serial: `SIM-MB-` plus 12 hex digits
   - SMBIOS UUID: uppercase RFC 4122 version 4 UUID
   - Storage serials: `SIM-DISK-` plus 12 hex digits (two disks)
   - MAC addresses: locally administered, unicast, colon-separated (two adapters)
   - Machine ID: lower-case UUID version 4
   - Computer name: `SIM-PC-` plus 4 hex digits
3. Edit **Profile name** and press Enter or leave the field to commit the name.
4. Use **Configure virtual TPM (Hyper-V Gen 2)** to include or omit the vTPM plan. The plan is TPM 2.0 on a Hyper-V backend with a certificate key protector.
5. **Save profile** converts the temporary profile into a durable saved profile. **Save changes** appears when a saved profile has unsaved edits.
6. **Reset** clears the workspace. A temporary profile is discarded. A saved profile is only removed from the workspace; its library copy stays.
7. **Export VM bundle...** writes `profile.json`, `provision-hyperv.ps1` and `README.txt` to a folder you choose. Only simulated data and the plan are written. Nothing is executed.

The generator uses operating-system randomness (`random.SystemRandom`) by default. Each candidate is rejected if any value equals a known physical value or duplicates another value in the profile.

### Temporary and saved profiles

| Lifetime | Created by | Persists across app restart | Persists across Restart / Shut down | Visible in Saved profiles |
|---|---|---|---|---|
| Temporary | Generate profile | No | No | No |
| Saved | Save profile / Save changes | Yes | Yes | Yes |

The **test environment** is the app's isolated session:

- It starts automatically when the app opens and gets a random session ID.
- **Restart** discards the session and all temporary profiles, then starts a fresh session.
- **Shut down** ends the session, discards temporary profiles and disables Generate and Save until **Start environment** is selected.
- Closing the app shuts down the environment. Temporary profiles expire.
- If the app or computer stops unexpectedly, the stale `session.json` is found at next start and its temporary profiles expire. This is logged.
- Only one temporary draft is kept in the workspace. Generating another draft, loading a saved profile or resetting discards the current temporary draft.

### Saved profiles

The library lists durable profiles. Select one to see its full simulated values. From there you can load it into the workspace, export a VM bundle, delete it, or restore the latest backup.

Saved-profile edits and deletion are reversible:

- **Save changes** backs up the current library file before it writes the edited profile.
- **Delete** backs up the profile before it removes the library copy. Deleting the profile that is open in the workspace also clears the workspace.
- **Restore last backup** puts the newest backup back into the library. If that profile exists now, the replaced version is backed up first, so the restore can also be undone. If the profile is open in the workspace, the workspace shows the restored version.
- Backups are stored in `profile-backups\<id>.json`, separate from saved profiles. They are unencrypted by default; tick **Encrypt new backups with Windows DPAPI** in the backup manager to encrypt new backups for the current Windows user and computer only. The Cleaner does not scan this folder.
- If a backup cannot be written, the edit save or delete stops and the library file stays unchanged.
- Unsaved workspace edits do not change the library or create backups until you click Save changes. Reset on a saved profile clears only the workspace and does not change the library.
- Select **Backups...** to open the backup manager. It lists every backup with profile name, time, reason, size and integrity. Select a backup to **Restore selected** or **Delete selected**, or use **Verify all**. Restore backs up the replaced version first, so the restore can also be undone.
- Retention limits are shared by saved-profile and Cleaner backups. Defaults are 30 days, 100 backups and 200 MB total. `0` disables one limit. The newest backup is always kept. Limits can be edited in the backup manager; expired backups are removed automatically after backup, restore and cleanup, and **Remove expired now** applies limits immediately.
- Saved-profile backups include a SHA-256 checksum. A restore rejects a checksum mismatch. Cleaner backups include a SHA-256 checksum per file; **Backups...** on the Cleaner page shows created date, files, original content size, stored size, integrity and encryption, and restores/deletes/verifies a selected backup. Legacy backups without checksums stay readable and show as **Legacy**.
- Backup encryption uses Windows DPAPI (same Windows user and computer only) and is optional for new backups. Encrypted backups cannot be opened by another Windows account or computer. Encrypted files are checked for integrity before restore.
- Custom game folders are added with **Folders...** on the Cleaner page (no manual settings edit). `settings.json` still accepts `custom_game_paths`; invalid settings fall back safely with a Diagnostics warning. A custom Rust path is used only when it contains `RustClient.exe` or `RustClient_Data`; a custom Robrun path needs a Robrun executable or `_Data` folder and helps detection only.

### Compatibility

The Compatibility page is read-only. It shows PASS, WARN, FAIL and INFO rows:

- **Windows host**: the app targets Windows.
- **PowerShell queries**: Windows PowerShell must be available for read-only CIM/WMI queries.
- **Hyper-V platform**: reports whether the Windows host is Windows 10 or newer, whether virtualization and SLAT are available, whether the Windows edition can include Hyper-V, whether the service is running, and whether all 10 required PowerShell cmdlets are present (the 9 Hyper-V cmdlets plus `New-SelfSignedCertificate`). A stopped service, missing cmdlets, an old Windows build or disabled virtualization gets a warning, not a failure: the sandbox still works, but the vTPM export needs a suitable host.
- **Administrator rights**: informational. The app needs no admin rights; an exported script needs elevation when you run it.
- Windows Home has no supported Hyper-V alternative. The vTPM plan stays in the profile and export for use on a Pro, Enterprise, Education or Server host.
- **Simulated profile** checks: identifier format and uniqueness, collision with available physical values, vTPM plan, and a scope reminder.
- The **Virtual TPM plan** callout shows whether the current host is ready for Hyper-V. Snapshot details are in the footer; select a row to read the full text.

A warning means the in-app sandbox works but a feature has a host prerequisite. A failure means the profile or a required host capability is not usable.

### Diagnostics

The Diagnostics page has a redacted diagnostic report, recent activity and buttons to refresh or save the report. Logs and reports contain counts, states and profile names/IDs, but never raw physical identifiers or simulated identifier values.

## Virtual TPM and the Hyper-V bundle

Each profile carries this vTPM plan:

| Field | Value |
|---|---|
| Enabled | Your choice; enabled on generation |
| Backend | `hyper-v` |
| Version | `2.0` |
| Key protector | `certificate` |
| VM generation | 2 |
| Network | internal virtual switch |

Exporting a bundle only writes three files. When you run `provision-hyperv.ps1` yourself as administrator on a Hyper-V host, it:

1. Checks for elevation, the `vmms` service and the Hyper-V PowerShell module.
2. Creates or reuses the internal virtual switch `HWIS-Isolated` (or the `-SwitchName` you pass).
3. Creates a new Generation 2 VM (default name `HWIS-<first 8 hex of profile ID>`). It refuses to overwrite an existing VM with that name.
4. Creates one adapter per profile MAC address and sets each to the simulated static MAC address.
5. If vTPM is enabled, prompts for a password (or accepts `-KeyProtectorPassword`), creates a self-signed document-encryption certificate, writes a password-protected PFX backup under `ProgramData\HWIS\KeyProtectors`, applies the certificate-based key protector with `Set-VMKeyProtector`, and enables the vTPM with `Enable-VMTPM`.
6. Prints next steps. It does not install a guest OS or start the VM.

The certificate stays in `Cert:\LocalMachine\My`, and the PFX backup plus its password must be kept safe. The script contains no host-TPM protector path: it never writes to the physical TPM.

What the script changes and what it does not:

| Item | In the Hyper-V VM | In host firmware / host TPM / host Windows |
|---|---|---|
| Static MAC addresses | Applied to the new VM's adapters | Not changed |
| Virtual TPM | Enabled with certificate key protector | Host TPM and firmware not changed |
| Motherboard serial, SMBIOS UUID, storage serials, machine ID, computer name | Listed in `profile.json` only | Not changed |
| Network | Internal switch only (isolated) | Existing host networks not changed |

The generated script is ASCII-only and is syntax-checked with the Windows PowerShell parser in the test suite. It refuses to reuse an existing switch unless its type is Internal. The development machine runs Windows 11 Home without Hyper-V, so the script was **not executed** there. Validate it on a Hyper-V-capable test host before relying on it. See [docs/HYPERV_VTPM.md](docs/HYPERV_VTPM.md).

## Architecture at a glance

```text
┌──────────────────────────── Windows desktop ────────────────────────────┐
│  Tkinter UI (ui/app.py)                                                 │
│       │ reads state, calls actions, asks for confirmation               │
│       ▼                                                                 │
│  SandboxService (service.py) ── temporary/saved profile lifecycle       │
│       ├── ProfileStore (store.py)       atomic JSON files, session lock  │
│       ├── ProfileGenerator (generator.py)  random, physical-distinct    │
│       ├── InventoryProvider (inventory.py) ── read-only PowerShell CIM   │
│       ├── CapabilityProvider (capabilities.py) read-only host checks    │
│       ├── compatibility.py               PASS / WARN / FAIL / INFO      │
│       ├── provisioning.py                bundle + Hyper-V script text   │
│       └── diagnostics.py                 rotating log + memory log       │
└─────────────────────────────────────────────────────────────────────────┘
              │ optional export (files only; nothing is executed)
              ▼
   profile.json + provision-hyperv.ps1 + README.txt
              │ you run the script manually as administrator on a Hyper-V host
              ▼
   isolated Hyper-V Gen 2 VM: static MACs + certificate-protected vTPM
```

The core has no third-party runtime dependencies: only the Python standard library and Windows PowerShell. Full details, state transitions, schemas, privacy rules and extension points are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Project layout

```text
HWIdentitySandbox.spec          PyInstaller one-file windowed build spec
requirements-build.txt          Pinned PyInstaller version
packaging/
  launcher.py                   Absolute-import entry point for PyInstaller
  version_info.txt              Windows version resource for the exe
src/hw_identity_sandbox/
  cli.py, __main__.py           Argument parsing, GUI launch, headless modes
  service.py                    Application state and workflows
  settings.py                   Backup retention policy, encryption flag and custom game paths
  store.py                      Atomic JSON storage, backups, session state, instance lock
  backup_crypto.py              Optional Windows DPAPI encryption for backups
  isolation.py                  Fail-closed system-temp boundary for fixture cleaners
  models.py                     Profile/TpmConfig models and validation
  generator.py                  Random simulated profile generation
  inventory.py                  Read-only CIM inventory, mock provider
  capabilities.py               Read-only host capability checks, mock provider
  powershell.py                 Encoded read-only PowerShell bridge
  compatibility.py              Compatibility and isolation checks
  provisioning.py               Export manifest, provisioning script, README
  diagnostics.py                Logging and memory log buffer
  errors.py                     User-facing error types
  ui/app.py, ui/theme.py        Tkinter interface and palette
tests/                          unittest suite with mocks and temp folders
scripts/                        build.ps1, build.bat, test.ps1, benchmark.py
CHANGELOG.md                    Version history
docs/                           Architecture, testing, vTPM notes, AI handover, screenshots
dist/HWIdentitySandbox.exe      Built standalone executable
```

## Build from source

Requirements:

- Windows 10 or 11, x64
- Python 3.12 or newer with Tkinter (the python.org installer includes it)
- Internet access once to install the pinned PyInstaller version into `.venv`

Recommended (creates `.venv` when missing, installs PyInstaller, runs the tests, builds the exe):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
```

or:

```bat
scripts\build.bat
```

Skip tests for a faster rebuild:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1 -SkipTests
```

Manual equivalent:

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-build.txt
$env:PYTHONPATH = "src;tests"
.\.venv\Scripts\python.exe -m unittest discover -s tests
Remove-Item Env:PYTHONPATH
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --distpath dist --workpath build\pyinstaller HWIdentitySandbox.spec
```

Output: `dist\HWIdentitySandbox.exe`. PyInstaller does not cross-compile; run the build on Windows. The executable is not code-signed, so Windows SmartScreen may show a warning on other computers.

Run the tests without building:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1
```

### Source checkout note

The workspace root also contains an unrelated `rust-monitor/` folder that was present before this project. It is not part of Hardware Identity Sandbox and is not referenced by the app, spec, scripts or tests.

## Verification status

At version 1.5.0 (2026-12-30):

- **267 automated tests pass** with mock hardware data, mock game folders and temporary folders (`Ran 267 tests in 27.346s ... OK`). Static check `ruff --select F,E9` passes. New in 1.5.0: passphrase encryption/decryption, wrong and damaged passphrase handling, wrong-passphrase restore preflight without manifest changes, cleanup/restore/verify cancellation and rollback, interrupted-restore checkpoints, interrupted passphrase-cleanup recovery into a restorable backup, empty-file encryption round trips, 20 install-compatibility fixture tests, 36 simulated Hyper-V/vTPM tests and 2 `--mock-cleaner` fixture tests.
- Safety and backup tests cover fail-closed fixture boundaries (fixtures outside the system temporary folder are rejected), the 1.3.0 incident scenario (outside registry path ignored, outside files untouched), env without registry reader rejection, real-host confirmation and temp-backup refusal, cross-environment backup refusal, mismatched manifest IDs, SHA-256 verification and tamper rejection, missing backup files kept and reported, interrupted cleanup rollback after a file grew, scan-then-grow-then-clean restore, stored-size retention, optional DPAPI encryption round trips and damaged-payload rejection, legacy size-only backups, extreme retention limits, selected Cleaner backup restore/verify/delete, custom folder picker and scan cancellation.
- Build 1.5.0: `scripts\build.ps1` ran all 267 tests and rebuilt `dist\HWIdentitySandbox.exe` (14,995,414 bytes, 14.3 MB, version 1.5.0, unsigned). `--version` returned `Hardware Identity Sandbox 1.5.0`. Headless `--mock-inventory --diagnostics --report-out` returned exit 0 and included `Build mode: frozen executable`, `Passphrase backup encryption: available (self-test ok)`, `Backup encryption: off; passphrase encryption: available; checksum: SHA-256` and the vTPM readiness detail.
- Packaged 1.5.0 executable visually reviewed at 100% scaling with mock data and `--mock-cleaner` fixture folders in a temporary data folder: Workspace; Saved profiles and the Saved-profile backups dialog (integrity check); Cleaner page; Cleaner backups dialog with a passphrase backup (Verify all prompt, restore confirmation, wrong-passphrase problem message); Folders dialog; forced-shutdown recovery note; read-only host-mode scan. The window was resized to 1060x720, maximized to 1920x1032 and restored. It closed cleanly. The real-host clean confirmation dialog was not clicked in the packaged app (the fixture path skips confirmation by design); the fixture clean/restore flow and native prompts were exercised. Other DPI values were tested programmatically only.
- All destructive cleaner tests used isolated fixtures, fake registries or `--mock-cleaner` data folders inside the system temp folder. No real game file was cleaned in 1.5.0 development.
- Host readiness on the real host (unchanged): edition `Core`, Hyper-V `NotInstalled`, 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` is present), not ready. Hyper-V/vTPM behavior is simulated in tests only.
- Benchmark (4,001 files, same script as 1.4.0, final build after audit fixes): scan 709.1 ms, clean + backup 3,335.8 ms, restore 4,155.1 ms; scan allocation peak 0.41 MB. Packaged GUI window ready 666.6 ms, GUI peak working set 44.3 MB, headless diagnostics 1,283.2 ms and 71.5 MB, executable 14.3 MB (1.4.0: 693.8 / 2,546.5 / 3,656.1 ms; 717.1 ms / 47.5 MB; 897.0 ms / 36.7 MB; 10.6 MB). Diagnostics now render only on the Diagnostics page, so GUI startup and memory no longer load `cryptography` at startup and are at or below the 1.4.0 values. Clean and restore remain slower than 1.4.0 because every clean writes a per-file journal record and reads every file for SHA-256; headless diagnostics stays higher because it runs the encryption self-test, and the executable is larger because it bundles `cryptography`. Revo Uninstaller was not installed, so no comparison was measured.
- Not verified here: actual Hyper-V VM creation, vTPM enablement inside a guest, Windows 10 or Pro/Enterprise hosts, elevated physical TPM queries, visual inspection above 100% scaling, real game installs beyond fixture layouts, and non-English Windows. Those need suitable test machines. The executable remains unsigned; options are in [docs/SIGNING.md](docs/SIGNING.md).

Detailed results and a manual verification checklist are in [docs/TESTING.md](docs/TESTING.md).

## Known limitations

- Simulated motherboard serial, SMBIOS UUID, storage serials, machine ID and computer name are sandbox/manifest values. They are not injected into the host or into a guest OS. Only static MAC addresses and vTPM are applied by the optional Hyper-V script, and only inside a new VM.
- The app does not import external profile files. Profiles are created by the generator or edited through name and vTPM controls. Corrupt or hand-modified files that fail validation are quarantined.
- Saved-profile backups are plain JSON by default. Optional Windows DPAPI encryption (off by default) protects new saved-profile and Cleaner backups for the current Windows user and computer only. New Cleaner backups can instead use an optional passphrase (scrypt + AES-256-GCM) for portable recovery; the passphrase is never stored and cannot be recovered. Saved-profile backups do not support passphrases yet. Retention limits are applied automatically, but **0** disables a limit and lets backups grow until removed. Resetting a saved profile clears only the workspace; it has no undo because the library copy stays.
- The app is single-instance per data folder. A second instance pointed at the same folder gets an explanatory error.
- Hardware inventory needs Windows PowerShell and CIM access. Some firmware values are placeholders or missing; some queries, such as `Win32_Tpm`, may be denied without elevation.
- The UI was visually reviewed at 100% scaling on a 1280x860 window, at 1060x720 and maximized on 1920x1080. A programmatic layout test covers 150% scaling, but other DPI values were not visually checked.
- The executable is unsigned and has no installer or auto-update.
- vTPM provisioning is tailored to Hyper-V. Windows Home has no supported Hyper-V alternative. Other virtualisation products are not implemented; the `TpmConfig.backend` field exists so a future provider can be added.
- Cleaner cleanup rules are conservative. Custom game folders are added with **Folders...** and must contain recognizable install markers; Robrun custom paths help detection only. Robrun support covers `Robrun`, `Rob Run`, `ROB RUN` and `ROBRUN` folders, uninstall entries and direct logs under `LocalLow\Kefir\ROB RUN`. Only direct logs there are targeted; settings, saves, `Media`, `Sentry` and game install files stay protected. Real Rust/Robrun installations were not cleaned during QA.
- Revo Uninstaller is not installed on the development machine. No side-by-side performance or manual-interaction comparison was measured, so no claim is made.
- Cleaner backups are unencrypted by default; optional Windows DPAPI or passphrase encryption is available. Every new Cleaner backup stores per-file SHA-256 checksums and a per-file journal line, which adds measurable cleanup/restore time on thousands of files. Passphrase-encrypted backups derive a separate scrypt key per file (about 40-50 ms per file on the development PC), so a passphrase cleanup, restore or verification of thousands of files takes minutes; benchmarks measure unencrypted backups only. A single backup file is read fully into memory when it is encrypted or decrypted (large multi-gigabyte files are not supported). Verify all takes one passphrase; a backup with a different passphrase counts as failed. A backup with restore conflicts stays until the user resolves them. Cancel applies to scans, cleanup, restore and verification; a single file move or hash is not interrupted mid-step, and delete stays atomic.
- The Cleaner backups, folder picker and encryption controls were visually reviewed in the 1.5.0 built window. The native Yes/No confirmation dialog was inspected in the packaged app for Restore. The real-host Clean confirmation dialog was not shown in the packaged app (fixture mode skips it by design) and was not clicked on a real game folder; real-Tk tests cover it.
- Session recovery includes the previous session start time when stale temporary profiles expire and quarantines corrupt files; it does not resume an interrupted editing session.

## Documentation map

- [README.md](README.md) - this guide.
- [CHANGELOG.md](CHANGELOG.md) - version history and release notes.
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) - components, data flow, state model, storage schemas, safety boundaries, extension points.
- [docs/HYPERV_VTPM.md](docs/HYPERV_VTPM.md) - virtual TPM design, exact script behaviour, requirements, assumptions and verification gaps.
- [docs/TESTING.md](docs/TESTING.md) - test strategy, commands, results and manual checks.
- [docs/CLEANER.md](docs/CLEANER.md) - supported cleaner locations, safety boundaries, backup and recovery.
- [docs/QA_REPORT.md](docs/QA_REPORT.md) - development, testing, audit fixes, benchmarks and limitations.
- [docs/AI_HANDOVER.md](docs/AI_HANDOVER.md) - current state, invariants, pitfalls and next steps for another AI.
- [AGENTS.md](AGENTS.md) - short operating guide for AI coding agents.

## Screenshots

| Saved profiles | Compatibility |
|---|---|
| ![Saved profiles](docs/screenshots/saved-profiles.png) | ![Compatibility checks](docs/screenshots/compatibility.png) |

| Empty workspace | Diagnostics |
|---|---|
| ![Empty workspace](docs/screenshots/workspace-empty.png) | ![Diagnostics](docs/screenshots/diagnostics.png) |
