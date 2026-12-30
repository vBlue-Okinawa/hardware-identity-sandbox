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
| Game Cleaner | Dedicated Cleaner tab for Rust, Robrun (ROB RUN) and sandbox test data. It detects installations, previews supported leftovers, cleans with automatic backups, restores backups and recovers interrupted cleanups. See [docs/CLEANER.md](docs/CLEANER.md). |
| Standalone executable | `dist\HWIdentitySandbox.exe`, built with PyInstaller as one windowed file (about 10.8 MB). |

## Game Cleaner

Open the **Cleaner** tab. The app scans only approved temp, cache, log, crash-dump and sandbox leftover folders for Rust, Robrun (ROB RUN) and the sandbox itself. The tab opens with a preview scan. Select or clear the three options, then click **Clean selected**. Every removed file is stored in a backup that **Restore last backup** can put back. Saved sandbox profiles are never touched.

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
profiles\<uuid>.json     Saved profiles (durable)
profile-backups\<id>.json Automatic backups of saved profiles before edits, deletion and restores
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
- Backups are stored in `profile-backups\<id>.json`, separate from saved profiles. The Cleaner does not scan this folder.
- If a backup cannot be written, the edit save or delete stops and the library file stays unchanged.
- Unsaved workspace edits do not change the library or create backups until you click Save changes. Reset on a saved profile clears only the workspace and does not change the library.
- Profile backups are not encrypted. They stay until a restore uses them, or until you remove files from `profile-backups`.

### Compatibility

The Compatibility page is read-only. It shows PASS, WARN, FAIL and INFO rows:

- **Windows host**: the app targets Windows.
- **PowerShell queries**: Windows PowerShell must be available for read-only CIM/WMI queries.
- **Hyper-V platform**: reports whether Hyper-V is installed and running, whether the Windows edition can include it, and whether the required PowerShell cmdlets are present. A stopped service, missing cmdlets or unchecked status gets a warning, not a failure: the sandbox still works, but the vTPM export needs a running Hyper-V service with its management cmdlets on Pro, Enterprise, Education or Server.
- **Administrator rights**: informational. The app needs no admin rights; an exported script needs elevation when you run it.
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

The generated script is ASCII-only and is syntax-checked with the Windows PowerShell parser in the test suite. It refuses to reuse an existing switch unless its type is Internal. The development machine for version 1.1.0 runs Windows 11 Home without Hyper-V, so the script was **not executed** there. Validate it on a Hyper-V-capable test host before relying on it. See [docs/HYPERV_VTPM.md](docs/HYPERV_VTPM.md).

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
  store.py                      Atomic JSON storage, session state, instance lock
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
scripts/                        build.ps1, build.bat, test.ps1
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

At version 1.2.0 (2026-12-29):

- **125 automated tests pass** with mock hardware data, mock game folders and temporary folders (`Ran 125 tests ... OK`).
- Saved profiles are now backed up automatically before Save changes and Delete, and **Restore last backup** restores the newest backup from the Saved profiles page. Tests cover store round trips, service edit/delete restore chains, backup-failure protection and the Saved-page restore path. A restore backs up the replaced version first, so it can be undone. Existing versions are in `profile-backups\<id>.json`; the Cleaner never scans them. The new Saved-page controls were exercised in the Tk UI smoke test but were not visually reviewed in the built window.
- Build 1.2.0: `scripts\build.ps1` ran all 125 tests and rebuilt `dist\HWIdentitySandbox.exe` (11,277,338 bytes, version 1.2.0, unsigned). `--version` returned `Hardware Identity Sandbox 1.2.0`. Headless `--mock-inventory --diagnostics --report-out` returned exit 0, reported `Build mode: frozen executable`, and listed `Saved-profile backups: 0` and the `profile-backups` folder in `[Storage]`.
- vTPM readiness now requires the Hyper-V management service to be running and the 9 Hyper-V cmdlets used by the exported script to be present. Stopped services, missing cmdlets and unchecked cmdlet status are not ready. Tests cover stopped, missing-cmdlet, unchecked and ready hosts.
- Robrun's real layout was checked read-only on this host: Steam install `Rob Run`, logs in `%USERPROFILE%\AppData\LocalLow\Kefir\ROB RUN`. Rules now target only the Unity log files there. A read-only scan listed 2 log files (685,875 bytes); no real game file was cleaned.
- The Cleaner was exercised in the built executable with a temporary fixture: scan, one-click clean with backup, automatic preview refresh and full restore worked in the real window. See [docs/QA_REPORT.md](docs/QA_REPORT.md).
- Local benchmark (4,001 files, 3 runs): scan median about 0.9 s, clean + backup about 1.7-2.0 s, restore about 2.0 s, packaged GUI window ready about 0.65 s, GUI peak working set about 47 MB, executable 10.75 MB. Revo Uninstaller was not installed, so no comparison was measured.
- The generated provisioning script parses successfully with the Windows PowerShell language parser, for both vTPM enabled and disabled profiles. It was not executed here.
- The real read-only provider was run on the development computer (Windows 11 Home, build 26300): 9 of 11 physical rows were available, `Win32_Tpm` returned "Access denied" without elevation, and the host check correctly reported that Windows Home lacks Hyper-V.
- The built `dist\HWIdentitySandbox.exe` was launched with `--mock-inventory` in a temporary data folder. The real window was inspected: generate, save, rename display, vTPM toggle state, navigation, compatibility selection, diagnostics scrollbars and clean close all worked. A forced stop left a stale temporary profile, which was logged as expired on the next launch.
- Not verified here: actual Hyper-V VM creation, vTPM enablement inside a guest, and behaviour on a Hyper-V-capable host. Those need a Windows Pro/Enterprise/Education/Server test machine.

Detailed results and a manual verification checklist are in [docs/TESTING.md](docs/TESTING.md).

## Known limitations

- Simulated motherboard serial, SMBIOS UUID, storage serials, machine ID and computer name are sandbox/manifest values. They are not injected into the host or into a guest OS. Only static MAC addresses and vTPM are applied by the optional Hyper-V script, and only inside a new VM.
- The app does not import external profile files. Profiles are created by the generator or edited through name and vTPM controls. Corrupt or hand-modified files that fail validation are quarantined.
- Saved-profile edits and deletion create automatic backups in `profile-backups`, and **Restore last backup** on the Saved profiles page restores the newest one. Resetting a saved profile clears only the workspace; it has no undo because the library copy stays. Profile backups are not encrypted and are not pruned automatically.
- The app is single-instance per data folder. A second instance pointed at the same folder gets an explanatory error.
- Hardware inventory needs Windows PowerShell and CIM access. Some firmware values are placeholders or missing; some queries, such as `Win32_Tpm`, may be denied without elevation.
- The UI was visually reviewed at 100% scaling on a 1280x860 window. Scaling code exists for higher DPI values, but those were not visually checked.
- The executable is unsigned and has no installer or auto-update.
- vTPM provisioning is tailored to Hyper-V. Other virtualisation products are not implemented; the `TpmConfig.backend` field exists so a future provider can be added.
- Cleaner cleanup rules are conservative. Robrun support covers `Robrun`, `Rob Run`, `ROB RUN` and `ROBRUN` folders, matching uninstall entries and Unity logs under `LocalLow\Kefir\ROB RUN` (verified read-only on one Steam install). Only logs there are targeted; settings, saves, `Media`, `Sentry` and game install files stay protected. Real Rust/Robrun installations were not cleaned during QA.
- Revo Uninstaller is not installed on the development machine. No side-by-side performance or manual-interaction comparison was measured, so no claim is made.
- Cleaner backups are not encrypted and are kept until the user removes old `cleaner\transactions` folders.

## Documentation map

- [README.md](README.md) - this guide.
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
