# Testing

Version 1.8.1, 2026-12-30. All automated tests use mock hardware data, mock host facts, temporary game-folder fixtures, isolated `--mock-cleaner` folders or parser-only PowerShell checks. They do not change hardware identifiers, firmware, TPM state, Windows features or real game installations.

## Version 1.8.1 results

- Full suite: **290 tests**, OK (`Ran 290 tests in 76.051s` on 2026-12-30); focused artwork/UI flow run after the final icon-wiring edit: 21 tests OK in 21.106 s. `ruff check src tests scripts --select F,E9` passes. `scripts/verify_lifecycles.py` exits 0 with unchanged Cleaner and simulated-profile storage results.
- New app-icon test in `tests/test_art_assets.py`: `src/hw_identity_sandbox/resources/app.ico` has a valid Windows ICO header, at least 5 frames, valid frame offsets/lengths, square frames and includes 16, 32, 48, 64, 128 and 256 px sizes.
- Build: `scripts/build.ps1` (PyInstaller one-file, windowed, `optimize=1`, `debug=False`, excludes, 30 artwork variants + `app.ico`) produced `dist/HWIdentitySandbox.exe` 18,377,251 bytes (17.5 MB), version resource FileVersion/ProductVersion 1.8.1, SHA-256 `2d5d574ae34c9f2b3095865b0a7db392156d8b377eba93c5c756a4018ac1a4f1`. ZIP `dist/HWIdentitySandbox-1.8.1-win64.zip` 18,095,006 bytes, SHA-256 `ce92abfdaed13e5c86b49dfab9fbc6f3913f662dac40b02443ec55f6ed2f0fd5`; `dist/SHA256SUMS.txt` passes `sha256sum -c`.
- Binary checks: PE machine `0x8664` (x64), PE32+ (magic `0x20b`), subsystem `2` (Windows GUI, no console window). Shell icon extraction returned the new purple layers icon; PyInstaller archive listing has 30 artwork entries and `hw_identity_sandbox/resources/app.ico`; live Tk window `WM_GETICON` small and large handles are non-zero after the icon wiring.
- Independent packaged test outside the project (extracted ZIP): ZIP integrity passed, contains `HWIdentitySandbox.exe` + `README.txt`, extracted exe matches local exe. `--version` returned `Hardware Identity Sandbox 1.8.1`; `--help` exit 0; headless `--mock-inventory --diagnostics --report-out` exit 0 (build mode: frozen executable). GUI launched with `--mock-inventory --mock-cleaner --data-dir <temp>`: one visible 1160x740 window, no console window; home screen showed both card artworks and `v1.8.1`; clicking ROB RUN opened the ROB RUN banner/game screen; window icon handles were set. Rust banner and screens other than home/ROB RUN game were not clicked through in the packaged 1.8.1 window; they are covered by the 1.8.0 packaged review, unit tests and source captures.
- README screenshots were recaptured from the 1.8.1 source app in mock mode with fixture data at 100% scaling (development PrintWindow driver) and viewed: all eleven main captures show the `v1.8.1` footer, and the settings card shows version 1.8.1. `docs/screenshots/before/`, `docs/screenshots/before-after.jpg` and `docs/screenshots/qa/` were kept intact.
- Limits: executable is unsigned; PyInstaller one-file extracts runtime files to a temporary folder at each launch (normal one-file behaviour); UPX is not used; official Kefir/Facepunch artwork is still not bundled; the display/DPI limits from 1.8.0 remain.

## Version 1.8.0 results

- Full suite: **289 tests**, OK (`Ran 289 tests in 78.589s` on 2026-12-30); `ruff check src tests scripts --select F,E9` passes; `scripts/build.ps1` ran the full suite and built `dist/HWIdentitySandbox.exe` (17.5 MB).
- New `tests/test_art_assets.py` (4 tests): all 30 game/kind/scale PNG variants exist with expected PNG dimensions; card aspect ratio is consistent across games/scales; legacy `robrun.png`, `rust.png`, `robrun-banner.png`, `rust-banner.png` are gone and unreferenced; the asset directory contains exactly the expected files; UI modules contain no `http://`/`https://`. The artwork generator draws no Roblox logo (manual visual check; not an automated pixel test).
- `tests/test_ui_flow.py` now has 16 tests: the previous 14 scenarios plus hover-stability across card child controls (no flicker/layout shift, rounded border alignment) and minimum-width banner clipping/centering. Image assertions now gather `PhotoImage` instances from labels and canvas image items, verify all game/kind variants at the current DPI tag, scale-tag mapping for 100/125/150/175/200% and higher-DPI image dimensions (for example 495x111 at 1.5x), and verify that home, game, identity and backup screens use the expected artwork.
- `scripts/verify_lifecycles.py` exited 0 with unchanged results: 14 fixture files cleaned and matched by SHA-256, byte-identical restore in a second process, tampered backup refused with intact files restored and backup kept, simulated temporary profile discarded and persistent simulated profile reloaded across processes.
- Visual QA (actual Tk app in mock mode with fixture data, PrintWindow development driver): all primary and management screens captured and inspected at 100% scaling (home, ROB RUN and Rust game functions, identity profiles, persistent warning unchecked/checked, progress, Cleaner result, simulated identity result, profiles, backups after verification, settings); home and both game-function screens inspected at 125% (1450x925) and 150% (1740x1020); minimum window size 1040x680 inspected for home and game. No clipping, overflow, overlapping highlight or stale border artefact remained after the fixes. See `docs/screenshots/`, `docs/screenshots/before/`, `docs/screenshots/before-after.jpg` and `docs/screenshots/qa/`.
- Packaged verification (outside the project folder, from the extracted ZIP): ZIP integrity test passed; archive listing has 30 artwork entries (15 ROB RUN, 15 Rust); `--version` = `Hardware Identity Sandbox 1.8.0`; `--help` exit 0; headless `--mock-inventory --diagnostics --report-out` exit 0; packaged GUI 1160x740 home captured with both bundled card artworks and `v1.8.0`; packaged ROB RUN game screen showed the bundled banner; packaged Identity Sandbox screen showed the compact ROB RUN logo. Rust banner/compact logo and the remaining screens were not clicked through in the packaged window (covered by unit tests and source-app captures).
- Limits: 175% and 200% artwork variants are checked statically but were not viewed; Tk canvas rounded borders are not anti-aliased; official Kefir/Facepunch artwork is not bundled.

## Version 1.7.0 results

- Full suite: **283 tests**, OK (`Ran 283 tests in 48.904s` during the final build on 2026-12-30); `ruff check src tests scripts --select F,E9` passes.
- `tests/test_ui_flow.py` rewritten to 14 tests: game cards, artwork and real detected statuses; independent Cleaner and Identity Sandbox cards; Cleaner success with measured progress, verified backup and restore; Cleaner cancellation; temporary profile lifecycle and End session; persistent warning gating and persistence; progress stages and percentage from measured values only; conflicting operation refusal; Settings/management navigation; Profiles removal with safety backup; and Backups verify, restore and delete for both Cleaner and profile safety backups (including consumed-backup semantics).
- Legacy 14 UI smoke tests, including the 150% layout test, still pass. Other test modules are unchanged and pass.
- `PYTHONPATH=src .venv/Scripts/python.exe scripts/verify_lifecycles.py` exited 0:
  - cleaner_clean_and_backup: 14 fixture files removed in a child process; 14 backup files matched original SHA-256; protected files intact.
  - cleaner_restore: a second child process restored all 14 files byte-identically; backup removed after success.
  - cleaner_tamper_refused: one backup byte changed; restore refused the damaged file; restored intact files were byte-identical; damaged backup kept; `verify_backups()` reported the failure.
  - profile_storage_lifecycle (SIMULATED only): across two processes, temporary simulated profile storage was discarded and persistent simulated profile storage stayed unchanged and reloaded.
- Visual QA: all redesigned screens were launched in the actual Tk app with mock providers and fixture data and captured at 100% scaling with a development PrintWindow driver: home, game functions, identity profiles, persistent warning (unchecked and checked), progress (indeterminate during scanning), Cleaner completion, persistent simulation result, profiles, backups and verified backups, settings. Screenshots were compared with the supplied reference and iterated (card alignment, artwork banners, scrollbar hiding, progress centering, footer, sidebar active state, warning layout, result rows). `docs/screenshots/` contains the final set; stale legacy screenshots were removed.
- Audit follow-up verified: `--help` exits 0 (development and packaged exe); cancelled Cleaner-restore subtitle and restore result rows match real consumed/remaining backup semantics; failed progress stage stays visible for 0.9 s before the result screen; Cleaner completion refreshes diagnostics only on the visible Diagnostics page; dead legacy sidebar/helpers removed; UI game detection calls public `CleanerService.detect_installations()`.
- Packaged 1.7.0 executable copied outside the project folder: `--version` = `Hardware Identity Sandbox 1.7.0`; `--help` exited 0; headless `--mock-inventory --diagnostics --report-out` exited 0 (frozen build mode, passphrase encryption self-test OK); GUI launched with `--mock-inventory --mock-cleaner --data-dir <temp>` and its actual 1160x740 home window was captured from outside the process, showing bundled ROB RUN/Rust artwork, custom chrome and the `v1.7.0` footer. Minimize/deiconify round-trip was checked programmatically in the real Tk app: state went normal -> iconic -> normal and the frameless style, geometry and taskbar style were restored.
- Not verified: packaged-exe interaction beyond the home window; clicking the Windows taskbar button by hand; real-host Cleaner confirmation and cleaning; real Hyper-V/vTPM execution; guest-side observation of identity profiles (simulation only); non-100% DPI by eye (covered programmatically for legacy pages).
- GitHub publication was not possible: no remote and no `gh`/credentials.

## Version 1.6.0 results

- Full suite: **279 tests**, OK (`Ran 279 tests in 37.222s` during the final build on 2026-12-30). Earlier 1.5.0 releases had 269 tests.
- New `tests/test_ui_flow.py` (10 tests): game cards, artwork loading, status badges, function explanations, independent Cleaner flow with progress/result/verified backup/restore, Cleaner cancellation, temporary profile lifecycle, persistent profile acknowledgement and persistence, management removal with backup, conflicting operation refusal, Robrun selection, and persistent warning on the Advanced Workspace save/load paths.
- Existing 14 UI smoke tests and the 150% layout test still pass with the new dark theme and sidebar.
- Packaged 1.6.0 executable copied to a temporary folder outside the project: `--version` = `Hardware Identity Sandbox 1.6.0`; headless diagnostics exit 0; mock-mode visual review of home, game functions, persistent warning, cleaner result and Profiles & Backups, with screenshots saved in `docs/screenshots/`.
- Visual review limits: 100% scaling only by eye; real-host Cleaner confirmation, real installation cleaning, real Hyper-V/vTPM execution and non-100% DPI by eye were not tested here.

## Commands

Recommended, using the local virtual environment:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1
```

From Git Bash or any shell with the virtual environment present:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests -v
```

Single test module:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m unittest tests.test_service -v
```

Headless mock diagnostics:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --mock-inventory --data-dir .verify-data
```

Real read-only diagnostics (prints no raw identifier values):

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --data-dir .verify-data
```

Remove `.verify-data` afterwards. The app never requires admin rights for these runs.

Packaging check: after PyInstaller succeeds, `scripts/build.ps1` runs `scripts/package_dist.py`. The helper writes `dist/README.txt` from `packaging/README.dist.txt` (version replaced), `dist/HWIdentitySandbox-<version>-win64.zip` (exe + README.txt) and `dist/SHA256SUMS.txt` (LF line endings). It can be run alone with `.venv/Scripts/python.exe scripts/package_dist.py` and accepts `--dist-dir` to work on another folder.

## Test suite map

| File | Tests | Focus |
|---|---|---|
| `tests/test_models_generator.py` | 12 | Profile validity, format rules, randomness/seed repeatability, forbidden physical values, collision exhaustion, names, dict round trip, bad data rejection, duplicate detection. |
| `tests/test_store_session.py` | 22 | Session open/close, temp expiry on new session, saved persistence, corrupt profile/session quarantine, atomic storage behavior through the public API, instance lock, saved-profile backup edit/delete restore round trips, malformed/missing backup safety, checksum creation and mismatch rejection, legacy backups, retention limits, restore ordering under tight limits, selected restore and delete, backup policy validation/persistence, fraction rejection for integer settings, settings parsing. |
| `tests/test_inventory_capabilities.py` | 20 | Mock CIM payload normalization, placeholder filtering, MAC selection, provider error snapshots, PowerShell argument shape, timeout/missing/parse failures, capability mapping (Pro/Home/unknown), vTPM readiness (running + 10 cmdlets ready, stopped service, missing cmdlets, unchecked cmdlets, old Windows build, firmware virtualization/SLAT, present-hypervisor override), readiness reason text, fallback, mock providers. |
| `tests/test_compatibility_provisioning.py` | 23 | PASS/WARN/FAIL/INFO outcomes, collision failure, missing inventory, non-Windows host, pending host info, stopped Hyper-V service, missing cmdlets, old Windows build and CPU virtualization/SLAT warnings; manifest scope, script ASCII/content/comment hardening, internal-switch guard, 10-cmdlet preflight, disabled vTPM, invalid profile export refusal, bundle overwrite refusal, partial-export rollback, PowerShell parser check (two tests). |
| `tests/test_service.py` | 32 | Environment lifecycle, temp expiry on restart/shutdown/close/stale session, physical-forbidden generation input, single temp draft, saved-value collision avoidance, rename/save/edit/TPM toggle/load/reset/delete, invalid delete ID validation, export, diagnostics redaction and backup/vTPM detail, instance lock through the service, startup recovery notes, mock-ready host, CLI `--diagnostics` and `--report-out`, automatic backup before edit/delete, restore chains, backup failure blocks changes, policy update/prune/verify/delete APIs, selected restore. |
| `tests/test_cleaner.py` | 37 | Detection (Steam default/custom library, Steam registry roots, valid custom settings paths, custom path marker validation, registry Robrun, ROB RUN variant, host-verified `Rob Run` install with `LocalLow\Kefir\ROB RUN` logs, Rust root logs and `temp` media cache), fixture registry guard, allow-list accuracy, protected files, permission failures, tampered root/path/rule/allow-list, backup/restore byte round trip and size-mismatch rejection, flat backup layout, restore conflicts, manifest path checks and malformed manifests, interrupted-cleanup rollback before preview and conflict handling, backup pruning limits and prune after restore/policy update, sandbox temp/saved/leftover handling, 900-file performance guard, failed load/generate/restart regressions. New in 1.5.0: `--mock-cleaner` fixture seeding is idempotent, stays inside the data folder, detects Rust and Robrun, cleans 14 files, encrypts with a passphrase, reports locked verification and restores all files; CLI flag validation. |
| `tests/test_passphrase_recovery.py` | 28 | Passphrase AES-256-GCM/scrypt round trip (including empty data), wrong/empty/tampered header/short passphrase rejection, passphrase clean/verify/wrong/restore, corrupted backup kept, prune/delete, clean cancellation before and during (rollback for plain and passphrase), restore cancellation (mid, pre, passphrase), verify cancellation, interrupted-restore recovery (partial, restore-part cleanup, missing backup, finished, startup, rollback cleanup), wrong-passphrase restore preflight leaves manifest untouched and returns one clear error, interrupted passphrase cleanup promoted to a restorable backup (with and without a journal line), empty-file clean/verify/restore with passphrase and DPAPI. |
| `tests/test_install_compatibility.py` | 20 | Isolated fixture tests for custom install directories, alternative drive-letter-like layouts, missing files, unusual directory structures, permission restrictions and corrupt configuration; registry entries with unusual value types. |
| `tests/test_hyperv_mock.py` | 36 | Mocked Hyper-V/vTPM provisioning logic, preflight cmdlet checks, error handling, script content and compatibility reporting; PowerShell-unavailable variant reports overall FAIL with other checks WARN. Simulated only; no real Hyper-V execution. |
| `tests/test_safety_backups.py` | 25 | Fail-closed fixture boundaries (boundary outside system temp rejected), audit-incident regression (outside registry path ignored and untouched), env without registry reader rejection, broad/mixed roots fail before store creation, real-host confirmation and temp-backup refusal, cross-environment/tampered manifest backup refusal, manifest transaction-ID mismatch refusal, custom folder validation, scan cancellation, missing backup file reported and backup kept, scan-then-grow-then-clean restore, interrupted cleanup rollback after a file grew, SHA-256 metadata/verify/tamper rejection, legacy size-only restore, selected restore/delete, stored-byte retention size, extreme retention limits, DPAPI encryption round trip/tamper/restore for cleaner and saved-profile backups, profile retention limits. |
| `tests/test_ui_smoke.py` | 14 | Real Tk window with mock providers and temp folder: all pages, generate, save, TPM toggle, environment stop/start, reset, load, delete, Saved-page backup restore, Backups manager (list, select, restore, verify, policy validation/save, encryption checkbox save, delete, close), Cleaner preview/toggle/clean/restore/empty state, Cleaner backups dialog (metadata, original locations, selected restore, verify, delete), custom folder picker add/remove/reject, diagnostics cleaner section, close confirmation, GUI startup failure paths; isolated high-DPI layout subprocess covering the new dialogs, plus 1.5.0 checks that option rows, the passphrase field, the Cancel button and the result card stay inside their cards and the window; passphrase clean/verify/restore prompts. Skips if Tk cannot create a window. |

Total: **269 tests** (historical 1.5.0 module table; the full suite at version 1.8.1 has **290 tests**).

Helper: `tests/helpers.py` supplies `TempServiceCase`, which creates a `TemporaryDirectory` and registers `service.close()` cleanups. Cleanups run newest-first, so services close and release log files before the temp folder is removed.

## What is mocked and why

- `MockInventoryProvider`: fixed fake physical rows (`PHY-...`, mock UUIDs, mock MACs, "LAB-HOST-01"). Clearly marked `mock=True`. Used by service tests, UI tests and `--mock-inventory`.
- `MockCapabilityProvider`: Windows 11 Pro mock host. Default `hyperv_service="NotInstalled"` exercises the "sandbox works, vTPM needs setup" path. Pass `hyperv_service="Running"` for the ready path, or `hyperv_cmdlets_missing=(...)` for the missing-cmdlet path.
- `FakeRunner` in inventory/capability tests: returns `CommandResult` objects or raises `FileNotFoundError` / `TimeoutExpired` without starting a process.
- `RecordingGenerator` in service tests: records the `forbidden_values` passed by the service.
- UI tests patch `messagebox.askyesno` to return `True` and `filedialog.askdirectory` to return a temporary fixture folder; no real folder picker or message box is opened. Export is covered through the service.
- The PowerShell parser tests use the real `powershell.exe` only to parse generated script files with `[System.Management.Automation.Language.Parser]::ParseFile`. The script is not executed.
- `CleanerService` fixture tests pass both a temporary `env` and an empty/fake `registry_reader`. A dedicated test asserts that a custom `env` without `registry_reader` raises `ValueError`. Isolated cleaners also require all fixture paths to share one narrow boundary; tests prove an outside registry path is ignored and its files stay untouched.
- Windows DPAPI and passphrase encryption tests use small temporary fixture payloads only; no real key, certificate, TPM or system setting is changed. The `--mock-cleaner` fixture creates synthetic Rust/Robrun files inside `<data_dir>/fixture-env` and requires the data folder to be below a unique system-temp folder.
- Hyper-V/vTPM tests use mock hosts, mock cmdlets and parser-only PowerShell checks. No VM, vTPM, certificate or Windows feature is changed.

## Latest automated results

Run on 2026-12-30 on Windows 11 Home (build 26300), Python 3.12.10, from Git Bash:

```text
PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests
----------------------------------------------------------------------
Ran 269 tests in 29.676s

OK
```

The final 1.5.0 build after the audit fixes ran all 269 tests in 29.676 s and passed (the earlier 1.5.0 build ran 263 tests in 39.181 s before four audit regression tests were added). The 1.4.0 build ran 182 tests in 15.531 s; earlier 1.3.0 runs passed 12 consecutive full-suite runs after the Tk cleanup fix.

Additional checks on 2026-12-30:

- `ruff check src tests scripts/benchmark.py --select F,E9`: all checks passed.
- `python scripts/benchmark.py`: results recorded in `docs/benchmark-results.json` (4,001 fixture files; isolated cleaner with temporary env/fake registry; GUI and headless packaged app measured from the PyInstaller child process).
- Real read-only scan: Rust detected at `C:\Program Files (x86)\Steam\steamapps\common\Rust` from the uninstall entry; `output_log.txt` (34 KB) and `temp` downloaded media cache (101 files, 45.2 MB) were listed in fixture-env review. Robrun LocalLow logs: 2 files (669.8 KB). No real file was cleaned.
- Host readiness on the real host: edition `Core`, Hyper-V `NotInstalled`, 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` is present), `vtpm_host_ready=False`.
- Built executable 1.5.0: `--version` returns `Hardware Identity Sandbox 1.5.0`; headless `--mock-inventory --diagnostics --report-out` exits 0 with `Build mode: frozen executable`, `Passphrase backup encryption: available (self-test ok)`, `Backup encryption: off; passphrase encryption: available; checksum: SHA-256` and the vTPM readiness detail. Size 14,996,682 bytes (14.3 MB).
- Real-window review of the 1.5.0 executable (100% scaling, temporary data folders only): Workspace; Saved profiles and Saved-profile backups dialog (`1 verified, 0 failed`); host-mode read-only Cleaner scan; `--mock-cleaner` fixture Clean selected with masked passphrase (14 files backed up in passphrase mode); Cleaner backups dialog (Passphrase, detail text, original locations); Verify all prompt with correct passphrase (`1 verified, 0 legacy, 0 locked, 0 failed`); Restore selected confirmation and prompt, restoring 14 files and removing the finished transaction folder; wrong-passphrase restore showing one `Restore problem` message with the backup kept and a later correct restore working; Folders dialog; forced-shutdown recovery note (`1 temporary profile(s) ... expired at startup`). Window resized to 1060x720, maximized to 1920x1032 and restored; closed cleanly. **Not viewed in the packaged window:** the real-host Clean confirmation dialog (fixture mode skips it by design), the native folder-picker dialog, short-passphrase error dialog, and DPI above 100% by eye. Immediate post-click screenshots often caught a redraw frame; a second capture was clean.
- 1.3.0 real-window review (historical): Saved profiles, Backups manager list/selection/Verify all/retention fields/status line, Cleaner fixture clean/restore and removal, Compatibility and Diagnostics; dialog height was fixed after the first review. The 1.3.0 final post-audit rebuild re-checked Workspace and clean close.

Performance summary (median of 3 packaged runs; details in `docs/benchmark-results.json`): final 1.5.0 build scan 709.1 ms, clean + backup 3,335.8 ms, restore 4,155.1 ms for 4,001 files; scan allocation peak 0.41 MB; GUI window ready 666.6 ms; GUI peak working set 44.3 MB; headless diagnostics 1,283.2 ms and 71.5 MB; executable 14.3 MB (1.4.0: 693.8 / 2,546.5 / 3,656.1 ms; 717.1 ms / 47.5 MB; 897.0 ms / 36.7 MB; 10.6 MB). Diagnostics render only on the Diagnostics page, so GUI startup no longer loads `cryptography`; clean/restore are slower because of per-file SHA-256 and the journal write, headless diagnostics is slower because it runs the encryption self-test, and the executable is larger because it bundles `cryptography`. Revo Uninstaller was not available for comparison.

## Real read-only provider check

Command (source mode, real providers, temporary data folder):

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --data-dir .verify-data
```

Observed on the development computer:

- Physical inventory source: Windows CIM/WMI (read-only), health `partial`.
- Rows: 11 total, 9 available, 2 unavailable. Provider error: `Win32_Tpm: Access denied` (expected for a non-elevated TPM query).
- Host: Microsoft Windows 11 Home, build 26300, 64-bit; edition ID `Core`; PowerShell available; no admin; `vmms` not installed; 9 of 10 required cmdlets missing (`New-SelfSignedCertificate` is present); `vtpm_host_ready=False`; hypervisor present.
- Compatibility: PASS 2, WARN 1, FAIL 0, INFO 2. The warning correctly says this edition does not include Hyper-V and vTPM export needs Pro, Enterprise, Education or Server.
- Raw identifier values did not appear in stdout, the report, or the log. Logs contain only counts, states and availability.

This confirms the read-only PowerShell query scripts run on a real Windows host and degrade cleanly when TPM access or Hyper-V is unavailable.

## Built executable review

The final `dist\HWIdentitySandbox.exe` was launched with:

```powershell
.\dist\HWIdentitySandbox.exe --mock-inventory --data-dir "$env:TEMP\hwis-ui-review"
```

Reviewed in the real window (screenshots in `docs/screenshots/`):

1. Startup with mock data: title "Hardware Identity Sandbox - Mock data"; mock physical rows fit; Save/Reset/Export disabled with no profile; TPM check disabled.
2. Generate profile: eight simulated rows, temporary lifetime label, TPM plan text, Save/Reset/Export enabled, toast message.
3. Save profile: lifetime changes to "Saved profile | persists across restarts"; Save disabled; toast confirms the profile name.
4. Saved profiles page: library row, selected details with values and vTPM plan, scrollbar, Load/Export/Delete enabled. After a saved edit or delete, the count label includes backups and **Restore last backup** is enabled; restoring puts the previous version back and keeps a backup of the replaced version.
   - **1.5.0:** the visual gaps of 1.4.0 were closed: Saved profiles, Saved-profile backups dialog, Cleaner page, Cleaner backups dialog with a passphrase backup, passphrase prompt, restore confirmation, wrong-passphrase message, Folders dialog and session recovery were viewed in the packaged 1.5.0 exe using `--mock-cleaner` fixture data. See Latest automated results for what was not viewed.
   - **1.4.0:** Workspace and Cleaner pages were inspected in the final executable. The new Cleaner backups dialog, folder picker and encryption checkbox were not visually reviewed in 1.4.0; 1.5.0 closed those gaps.
   - **1.3.0:** **Backups...** opens the backup manager. The first review found the bottom status line clipped; the dialog height was increased to 900x660. The rebuilt executable showed all four fixture backups, size and **Verified** state, a visible status line (`4 backup(s), 4.2 KB. Limits: age 30 day(s), count 100, total 200 MB.`), retention fields, **Save limits**, **Remove expired now**, and **Verify all** (`Integrity check: 4 verified, 0 legacy, 0 failed (4.2 KB).`). Selecting a row enabled **Restore selected** and **Delete selected**. The window closed normally.
5. Compatibility page: summary strip "Works with limits", counts PASS 4 / WARN 2 / FAIL 0 / INFO 2, vTPM callout "HYPER-V NOT READY", check rows; selecting a row shows its full detail in the footer.
6. Diagnostics page: report and activity log have visible scrollbars; report shows `Build mode: frozen executable`, mock host, 1 saved profile; activity log lists startup, inventory/capability refresh, generation and save.
7. Clean close: log recorded "Test environment shut down (application close). 0 temporary profile(s) expired." and "Service stopped."
8. Stale-session recovery: a previous review instance was forcibly stopped while it held a temporary profile. The next launch on the same data folder logged "1 temporary profile(s) from a previous run expired at startup." and started with an empty simulated card.

## Not verified yet

- Actual Hyper-V VM creation, static MAC assignment inside a running guest, vTPM enablement, and PFX-based key protector recovery. The development machine is Windows 11 Home without Hyper-V. Only PowerShell syntax parsing and the 10-cmdlet preflight check were tested. See [HYPERV_VTPM.md](HYPERV_VTPM.md).
- Cleaner against real Rust or Robrun installations. All destructive tests used temporary fixture folders. The real host scan listed Rust root `output_log.txt` and `temp` media cache plus Robrun LocalLow logs; the 1.3.0 fixture review unchecked Rust before cleaning, so only fixture files were removed and restored. No real game file was cleaned in 1.4.0 development.
- Visual review of DPI above 100% (programmatic 150% layout tests only). The real-host Clean confirmation dialog and the folder picker were not clicked in the packaged window; they are covered by real-Tk tests. Earlier 1.4.0 visual gaps (saved-profile page, Cleaner backups dialog, Folders dialog) were closed in the 1.5.0 review.
- Revo Uninstaller comparison: Revo was not installed, so no side-by-side measurements or manual-click counts were taken.
- Robrun and Rust layout beyond the verified `Rob Run` install, `LocalLow\Kefir\ROB RUN` logs and one Rust Steam install; other stores, versions or custom launchers are unverified. Use `custom_game_paths` in `settings.json` after a read-only check.
- Real TPM data with elevation, administrator versus non-administrator runs beyond the information-only flag, and Windows 10 or Pro/Enterprise hosts.
- DPI scaling above 100% by eye. The layout calculation is tested at 150% in a subprocess, but the visual review was at 1280x860 on a 100% display.
- Windows Server, ARM64, and non-English Windows display languages.
- Multiple simultaneous GUI instances on different data folders. Service-level tests cover separate folders and the same-folder lock.
- Code signing and SmartScreen behaviour on another computer.
- Full resumption of an interrupted editing session. Startup recovery expires stale temporary profiles and reports notes; it does not resume a session.

## Manual checklist for a Hyper-V-capable host

1. Run `scripts\build.ps1`; confirm all tests pass and `dist\HWIdentitySandbox.exe` exists.
2. Launch without `--mock-inventory`. Confirm real physical rows appear, are not editable, and selecting each row shows a plausible source.
3. Generate a profile. In a separate PowerShell window, query the host's real UUID/serial/MAC and confirm the simulated values differ. Confirm nothing in host WMI/registry changed after generation.
4. Save, rename, toggle vTPM, Save changes, reset the workspace, load from the library, delete from the library.
5. Restart the environment: confirm the temporary profile disappears and saved profiles stay. Repeat with Shut down and app close.
6. Export a bundle. Inspect `profile.json` and confirm it has no physical values. Run the PowerShell parser or open the script for review.
7. On a Pro/Enterprise/Education/Server host with Hyper-V enabled, run `provision-hyperv.ps1` elevated. Confirm the VM is Generation 2, on an internal switch, has the static MACs, and `Get-VMTPM` reports vTPM enabled. Confirm host UUID/board serial/host MACs/host TPM status are unchanged.
8. Start the VM after installing a guest OS if available; verify the vTPM is visible in the guest and the key protector PFX backup restores access if tested.
9. Record results and any version-specific cmdlet differences in this file and `AI_HANDOVER.md`.
## Version 1.6.1 results

- Full suite: **279 tests**, OK (`Ran 279 tests in 43.019s` in the final build on 2026-12-30); `ruff check src tests scripts --select F,E9` passes.
- `PYTHONPATH=src .venv/Scripts/python.exe scripts/verify_lifecycles.py` exited 0:
  - cleaner_clean_and_backup: 14 fixture files removed in a child process; 14 backup files matched original SHA-256; protected files intact.
  - cleaner_restore: a second child process restored all 14 files byte-identically; backup removed after success.
  - cleaner_tamper_refused: one backup byte changed; restore refused the damaged file; restored intact files were byte-identical; damaged backup kept; `verify_backups()` reported the failure.
  - profile_storage_lifecycle (SIMULATED only): across two processes, temporary simulated profile storage was discarded and persistent simulated profile storage stayed unchanged and reloaded.
- UI tests updated for honest wording: game screen shows `SIMULATION ONLY — NO VM OR OS ISOLATION`; identity result status is `Simulated only`; Scope row states no VM or isolated OS is running; sidebar shows `SIMULATION ACTIVE`/`SIMULATION ENDED`.
- Packaged 1.6.1 executable copied outside the project: `--version` = `Hardware Identity Sandbox 1.6.1`; headless diagnostics exited 0. Mock-mode review recaptured `docs/screenshots/{home,game-functions,persistent-warning,result,profiles-backups}.png` from the 1.6.1 exe.
- Not tested/implemented: a real isolated VM environment, guest-side diagnostic observation, real Hyper-V execution, real game cleaning, non-100% DPI by eye. See `docs/LIFECYCLE_VERIFICATION.md`.
