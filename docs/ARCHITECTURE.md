# Architecture

Version 1.8.0, 2026-12-30. This document describes the current design, not a future plan. Read it before changing data models, session behaviour or export output.

Version 1.7.0 scope correction (unchanged): the "environment"/session is an app session for simulated profiles only. No VM or isolated OS exists. The identity profiles are simulated data records; they are not virtualised hardware identity visible to games or Windows. The Cleaner file engine was independently verified with `scripts/verify_lifecycles.py` (see `docs/LIFECYCLE_VERIFICATION.md`). The UI labels the Identity Sandbox as simulation only and uses "app session" wording.

Version 1.7.0 adds the reference-faithful visual redesign. `ui/app.py` now builds a compact 1160x740 (minimum 1040x680) borderless window with a custom draggable title bar (brand mark, title/subtitle, minimize, close), Windows taskbar/Alt+Tab presence via `WS_EX_APPWINDOW`, and a footer showing real status, Profiles/Backups/Settings links and the version pill. `FlowMixin` in `ui/flow.py` builds the primary pages `home`, `game`, `identity`, `progress`, `result`, `profiles`, `backups` and `settings`, plus the persistent-risk modal; the management pages and legacy detail pages show a minimal Games/Profiles/Backups/Settings sidebar. `ui/widgets.py` supplies `RoundedCard` (canvas-painted charcoal panel with thin border and slightly rounded corners plus an embedded body frame). `ui/icons.py` draws minimalist canvas line icons at runtime. All of these use only Tk and the standard library.

Primary flow: game card -> game function screen (Cleaner / Identity Sandbox cards, independent) -> identity profile choice -> persistent warning when needed -> progress -> result. Background jobs use worker threads that put `stage`/`progress`/`done`/`error`/`cancelled` messages on a queue; the main thread polls with `after` and never blocks. Cleaner progress is indeterminate during scanning and determinate only from `CleanerService.clean` progress callbacks (`done/total`); identity operations are indeterminate. Progress stages are real worker step markers (Cleaner: scanning, free-space check, backup/removal; identity: identifier generation, save, result preparation). Results, backup rows and profile rows come from service data; backup restore/delete call the existing backend and refresh views. On Windows taskbar restore, the frameless style is re-applied after the window returns to normal state.

Bundled artwork (1.8.0) lives in `ui/assets/<game>/{card,banner,logo}@{1x,1.25x,1.5x,1.75x,2x}.png` for game ids `robrun` and `rust` (30 PNG files, logical sizes 330x74 / 1100x220 / 92x22). `FlowMixin._art_image()` picks the nearest scale variant from the current display scale (`self._scale`), caches `PhotoImage` objects by `(game_id, kind, tag)` and falls back to `@1x.png`. Artwork is bundled by `HWIdentitySandbox.spec`; no runtime URLs or Pillow calls exist. The files are produced deterministically by `scripts/generate_artwork.py` (development-only Pillow) from original procedural scenes and the local public-domain Wikimedia Rust logo source `scripts/artwork_sources/rust_logo.png`. ROB RUN uses an original desert scene and white italic split `ROB RUN` wordmark; Rust uses an original misty outpost scene with the Rust mark. Official Kefir/Facepunch art is not redistributed. Compact logos are used in identity/progress/result headers and cleaner backup rows; profile rows keep the app layers icon. Pillow is not imported at runtime.

Version 1.6.0 introduced the game-first interface; detailed pages from earlier versions remain under Settings > Advanced tools.

## 1. Goals and non-goals

Goals:

- Show real hardware identifiers on Windows in read-only mode.
- Generate random simulated hardware profiles that are clearly separated from physical data.
- Keep temporary profiles inside a test environment session; they expire when the session ends.
- Save durable profiles, edit their name and vTPM plan, export bundles, reset the workspace.
- Check compatibility of the host and the selected profile.
- Describe a virtual TPM plan through Hyper-V and export a reviewed, user-run provisioning script.
- Be testable without changing the host: mock providers, temporary data folders, read-only registry/CIM access.
- Produce a standalone Windows GUI executable.

Non-goals / prohibited changes:

- No writes to firmware, SMBIOS, ACPI, SPI, disk firmware, boot configuration or physical TPM.
- No drivers, filter drivers, WMI provider replacement, kernel patching or DLL injection.
- No host-wide identifier spoofing. Other programs cannot read simulated values from this app.
- No bypass of security controls, licensing, activation, anti-cheat or monitoring software.
- No automatic execution of network, VM or certificate changes. An exported script runs only when the user starts it.
- No telemetry, network calls or third-party runtime services.

## 2. Technology choice

- **Language**: Python 3.12+ (3.12 used for the release build; junction checks use `os.path.isjunction` / `DirEntry.is_junction`). Standard library only at runtime.
- **GUI**: Tkinter / ttk. It ships with python.org Windows builds, has no extra runtime dependency, and is supported by PyInstaller's one-file build.
- **System reads**: Windows PowerShell 5.1 with `Get-CimInstance`, `Get-Service`, `Get-ItemProperty` and .NET principal checks. Scripts are passed with `-EncodedCommand` and print one compressed JSON object.
- **Storage**: UTF-8 JSON files with atomic replace.
- **Packaging**: PyInstaller 6.22.3, one file, windowed, with a Windows version resource.

Why not .NET/WPF or WinUI? The development machine had .NET runtimes but no .NET SDK, while Python 3.12 and Tk were present. A pure-standard-library Tkinter app keeps the build small and avoids adding a runtime framework. Why not a Rust/C++ native UI? No Rust, C++ or MSBuild toolchain was present. These are trade-offs, not permanent restrictions.

## 3. Module map

| File | Responsibility | Notes |
|---|---|---|
| `src/hw_identity_sandbox/__init__.py` | App name, slug, version | `APP_NAME`, `APP_SLUG`, `__version__`. |
| `errors.py` | Expected user-facing exception types | `SandboxError` base; `ProfileFormatError`, `StorageError`, `EnvironmentStateError`, `ValidationError`, `ProviderError`, `ExportError`. |
| `models.py` | Profile, TPM config, lifetime enum, validation | Immutable dataclasses. All validation rules live here. |
| `generator.py` | Random profile creation | Rejects physical collisions and internal duplicates. Injectable RNG for tests. |
| `powershell.py` | Read-only PowerShell bridge | `CommandRunner` protocol; `SubprocessRunner`; `run_powershell_json`. |
| `inventory.py` | Physical hardware data | `INVENTORY_SCRIPT`, `normalize_inventory_payload`, `WindowsInventoryProvider`, `MockInventoryProvider`, `PhysicalSnapshot`, `PhysicalRow`. |
| `capabilities.py` | Host compatibility facts | `CAPABILITY_SCRIPT`, `HostCapabilities`, `WindowsCapabilityProvider`, `MockCapabilityProvider`. |
| `compatibility.py` | Check report | `CheckResult`, `build_compatibility_report`, `summarize_checks`, `overall_status`. |
| `provisioning.py` | Export bundle contents | Manifest, PowerShell template, README; `export_bundle` writes files only. |
| `settings.py` | Local settings | `BackupPolicy`, `AppSettings` (including `encrypt_backups`), `load_settings`, `save_settings`. Defaults apply when the file is missing; invalid fields warn. |
| `backup_crypto.py` | Optional backup encryption | Windows DPAPI `CryptProtectData`/`CryptUnprotectData` via `ctypes` (`HWIS-ENC1`), plus portable passphrase encryption (`HWIS-ENC2`: scrypt N=32768 r=8 p=1 + AES-256-GCM via `cryptography==51.0.1`, authenticated JSON header, 16-byte salt, 12-byte nonce). Lazy imports; availability checks, in-memory self-test and clear errors. |
| `isolation.py` | Fixture boundary | `compute_isolation_root`, `is_within_boundary`, `is_boundary_root`, `is_under_system_temp`, `IsolationError`. Requires one narrow boundary inside the system temp folder; rejects non-temp, broad or mixed fixture roots before the store is created. |
| `store.py` | Persistence, backups and lock | `ProfileStore`, `ProfileBackupRecord`, `BackupIntegrityReport`, `SessionState`, `InstanceLock`, atomic text/bytes write helpers. Encrypted saved-profile backups, checksums, pruning, verification and selected restore live here. |
| `diagnostics.py` | Logging | Per-service logger, rotating file handler, memory handler, close helper. |
| `service.py` | Application state machine | `SandboxService`. The only place that mutates environment/profile state. |
| `cli.py` | Argument parsing and entry | GUI by default; `--diagnostics`/`--report-out` headless; `--mock-inventory`; `--mock-cleaner` (isolated synthetic Cleaner fixture inside a temp data folder). |
| `__main__.py` | `python -m hw_identity_sandbox` entry | Uses relative import, which is fine for `-m`. |
| `ui/app.py` | Tkinter window, chrome and legacy pages | Thin over `SandboxService`. Custom title bar, footer, page switching (`_show_page`), taskbar style, dialogs. No business rules beyond confirmations and dialogs. |
| `ui/flow.py` | Redesigned primary flow and management pages | `FlowMixin`: home, game, identity, progress, result, profiles, backups, settings, persistent warning; real backend callbacks and stage tracking. |
| `ui/widgets.py` | Reusable rounded panel widget | `RoundedCard` painted on a Canvas with an embedded body frame. |
| `ui/icons.py` | Canvas line icons | Minimal purple/muted icons drawn without image dependencies. |
| `ui/theme.py` | Palette and font names | Single source for UI colours. |
| `packaging/launcher.py` | PyInstaller entry | Absolute import: PyInstaller executes its entry as a top-level module. |
| `packaging/version_info.txt` | Windows file version resource | Product and file version 1.7.0. |
| `HWIdentitySandbox.spec` | Build definition | Points at `packaging/launcher.py` with `pathex=['src']`; bundles `cryptography` with hidden imports for its exceptions, AES-GCM and scrypt modules; excludes unused standard-library modules and uses `optimize=1`. |

Dependency direction:

```text
ui/app.py ──▶ service.py ──▶ store.py, generator.py, models.py,
                             inventory.py, capabilities.py,
                             compatibility.py, provisioning.py, diagnostics.py
cli.py    ──▶ service.py (headless) or ui/app.py (GUI)
```

`models.py` and `errors.py` have no project dependencies. Provider and store modules do not import the service or UI. Avoid circular imports.

## 4. Data model

### HardwareProfile

Immutable dataclass (`models.py`):

| Field | Type | Rule |
|---|---|---|
| `schema_version` | int | Must be `1`. |
| `profile_id` | str | UUID; lower-case from generator. Used as saved filename. |
| `name` | str | Trimmed, internal whitespace collapsed, 1-64 characters, no control characters. |
| `lifetime` | `Lifetime` | `temporary` or `saved`. |
| `created_at`, `updated_at` | str | UTC ISO-8601 with `Z`. |
| `board_serial` | str | `SIM-MB-` + 12 upper-case hex digits. |
| `smbios_uuid` | str | RFC 4122-shaped UUID; upper-case from generator. |
| `storage_serials` | tuple[str, ...] | 1-8 values, each `SIM-DISK-` + 12 upper-case hex digits. Generator makes 2. |
| `mac_addresses` | tuple[str, ...] | 1-8 values, `AA:BB:...` upper-case. Locally administered bit set, multicast bit clear. Generator makes 2. |
| `machine_id` | str | UUID text; lower-case version 4 from generator. |
| `computer_name` | str | `SIM-PC-` + 4 upper-case hex digits. |
| `tpm` | `TpmConfig` | `enabled` bool, `backend="hyper-v"`, `version="2.0"`, `key_protector="certificate"`. |

`simulated_values(profile)` returns the display order used by the UI, compatibility checks and tests: motherboard serial, SMBIOS UUID, storage serials, MAC addresses, machine ID, computer name.

`normalize_identifier` removes non-alphanumeric characters and upper-cases text for equality checks only. MAC normalization also inserts colons.

`HardwareProfile.to_dict()` shape:

```json
{
  "schema_version": 1,
  "profile_id": "uuid",
  "name": "Test profile 1508",
  "lifetime": "temporary",
  "created_at": "2026-12-29T19:11:25Z",
  "updated_at": "2026-12-29T19:11:25Z",
  "simulated": {
    "board_serial": "SIM-MB-...",
    "smbios_uuid": "...",
    "storage_serials": ["SIM-DISK-...", "SIM-DISK-..."],
    "mac_addresses": ["02:...", "02:..."],
    "machine_id": "...",
    "computer_name": "SIM-PC-...."
  },
  "tpm": {"enabled": true, "backend": "hyper-v", "version": "2.0", "key_protector": "certificate"}
}
```

`from_dict` checks schema version, required fields and types. With `strict=True` (default) it also runs `validate_profile` and raises `ProfileFormatError` on any error. `strict=False` is only for tests that need an invalid in-memory object.

### Format choices

- Prefixes `SIM-MB-`, `SIM-DISK-`, `SIM-PC-` make simulated serials and computer names obvious in test reports. UUIDs and machine IDs keep standard UUID syntax because test code often parses them as UUIDs. The UI cards, badges and export notices carry the physical/simulated distinction.
- MAC addresses are locally administered and unicast so they do not collide with real vendor assignments and are valid for Hyper-V static MAC configuration.
- TPM is described, not applied. Only `hyper-v` backend is valid today. Unknown backends fail validation, which keeps the compatibility and export logic honest.

## 5. Storage and session lifecycle

### Folder layout

Under the data directory (default `%LOCALAPPDATA%\HWIdentitySandbox`):

```text
settings.json                  Optional settings: shared backup policy and custom game paths
profiles/<profile-uuid>.json   Durable saved profiles, one file each
profile-backups/<backup-id>.json Checksummed backups of saved profiles before edits, deletion and restores
session/session.json           Active environment session and temporary profiles
cleaner/transactions/          Cleaner backup transactions and manifests
logs/app.log                   Rotating log, 1,000,000 bytes x 3 backups
.instance.lock                 Advisory lock held while a service instance is active
```

Writes use `atomic_write_text` / `atomic_write_json`: write to a temporary file in the same folder, `flush`, `os.fsync`, then `os.replace`. Failures raise `StorageError`. No direct write ever targets a saved profile or session file in place.

### Settings

`settings.py` reads and writes `<data_dir>/settings.json` atomically. The schema is version 1:

```json
{
  "schema_version": 1,
  "backups": {"max_age_days": 30.0, "max_backups": 100, "max_total_mb": 200.0},
  "custom_game_paths": {"rust": [], "robrun": []}
}
```

- A missing file means defaults. Invalid fields or a bad schema fall back to defaults and return warnings; the Cleaner and diagnostics show those warnings.
- `BackupPolicy` is shared by saved-profile backups and Cleaner backups. Zero disables one limit. The newest backup is always kept. `max_total_bytes` is `max_total_mb * 1024 * 1024`.
- Custom game paths must be absolute. Relative paths, blank strings and duplicates (case-folded) are ignored or de-duplicated with a warning. Integer fields reject fractional values instead of truncating. Custom Rust paths are used only when the folder contains `RustClient.exe` or `RustClient_Data`; custom Robrun paths need a Robrun executable or `_Data` folder and contribute to detection only.
- `SandboxService.update_backup_policy(...)` validates, writes settings, updates the in-memory policy and prunes profile backups. It then calls `CleanerService.prune_backups(policy)` after releasing the service lock if a cleaner is attached, so both backup sets obey the new limits. `SandboxService.prune_profile_backups()` does the same. `save_settings` imports `atomic_write_json` lazily to avoid a cycle.

### Saved-profile backups

`ProfileStore.backup_saved(profile_id, reason=..., prune=True)` copies the current saved profile into `profile-backups/<timestamp>-<random>.json` before an edit, delete or restore. The timestamp uses microseconds plus a random 8-hex suffix. The wrapper stores `schema_version: 1`, `backup_id`, `created_at`, `reason` (`edit`, `delete` or `restore`), `profile_id`, `profile_sha256` (SHA-256 of the canonical profile data) and the full saved `HardwareProfile` under `profile`. Writes use `atomic_write_json`. After writing, `prune_profile_backups()` applies the current policy unless `prune=False`.

- `SandboxService.save_current` backs up the on-disk saved profile with reason `edit` before it overwrites it. A backup failure raises `StorageError` and leaves the library file unchanged.
- `SandboxService.delete_saved` backs up with reason `delete` before it removes the profile. A backup failure aborts the delete.
- `restore_profile_backup(backup_id=None)` chooses the newest readable backup, or a selected ID. It verifies `profile_sha256` when present; a mismatch rejects the restore. Legacy 1.2.0 backups without a checksum are readable and reported as `verified=False` ("Legacy"). If that profile exists now, it backs up the current version with reason `restore` and `prune=False` first, so a tight limit cannot remove the selected backup before write. It then writes the restored profile atomically, removes the used backup only after the write succeeds, and prunes.
- `list_profile_backups()` validates wrappers, skips malformed files with a warning, and never quarantines or deletes malformed files. `ProfileBackupRecord` carries `size_bytes` and `verified`. Records sort newest first by `created_at`, then `backup_id`.
- `verify_profile_backups()` returns `BackupIntegrityReport(verified, legacy, failed, total_bytes, issues)` without changing files. `delete_profile_backup(id)` permanently removes one readable backup. `prune_profile_backups()` removes backups older than `max_age_days`, beyond `max_backups`, or above `max_total_mb`, always keeping the newest readable backup.
- `SandboxService.restore_profile_backup` reloads the saved list and, if the workspace holds that same saved profile, replaces the workspace profile with the restored version and clears the dirty flag.
- Backups live in their own folder, so `profiles/*.json` listing and Cleaner sandbox rules do not treat them as saved profiles or leftovers. Backup files are not encrypted.

### Instance lock

`InstanceLock` opens `.instance.lock` and takes a non-blocking byte lock (`msvcrt.locking` on Windows, `fcntl.flock` elsewhere). A second service pointed at the same folder fails `start()` with `StorageError("Another Hardware Identity Sandbox instance is already using this data directory.")`. The lock is held across `shutdown_environment()` so the app remains the owner while it is open, and is released only by `close()` or process exit.

### Session state

`SessionState` contains:

```json
{
  "schema_version": 1,
  "session_id": "uuid",
  "started_at": "UTC ISO-8601",
  "temporary_profiles": [HardwareProfile, ...]
}
```

`ProfileStore.open_session()`:

1. Reads any existing `session.json`.
2. Counts its temporary profiles; a corrupt file is quarantined and counted as 0 with a warning.
3. Writes a fresh session with a new UUID and no temporary profiles.

Therefore any previous run's temporary state expires on every start, restart, or stale-session recovery. `close_session()` reads the count, deletes `session.json`, and returns the count. The app keeps at most one temporary draft in the workspace, though the store can represent more.

### Service state machine

State in `SandboxService`:

- `_started`: service lock and logger are open.
- `environment_active`: test environment running.
- `session`: in-memory copy of `session/session.json`.
- `current_profile`: profile shown in the workspace or `None`.
- `current_dirty`: true only when a **saved** profile has unsaved name/vTPM edits.
- `saved_profiles`: cached list from `profiles/*.json`, newest updated first.
- `inventory`, `capabilities`: last read-only snapshots.
- `_logging_closed`: `close()` is one-way.

Transitions:

| Action | Preconditions | Effect |
|---|---|---|
| `start()` | not already started/closed | Acquire instance lock; open fresh session; expire stale temps; load saved profiles; set active. |
| `restart_environment()` | started | Open fresh session; clear current profile and dirty flag; expire temps; reload saved. |
| `shutdown_environment()` | started, active | Delete session file; clear current/dirty; active=false; keep saved profiles and the instance lock. |
| `start_environment()` | started, stopped | Same as a fresh session start; active=true. |
| `close()` | any | If active, shut down the environment; release instance lock; close logger handlers. Idempotent. |
| `generate_profile()` | active | Remove previous temporary draft (if current), generate with physical values forbidden, save temp, set current, lifetime temporary. |
| `rename_current(name)` | active + current | Validate and clean name. Temporary: update temp file and memory. Saved: update memory only, set dirty. |
| `set_tpm_enabled(bool)` | active + current | Same persistence rules as rename. |
| `save_current()` | active + current + (temp or dirty) | Temporary: validate, write saved file, remove temp, set lifetime saved and dirty false. Saved: validate, overwrite own file, dirty false. Reload saved list. |
| `reset_current()` | active | Temporary: remove from session, clear workspace. Saved: clear workspace only; library copy stays. |
| `load_saved(id)` | active | Discard current temporary draft; load saved profile into workspace; dirty false. Unsaved edits to a prior saved profile are discarded (the UI confirms first). |
| `delete_saved(id)` | started | Remove library file; clear workspace if it held that saved profile. |
| `export_bundle(target, id=None)` | started; id or current | Build bundle from current or saved profile. Writes files only. |

### In-memory session synchronization

`ProfileStore.save_temporary` returns the updated `SessionState`. After `remove_temporary`, the service calls `_reload_session_locked()` (which calls `ProfileStore.load_session()`). If another temporary-store operation is added, it must update `service.session` the same way; stale in-memory counts were a real bug caught by tests.

### Corrupt data policy

- Saved profile JSON that cannot be parsed or fails validation is renamed to `<name>.corrupt-<UTC stamp>-<nanoseconds>` and skipped. A warning is logged. The app does not delete it.
- A corrupt `session.json` is quarantined the same way and a fresh session starts.
- Write errors raise `StorageError`; the UI shows a dialog and logs a warning.
- Saving a temporary profile writes the durable file first, then removes the temporary copy. If temp removal fails, the service attempts to delete the just-written durable file and re-raises, so the library does not silently show a half-migrated profile.

## 6. Read-only providers

### Inventory

`INVENTORY_SCRIPT` runs once per refresh through `powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand <base64 UTF-16LE>`. Console output encoding is forced to UTF-8. Each CIM class query is wrapped in `try/catch` and errors are collected without aborting the rest.

Classes and sources:

| Row key | Source | Notes |
|---|---|---|
| `board_serial` | `Win32_BaseBoard.SerialNumber` | First usable record; placeholders treated as unavailable. |
| `smbios_uuid` | `Win32_ComputerSystemProduct.UUID` | Braces stripped, parsed as UUID, upper-cased. All-zero and all-F UUIDs are placeholders. |
| `bios_serial` | `Win32_BIOS.SerialNumber` | Informational extra. |
| `storage_N` | `Win32_DiskDrive.SerialNumber` | Label is `Storage N`; source footer includes index and model. Placeholder serial rows are shown as "Not available". |
| `mac_N` | `Win32_NetworkAdapter.MACAddress` | Prefer adapters with `PhysicalAdapter=true` if any; otherwise all with a MAC. Deduplicated by normalized MAC. Source includes connection name/adapter name. |
| `machine_id` | Registry `HKLM\SOFTWARE\Microsoft\Cryptography\MachineGuid` | Read with `Get-ItemProperty`. |
| `computer_name` | `Win32_ComputerSystem.Name` | |
| `physical_tpm` | `Win32_Tpm`, namespace `root/cimv2/Security/MicrosoftTpm` | Read-only summary ("Present \| enabled \| spec 2.0"). Access denied without elevation is common and marks health partial. |

Normalization in `normalize_inventory_payload`:

- Trim, collapse whitespace, remove control characters, cap at 256 characters.
- Treat common vendor placeholders as unavailable: empty, "To be filled by O.E.M.", "Default string", all-zero values, all-zero UUIDs, all-F UUID, and similar.
- Health: `error` when no identifier rows are available (or provider failed), `partial` when some rows are unavailable or provider errors exist, otherwise `ok`.
- `PhysicalSnapshot.usable_values` is used to forbid generated collisions. It excludes unavailable rows.

`WindowsInventoryProvider.collect()` never raises for provider failures. It returns an `unavailable_snapshot(message)` with `health="error"`. `SandboxService.refresh_inventory` runs the provider outside the state lock, then stores the snapshot.

### Capabilities

`CAPABILITY_SCRIPT` reads:

- Administrator role via `WindowsPrincipal` (for information only).
- 64-bit OS via `[Environment]::Is64BitOperatingSystem`.
- OS caption/version/build/architecture from `Win32_OperatingSystem`.
- `EditionID` from `HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion`.
- `vmms` service state (`NotInstalled` if `Get-Service` fails; otherwise `Running`/`Stopped`/etc.).
- Required PowerShell cmdlets missing from `Get-Command` (10 total): `Get-VM`, `New-VM`, `Get-VMSwitch`, `New-VMSwitch`, `Add-VMNetworkAdapter`, `Get-VMNetworkAdapter`, `Set-VMNetworkAdapter`, `Set-VMKeyProtector`, `Enable-VMTPM` and `New-SelfSignedCertificate` (all read-only lookups).
- `HypervisorPresent` from `Win32_ComputerSystem`.
- `VirtualizationFirmwareEnabled` and `SecondLevelAddressTranslationExtensions` from `Win32_Processor`.

`edition_supports_hyperv` maps known edition IDs: Pro/Pro for Workstations/Enterprise/Education/Server variants → true; Home/Core variants and IoT Core → false; unknown → `None`. `hyperv_installed` is true for installed service states, including `Stopped`. `windows_build_supported` is true for build 10240 (Windows 10) or newer; unknown builds are not rejected. `cpu_virtualization_ready` is true when a hypervisor is already present; otherwise it is false only when firmware virtualization or SLAT is explicitly `False` (unknown is not rejected). This avoids a false negative when `Win32_Processor.VirtualizationFirmwareEnabled` reports `False` on a healthy Hyper-V host. `vtpm_host_ready` requires Windows, PowerShell, a supported build, a supporting edition, `hyperv_service == "Running"`, all 10 cmdlets (`hyperv_cmdlets_missing == ()`) and `cpu_virtualization_ready`. A `None` cmdlet list means cmdlets were not checked and is not ready. It does not require elevation, because the app itself never runs Hyper-V changes.

`vtpm_readiness_reason(host)` is the single plain-language reason used by compatibility checks, the UI callout and diagnostics. It names the failing prerequisite: not Windows, PowerShell unavailable, build older than Windows 10, Home edition (which has no supported Hyper-V alternative), Hyper-V not installed, service not running, cmdlets unchecked or missing, CPU virtualization disabled in firmware, or SLAT unavailable.

Provider failure returns `fallback_capabilities(message)` with `powershell_available=False`; the Compatibility page then shows a failure for PowerShell and an informational pending message.

### PowerShell failure handling

`run_powershell_json` maps `FileNotFoundError`, timeout, other `OSError`, non-zero exit, empty output, invalid JSON and non-object JSON to `ProviderError` with a friendly message. Raw stderr is not put in user-facing messages. Scripts are read-only by construction; do not add `Set-*`, `New-*`, `Remove-*`, registry writes or service changes to these two scripts.

## 7. Compatibility logic

`build_compatibility_report(host, inventory, profile)` returns `CheckResult(check_id, area, title, status, detail)`.

Host checks:

- `host_os`: FAIL if not Windows; PASS otherwise.
- `host_powershell`: PASS if the capability script parsed; FAIL if unavailable.
- `host_hyperv`: WARN if the Windows build is older than Windows 10, CPU virtualization/SLAT is explicitly unavailable, the edition cannot include Hyper-V, Hyper-V is absent, status is unknown, the `vmms` service is installed but not running, required cmdlets are missing, or cmdlet status was not checked; PASS only when the service is running, all 10 required cmdlets are available and build/CPU checks pass.
- `host_admin`: INFO; the app never needs admin rights; exported scripts do.

Profile checks (or one INFO `profile_none` if no profile):

- `profile_format`: FAIL when `validate_profile` returns errors; PASS otherwise (covers format, uniqueness, TPM config and name).
- `profile_distinct`: compares every simulated value with every available physical row using normalized text. FAIL on collision. INFO if no physical data is available. PASS otherwise, with a note when some physical rows were unavailable.
- `profile_tpm`: INFO when disabled; WARN when enabled but host is not vTPM-ready, with the short `vtpm_readiness_reason` detail; PASS when enabled, valid and host is ready. Invalid TPM config also triggers profile format failure.
- `isolation_scope`: INFO reminder of what export does and does not apply.

Overall summary: FAIL if any FAIL; else WARN if any WARN; else PASS. The UI shows the count for each status.

## 8. Export bundle and provisioning script

`provisioning.export_bundle(profile, target_dir)` validates the profile, creates the folder, and atomically writes:

- `profile.json`: manifest with bundle type `hwis.profile-bundle`, schema 1, exporter name/version, export time, scope notice, provisioning summary (applied MACs, vTPM config, generation 2, internal switch) and `profile`.
- `provision-hyperv.ps1`: generated from `_PROVISION_TEMPLATE` with simple marker replacement (`@@VM_NAME@@`, `@@MAC_ARRAY@@`, `@@TPM_ENABLED@@`, `@@PROFILE_ID@@`, `@@PROFILE_NAME@@`, `@@GENERATED_AT@@`). Marker replacement avoids f-string brace problems in PowerShell code.
- `README.txt`: short scope and run guide.

The script is ASCII-only. Profile name in comments is sanitized: newlines to spaces, comment delimiters broken, non-ASCII replaced. No shell interpolation is used for generated values; MAC addresses and profile ID come from validated fixed formats.

See [HYPERV_VTPM.md](HYPERV_VTPM.md) for the exact commands and assumptions.

## 9. Diagnostics and privacy

- `configure_logging(log_dir)` creates a **dedicated** logger named `hw_identity_sandbox.<random hex>` with a rotating UTF-8 file handler and a 300-line memory handler. Tests can run more than one service without handlers interfering.
- `close_logging` removes and closes handlers and removes the logger from the logging manager. This matters on Windows: an open `app.log` blocks deletion of temporary test folders and locks files.
- Log lines include counts, states, session short IDs, profile names and profile ID prefixes. They never include raw physical values or simulated identifier values.
- `diagnostics_report()` also omits raw physical and simulated identifiers. It includes data folder and log path, environment state, inventory health and row counts, provider error text, host capability facts, compatibility summary and notes.
- Provider error text may include localized Windows/CIM messages. It does not include the identifier values themselves.
- User-facing errors: `SandboxService` raises `SandboxError` subclasses; the UI catches them, logs warnings, and shows `messagebox.showerror`. Unexpected UI callback errors go to `_handle_callback_exception`, which logs the traceback to the file only and shows a short dialog. The Diagnostics page never displays tracebacks.

## 10. UI structure

`ui/app.py` has one `SandboxApp(tk.Tk)` window:

- Dark sidebar: brand, four navigation rows, environment status card with session short ID, expiry hint, and Start / Restart / Shut down buttons.
- Pages are frames in a grid in the content area; `_show_page` raises the selected one and re-renders its data.
- Workspace: two cards with accent stripes (teal physical, amber simulated), Treeview tables, profile name Entry, TPM Checkbutton, lifetime label, action bar and toast line. An empty-state overlay uses `place` over the simulated tree.
- Saved profiles: Treeview library on the left, read-only Text details with scrollbar on the right, Load / Export / Restore last backup / Backups... / Delete buttons. The count label shows the number of saved profiles and backups. Restore is enabled when a readable backup exists.
- Backups manager (`_open_backup_manager`): a separate 900x660 dialog with a Treeview of all saved-profile backups (name, created, reason, size, integrity), Restore selected / Delete selected / Verify all / Close, retention fields (max age days, max count, max total MB), Save limits, **Encrypt new backups with Windows DPAPI** checkbox (disabled with an explanation when DPAPI is unavailable), Remove expired now, and a status line. Verification and policy changes show their results in the status line; selected actions require a selected row.
- Cleaner page adds **Backups...** (`_open_cleaner_backups`, 980x690, min 820x600) with columns Created, Game/option, Files, Content, Stored, Integrity and Encrypted, a detail text area with original locations and storage use, and worker-backed Restore selected / Delete selected / Verify all actions. **Folders...** (`_open_custom_paths`, 800x540, min 680x460) adds/removes custom Rust/Robrun folders through the system folder picker after marker validation. **Cancel scan** stops a read-only scan; cleanup/restore keep transactional rollback and are not cancelled mid-file.
- Compatibility: summary strip, vTPM callout with state badge, checks Treeview and full-detail footer.
- Diagnostics: two read-only Text widgets with scrollbars (report and recent activity), Refresh and Save report buttons.
- Sizing uses a DPI scale `_SCALE = winfo_fpixels("1i") / 96`. `S(px)` scales pixel dimensions; fonts use point sizes. Windows DPI awareness is set to system-aware before Tk starts.
- Tk/ttk styling uses the `clam` theme as a base with custom `Hwis.Treeview`, heading and scrollbar styles in `ui/theme.py`.
- The UI is thin. Business rules are tested through `SandboxService`; UI tests cover rendering, generation, save, load, reset, TPM toggle, environment stop/start, delete, restore saved-profile backup and close with mocked dialogs.
- `run_gui` starts the service before creating the window, shows an error dialog for startup failures, closes the service if window creation fails, and always closes it after the main loop exits.

### Threading

- `_system_refresh_async` sets `_system_worker_running`, re-renders, and starts a daemon thread that calls `service.refresh_inventory()` then `service.refresh_capabilities()`. Slow PowerShell calls happen off the UI thread and outside the service state lock.
- Completion posts `_system_refresh_done` with `after(0, ...)`; the worker ignores Tk errors if the window closed meanwhile.
- The GUI disables the refresh buttons while checks run. The initial refresh is scheduled 120 ms after startup and stored as `_initial_refresh_id` so the UI smoke test can cancel it.
- Cleaner scan/clean/restore/delete/verify use `_start_cleaner_job`: a daemon worker writes progress and result tuples into a `queue.Queue`; the UI polls it with `after(50, poll)`. A worker never calls Tk. The queue is started before cosmetic progress/render updates, and handler exceptions are logged so a failed update cannot leave `_cleaner_busy` stuck. Tk objects must be collected on the main thread; collecting `tkinter.Variable` objects in a worker thread runs a Tcl call from that thread and blocks. Scan cancellation uses a `threading.Event` checked in the scan loops; `CleanerCancelled` is a safe exception before any change.
- All other service calls happen on the UI thread. `SandboxService` methods use a re-entrant lock; `compatibility_checks()` can be called safely from the UI.

### Confirmations

- Closing the app asks only when a temporary profile or unsaved saved-profile edits would be lost.
- Restart / Shut down ask only when temporary profiles or unsaved edits would be lost.
- Generate replaces a dirty saved-profile draft only after confirmation; a previous temporary draft is expected to be replaced by Generate.
- Load, Reset, Delete and restoring over unsaved workspace edits confirm where data would be discarded. Delete says a backup is saved first. Restore over a dirty saved profile warns that workspace edits will be replaced.

## 11. Error handling summary

| Situation | Behaviour |
|---|---|
| PowerShell missing | Inventory snapshot health error, all rows "Not available"; compatibility FAIL for PowerShell queries. App continues. |
| CIM class query fails | Partial inventory; failed rows unavailable; error count in footer and Diagnostics. |
| `Win32_Tpm` access denied | Physical TPM row "Not available"; health partial; app and sandbox work. |
| Corrupt profile or session file | Rename to `.corrupt-<stamp>`, log warning, skip file; never overwrite. |
| Disk full / permission failure on save | `StorageError`, dialog, no partial durable file (atomic temp + replace). |
| Profile backup write failure before edit save or delete | `StorageError`, dialog, library file unchanged. |
| Temp removal fails after durable save | Attempt rollback of durable file, then re-raise. |
| Invalid profile name | `ValidationError`, dialog, entry restored on re-render. |
| Stopped environment | Generate/Save/Reset/Load disabled; service raises `EnvironmentStateError` if called anyway. |
| Second instance on same data folder | `StorageError` at start; first instance is unchanged. |
| Export target is a file or unwritable | `ExportError` / `StorageError`, dialog; no VM or PowerShell command is run. |
| Unexpected UI exception | Callback exception handler logs traceback to file and shows short dialog. |

## 12. Extension points and how to change things safely

- **New identifier**: add field to `HardwareProfile`, generator, `simulated_values`, validation, UI (automatic via `simulated_values`), compatibility distinctness (automatic), manifest (automatic via `to_dict`), tests and docs. Bump `SCHEMA_VERSION` only with a migration or explicit rejection policy; currently old schemas are rejected.
- **New provider/backend**: `InventoryProvider` and `CapabilityProvider` are structural protocols; inject fakes into `SandboxService`. For TPM, relax `validate_profile` and extend `provisioning` only when a real, safe backend exists. Update compatibility readiness and docs. Do not silently treat unsupported backends as ready.
- **New export artifact**: add to `export_bundle`; keep export file-only. If a script is added, parse-check it in tests and never execute it from the app.
- **New UI page**: add a frame in `self.pages`, a nav row in `_build_sidebar`, and render logic. Keep service as the state owner.
- **Persistence change**: keep atomic writes; keep temp state under `session/` so it expires; add corrupt-file tests.

## 13. Packaging notes

- The PyInstaller entry must be an absolute-import script (`packaging/launcher.py`). Using `src/hw_identity_sandbox/__main__.py` directly fails at runtime with "attempted relative import with no known parent package".
- Tkinter and tcl/tk data are bundled by PyInstaller's standard hooks. Runtime data (PowerShell scripts) is embedded in Python source, so no `datas` entries are needed.
- `console=False` gives a windowed app; `--diagnostics` output is invisible in this mode, so use `--report-out`.
- The executable is one file with an embedded Python 3.12 runtime and package; expect roughly 10-11 MB.
- `scripts/build.ps1` builds from any working directory by resolving the project root from `$PSScriptRoot`; `HWIdentitySandbox.spec` uses paths relative to the project root, and the build script sets that directory.

## 15. Game Cleaner

`src/hw_identity_sandbox/cleaner/` adds a second state owner beside `SandboxService`:

- `detector.py`: `EnvironmentPaths` (including `local_low = %USERPROFILE%\AppData\LocalLow`), read-only `WindowsRegistryReader`, `detect_installations()`, `build_rules()`. Rust detection uses Steam `SteamPath` (HKCU), `HKLM\SOFTWARE\WOW6432Node\Valve\Steam\InstallPath`, `libraryfolders.vdf` in `steamapps` and `config`, uninstall entries, default folders and custom paths from `settings.json`. Robrun uses uninstall entries, known folders, LocalLow and custom paths. Rules are explicit `(root, patterns, recursive, max_depth, min_age_seconds)` entries. Folder-name variants for Robrun are de-duplicated by case-folded path. Verified non-recursive rules: `robrun_locallow_logs` under `LocalLow\Kefir\<variant>`; `rust_install_root_logs` for `output_log*.txt` in the install root; `rust_install_temp` for `*.webm,*.png,*.jpg,*.jpeg` in `<Rust install>\temp`; `rust_install_logs` for `RustClient_Data\output_log*.txt`.
- `models.py`: immutable `CleanupCandidate`, `ScanResult`, `CleanupResult`, `BackupRecord`, `RestoreResult`, labels and `format_bytes()`. `CleanerError` derives from `SandboxError`.
- `service.py`: `CleanerService`. Constructing it with a custom `env` and no `registry_reader` raises `ValueError`; fixture code must pass an empty/fake registry so real uninstall and Steam keys are never read. Custom `env` also creates an isolated instance: `compute_isolation_root` derives one narrow boundary inside the system temporary folder from the data folder's parent and all environment roots; every rule root, detected install, custom path, manifest and restore target must stay inside it. Real mode (`env=None`) requires `confirm_real_host=True` for `clean()` and refuses a backup folder under the system temp root. A `scan(cancel_event=...)` walks only rule roots with `os.scandir`, skipping symlinks/junctions, denied path segments and protected filename words, and can be cancelled safely. `clean(..., cancel_event=..., passphrase=...)`, `restore_backup(..., cancel_event=..., passphrase=...)` and `verify_backups(cancel_event=..., passphrase=...)` support cancellation and passphrase-encrypted backups; `delete_backup` is atomic. `fixture.py` (`create_mock_cleaner`, `mock_cleaner_data_dir_problem`) provides the `--mock-cleaner` synthetic Rust/Robrun environment inside `<data_dir>/fixture-env`. Each file is statted once, relative path and size are kept together, parent link checks are cached, and totals are aggregated once. Candidates store root-relative POSIX paths, file count and size. A synthetic `sandbox_session` candidate previews active/stale temporary profiles; it is expired through `SandboxService.purge_temporary_profiles()`.
- Cleanup creates `cleaner/transactions/<timestamp>-<id>/manifest.json` (microsecond ID) with state `in_progress`, `isolation_root`, `checksum_algorithm`, `encryption` and item list before moving files. Each file gets `files/<index:05d>-<basename>` and a SHA-256 of plaintext. Unencrypted files use same-volume `os.replace` or cross-volume copy to `.part`, replace, unlink. With encryption enabled (passphrase when supplied, else DPAPI setting), plaintext is encrypted (`HWIS-ENC2` or `HWIS-ENC1`) and written atomically to `.part`/destination before the source is removed. Per-file OS errors are recorded while other files continue. A cancellation request between files rolls back files already moved and raises `CleanerCancelled`; unexpected exceptions roll back immediately; process death leaves an `in_progress` manifest for the next start/scan to roll back. Completed manifests keep only moved items with `sha256`, `encrypted`, `backup_size` and `stored_bytes`. After a completed cleanup, backups prune under the shared policy.
- Restore reads a `completed` manifest, rejects manifests outside the current isolation boundary or from another environment, re-validates roots/relative paths against current rules, and preflights the key on the first encrypted backup file before any manifest change (wrong passphrase/DPAPI failure returns one error and leaves the backup `completed`). It then writes a `state: restoring` checkpoint, stops between files when cancelled (restored files leave the backup; remaining files stay), verifies plaintext size and SHA-256 (decrypting with DPAPI or the passphrase) before writing, and refuses to overwrite any existing original path. Startup/scan recovery reconciles a leftover `restoring` manifest and removes `*.restore-part` files. Manifest backup paths remain restricted to `files/...`. Damaged/tampered/undecryptable backups are refused and kept. Conflicts remain backed up. Fully restored transactions become `restored` and their transaction folder is removed. After a full restore with no errors, `prune_backups()` applies the shared policy. Cleaner backups also prune after cleanup, on a service policy update and on **Remove expired now**; pruning/delete skip or refuse backups outside the current boundary.
- `verify_backups(cancel_event=..., passphrase=...)` reads every completed backup file once, verifies size and SHA-256 (or classifies legacy backups without checksum), reports passphrase backups without a passphrase as `locked` (not failed), and reports verified/legacy/locked/failed counts, files, bytes and first issues. A cancel stops the read-only check without changing anything. `delete_backup()` deletes one completed, in-boundary backup. Missing/non-regular backup files are errors that keep the backup; if nothing remains and errors exist, the manifest becomes `needs_attention`. Retention counts `stored_bytes` (fallback `removed_bytes` for legacy). The Cleaner backups dialog renders from the UI-thread cache while `_cleaner_busy`, avoiding a blocking `list_backups()` call. `add_custom_path()` / `remove_custom_path()` validate markers and save settings atomically. UI: Cleaner page uses `_start_cleaner_job()`. Worker threads only write to a `queue.Queue`; the Tk main thread polls the queue via `after`, so no Tk call happens from worker threads. Scan/clean/restore/delete/verify update the preview, progress bar, backup text, dialogs and Diagnostics report.
- Data: `<data dir>/cleaner/transactions/`. Saved profiles, `profile-backups/` and exported bundles are never candidates.
- Diagnostics: `SandboxApp` attaches `service.cleaner`; `SandboxService.diagnostics_report()` appends the cleaner report. `run_diagnostics` in `cli.py` also attaches a cleaner for the section.

Safety layers: fail-closed isolation boundary for every fixture cleaner (custom env + required fake registry + all roots inside one narrow boundary), explicit real-host confirmation and refusal of temp backup folders in real mode, cross-environment backup refusal, approved rule roots, pattern allow-list, deny segments/words, no symlink/junction traversal, cleanup-time revalidation of rule ID, root, pattern, deny words, depth and minimum age, restore-time validation of roots, relative paths and every parent folder (links rejected), mandatory backup-before-remove, backup paths restricted to `files/...`, no-overwrite restore, SHA-256 and size verification (plus optional DPAPI encryption), and no execution of any discovered game content. Interrupted recovery runs before a scan builds its preview. Malformed manifests are ignored with a warning; `needs_attention` backups keep warning on later scans. The 1.3.0 audit incident and its regression tests are documented in `docs/QA_REPORT.md`, `docs/CLEANER.md` and `docs/AI_HANDOVER.md`.

## 14. Related documents

- [HYPERV_VTPM.md](HYPERV_VTPM.md)
- [CLEANER.md](CLEANER.md)
- [QA_REPORT.md](QA_REPORT.md)
- [TESTING.md](TESTING.md)
- [AI_HANDOVER.md](AI_HANDOVER.md)
- [../README.md](../README.md)
