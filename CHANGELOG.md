# Changelog

All notable changes to Hardware Identity Sandbox. Version numbers match the application, the executable resource and the documentation.

## 1.8.0 - 2026-12-30

### Visual refinement, DPI-aware artwork and branding consistency

This pass keeps the 1.7.0 layout, navigation, black/purple colour scheme, compact window (1160x740, minimum 1040x680), wording, risk dialogue, progress/result screens, profiles/backups and all backend behaviour. No feature or backend service was added or rewritten.

- **DPI-aware artwork structure:** replaced the four cropped PNGs with 30 local PNGs under `ui/assets/{robrun,rust}/{card,banner,logo}@{1x,1.25x,1.5x,1.75x,2x}.png` (logical sizes 330x74, 1100x220 and 92x22). `_art_image()` selects the nearest variant for the current display scale, with a local `1x` fallback. Old `robrun.png`, `rust.png`, `robrun-banner.png` and `rust-banner.png` were deleted. No runtime image URLs are used; Pillow remains a development-only tool.
- **Original ROB RUN branding:** an original warm desert/settlement scene with a lone traveler silhouette and crisp white italic split `ROB RUN` wordmark (card, banner) and a compact white italic `ROB RUN` wordmark (logo). No Roblox logo is used. The compact logo appears in the identity, progress and result headers; the banner appears on the ROB RUN game screen; Rust keeps its own separate artwork and branding.
- **Rust branding:** an original misty forest/industrial outpost scene with the Rust logo mark, rendered from a public-domain Wikimedia Commons vector source stored locally in `scripts/artwork_sources/rust_logo.png`, plus a compact Rust wordmark logo. The Cleaner rows on the Backups page show the matching compact game logo in a fixed icon column; profile rows keep the app layers icon.
- **Artwork licensing disclosure:** official Kefir and Facepunch artwork is not redistributed because the project has no clear redistribution licence for it. The bundled scenes and marks are original permitted stand-ins, not copied official art. `scripts/generate_artwork.py` regenerates the deterministic output. See README Artwork.
- **Rounded highlights and borders:** `RoundedCard` now scales border width with corner radius (1 px at 100-125%, 2 px at 150%+), draws arcs inside the border width, and keeps the body inset so square child frames never cover rounded corners. It gained `set_fill`, `set_colors` and `refresh`. Border widths, radii and padding are scaled consistently across home cards, navigation pills, function cards, identity choice cards, profile/backup rows, the warning risk panel, result table/note panels and settings cards.
- **Sidebar and hover states:** sidebar nav items converted to rounded pills with a purple active border/fill and white bold label, and a full card repaint on page change removes stale purple border pixels when the sidebar was hidden during the game flow. Home and function cards highlight the whole card and purple arrow while the pointer is over any child control (12 ms debounced containment), with no flicker or layout shift; purple selection borders align to the rounded containers.
- **Alignment and sizing fixes:** home cards now use a rounded card with inset art so corners are not clipped; game-card banner is drawn in a bordered canvas frame, centered, same aspect ratio and clipped evenly at minimum width; compact logo replaces the oversized text header on identity/progress/result screens; result tables and notes use rounded panels; the persistent warning risk panel is a rounded card; profile and backup action buttons sit in fixed-width slots so button columns align; the Profiles session banner uses a card fill so the End session button boundary is visible; the Backups header action frame is a child of the header again, so backup rows and status text use the full 940 px content width instead of 838 px; environment buttons on Settings use the themed button style; secondary/danger button backgrounds use `SUBTLE_BG` so their edges are visible against cards; disabled foreground/background colours are dimmed consistently.
- **Tests:** new `tests/test_art_assets.py` (4 tests) checks all 30 variants exist with expected dimensions, card aspect consistency, removed legacy assets and references, the exact asset directory contents, and absence of `http://`/`https://` in UI modules. The generator draws no Roblox logo (visual check). `tests/test_ui_flow.py` now has 16 tests (2 new: hover highlight stability over card children, and minimum-width banner clipping/centering); existing image assertions now validate all game/kind scale variants and higher-DPI dimensions. Full suite: **289 tests pass** (`Ran 289 tests in 78.589s ... OK`); `ruff check src tests scripts --select F,E9` passes; `scripts/verify_lifecycles.py` exits 0 with unchanged Cleaner/profile-storage results.
- **Visual QA:** all primary and management screens were captured and inspected in the actual Tk app (mock mode, fixture data) at 100% scaling: home, ROB RUN and Rust game functions, identity profiles, persistent warning (unchecked and checked), progress, Cleaner result, simulated identity result, profiles, backups after verification and settings. Home and both game-function screens were also inspected at 125% (1450x925) and 150% (1740x1020), and at the minimum window size (1040x680). Screens in `docs/screenshots/` were refreshed; 1.7.0 captures are kept in `docs/screenshots/before/`, a before/after sheet is in `docs/screenshots/before-after.jpg`, and scaling/minimum-width captures are in `docs/screenshots/qa/`. Two issues found during visual QA were fixed: rounded card corners covered by body frames, and stale sidebar border pixels after the sidebar was hidden; a third fix restored the backups page full content width.
- **Limits:** Tk canvas shapes are not anti-aliased, so rounded borders show slight pixel stepping at close inspection; geometry is aligned. 175% and 200% variants are checked statically only and were not viewed. Official Kefir/Facepunch artwork is not bundled.
- **Build and package:** `dist\HWIdentitySandbox.exe` 18,351,376 bytes (17.5 MB), version 1.8.0, SHA-256 `3fcf8f5ac6cd8e3c2ec5d994050a7b138f4c899014e0c3d57f51bf2a48dd0e6b`. Archive `dist\HWIdentitySandbox-1.8.0-win64.zip` 18,058,556 bytes (exe + README.txt), SHA-256 `ca0753866295e6414b86c96af37dde642ecc654d8e1afeed967e3faf87da9692`. `dist\SHA256SUMS.txt` updated; the old 1.7.0 zip was removed.
- **Packaged verification:** the ZIP passed its integrity test. The extracted executable was run outside the project: `--version` returned `Hardware Identity Sandbox 1.8.0`; `--help` exited 0; headless mock diagnostics exited 0. The PyInstaller archive contains all 30 asset entries. The GUI launched in mock mode; its 1160x740 home window was captured with both bundled card artworks and `v1.8.0`; clicking ROB RUN loaded the bundled banner on the game screen; clicking Identity Sandbox loaded the compact ROB RUN header logo. Rust banner/logo were exercised in source-app captures and unit tests only, not clicked through in the packaged window.

### Distribution and GitHub publication

- Published on GitHub on 2026-12-30 in the repository [vBlue-Okinawa/hardware-identity-sandbox](https://github.com/vBlue-Okinawa/hardware-identity-sandbox), under the authorised account `vBlue-Okinawa`. The existing history was preserved with no rewrite. Release commit: `b624a3f`; annotated tag: `v1.8.0`; release: [v1.8.0](https://github.com/vBlue-Okinawa/hardware-identity-sandbox/releases/tag/v1.8.0).
- Release assets: `HWIdentitySandbox.exe`, `HWIdentitySandbox-1.8.0-win64.zip` and `SHA256SUMS.txt`. GitHub reports SHA-256 digests `sha256:3fcf8f5ac6cd8e3c2ec5d994050a7b138f4c899014e0c3d57f51bf2a48dd0e6b`, `sha256:ca0753866295e6414b86c96af37dde642ecc654d8e1afeed967e3faf87da9692` and `sha256:41954a519e004b0f137ac4d4688c059f729ef2b02c6fee0e1032aaf143008369`. Downloaded release assets passed `sha256sum -c` and matched the local `dist/` files byte-for-byte. `releases/latest` resolves to `v1.8.0` (not draft, not prerelease).
- Repository visibility was changed to **public** on 2026-12-30 at the user's request, with existing history, tags and v1.8.0 release assets unchanged. Anonymous downloads of all three release assets returned HTTP 200, passed `sha256sum -c` and matched local files byte-for-byte. The GitHub CLI is installed persistently and the workflow is recorded in `AGENTS.md` for future changes.

## 1.7.0 - 2026-12-30

### Reference-faithful visual redesign

- Rebuilt the primary flow in `ui/flow.py` against the supplied definitive UI reference while keeping the existing backend services and legacy Advanced pages working. New visual modules: `ui/widgets.py` (`RoundedCard` charcoal panels with thin borders and slightly rounded corners, no runtime dependencies) and `ui/icons.py` (minimal canvas line icons, including shield, layers, fingerprint, broom, gear, database, warning and restore).
- Compact window (1160x740, minimum 1040x680) with a custom borderless title bar (brand mark, title/subtitle, minimize, close), drag-to-move, Windows taskbar/Alt+Tab presence, and a footer with real status, Profiles/Backups/Settings links and the application version pill.
- **Game selection:** game cards with local artwork, game name, real read-only installation status, availability text and arrow; the first ready game is highlighted. Installation status is never hardcoded.
- **Game function screen:** wide artwork banner, equal Cleaner and Identity Sandbox cards with purple icons, concise descriptions and honest scope text, plus the compact explanatory strip beneath.
- **Identity profile selection:** stacked Temporary Identity Profile and Persistent Identity Profile cards. Both state clearly that profiles are app data only, with no VM, OS isolation or hardware change.
- **Persistent profile warning:** amber-accented borderless dialog with seven risk rows (compatibility, licensing, authentication, system and environment, data loss, backup and restoration, third-party terms), an unchecked acknowledgement checkbox and Cancel / I Understand — Continue. Continue stays disabled until the box is checked. Risk text describes the implemented behaviour.
- **Operation progress:** selected game and operation, large central icon, lightweight circular ring animation, horizontal bar, current description, real stages with pending/current/completed/failed markers, and Cancel safely for Cleaner. Cleaner is indeterminate while scanning and determinate only from measured `done/total`; identity operations stay indeterminate. No fabricated percentages or stages.
- **Completion and results:** green completion icon only for genuine success. Cleaner completion shows Status, Files processed, Space recovered, Verified changes, Backup, Skipped items, Restart Required and Duration. Identity results show purple fingerprint status `Simulated only`, Profile Type, Status, Changes Applied (simulated identifier count), Backup, Restart Required and Duration. Restore results show Backup restored / Profile backup restored. Cancelled and failed operations use the same result layout with their real data and errors. View Details and Return to Game / Return to Backups are wired.
- **Profiles page:** minimal sidebar (Games, Profiles, Backups, Settings) plus active-session panel, End session, and real profile rows with name, creation date, type, identifier count, Active/Inactive status, Open, Restore (latest safety backup, when available) and Remove with confirmation.
- **Backups page:** real Cleaner and profile safety backups with kind badge, title, creation date, size, operation, Restore and Delete controls, and Verify integrity using recorded SHA-256 checksums. No fictional or demonstration backup rows in production builds. Restore/delete follow the real backend semantics (consumed restored backups disappear; safety backups are created for profile operations).
- **Settings page:** app session controls, folder/backup settings, advanced legacy tool links (Workspace, Cleaner, Saved profiles, Compatibility, Diagnostics), and honest version/about text.
- ROB RUN and Rust card/banner artwork cropped from the supplied reference into `ui/assets/{robrun,rust}.png` and `{robrun,rust}-banner.png`. No Roblox logo is used. Pillow was used only as a development tool to crop artwork and capture screenshots; it is not a runtime or build dependency.

### Functional verification

- `tests/test_ui_flow.py` rewritten to 14 tests covering real detected game cards/artwork/status, game cards and independence of Cleaner/Identity Sandbox, Cleaner success and cancellation, temporary profile lifecycle and End session, persistent warning gating and persistence, measured progress stages/percentage, conflicting operation refusal, Settings/management navigation, Profiles remove with backup, and Backups verify/restore/delete for both Cleaner and profile backups.
- Legacy 14 UI smoke tests and the rest of the suite still pass. Full suite: **283 tests pass** in 48.904 s during the final build. `ruff check src tests scripts --select F,E9` passes. `scripts/verify_lifecycles.py` exited 0 with the same independent Cleaner and profile-storage results (14 fixture files cleaned and matched by SHA-256, byte-identical restore, tamper refused, temporary simulated profile discarded across processes, persistent simulated profile reloaded).
- Screenshots in `docs/screenshots/` replaced with 100% scaling captures of the redesigned screens from an actual Tk app run in mock mode (fixture driver, not the packaged exe): home, game-functions, identity-profiles, persistent-warning, progress, result (Cleaner), result-identity (persistent simulation), profiles, backups (after integrity verification) and settings. Stale legacy screenshots were removed.
- Final build: `dist\HWIdentitySandbox.exe` 15,621,724 bytes (14.9 MB), version 1.7.0, SHA-256 `aec2cf28f138b0985542db98cb5642f86ebb8867c7d36bba06d9fcc60afcbff1`. Archive `dist\HWIdentitySandbox-1.7.0-win64.zip` 15,330,833 bytes (contains exe + README.txt), SHA-256 `55d58126908eba5f16de15f8883a3a6496bc6e008e9a7e2e0a005a4f8ffa8624`. `dist\SHA256SUMS.txt` updated.
- Packaged executable copied to a temporary folder outside the project: `--version` returned `Hardware Identity Sandbox 1.7.0`; `--help` exited 0 (percent escape fixed); headless `--mock-inventory --diagnostics --report-out` exited 0 (frozen build mode, passphrase encryption self-test OK); GUI launched in mock mode and its actual 1160x740 home window was captured from outside the process, showing bundled artwork, new chrome and `v1.7.0` footer. Minimize/deiconify round-trip was checked programmatically (frameless style and geometry restored).
- Independent audit follow-up before commit: fixed the `--help` crash caused by unescaped `%TEMP%` in argparse help; replaced false "backup kept" restore wording with the real consumed/remaining-file and safety-backup states; corrected the cancelled Cleaner-restore subtitle; kept the failed progress stage visible for 0.9 s before the result screen so failed stage indicators are actually shown; gated Cleaner diagnostics refresh to the visible Diagnostics page; removed dead legacy sidebar code, unused helpers/fields/parameters and no-op branches; moved UI installation detection behind public `CleanerService.detect_installations()`. The final artifacts and hashes above are from the rebuilt, re-verified package after these fixes.

### Distribution

- GitHub publication/release was not possible from this workspace: no Git remote is configured and no `gh` CLI or GitHub credentials are available. The verified local artifacts and checksums are in `dist/`; see the handover notes for the release blocker.

## 1.6.0 - 2026-12-30

### Redesigned game-first interface

- New matte black and charcoal visual theme with muted purple accents, thin borders, amber warning accents and consistent spacing in `ui/theme.py`.
- New primary flow (`ui/flow.py`): game selection -> game functions -> progress -> result. Detailed tabs from 1.5.0 stay under **Advanced**.
- **Choose a game** screen shows supported games as selectable cards with bundled local artwork, installation status (`Ready`, `Not Installed`, `Requires Attention`), function availability and an Open button. Installation detection runs in a background thread and never blocks the UI.
- **Game function screen** shows two independent cards: Cleaner and Identity Sandbox. Each card explains what the function does, what it affects, what it protects, backup and undo behaviour and restart needs.
- **Identity Sandbox** offers Temporary Profile and Persistent Profile with clear lifecycle explanations and a launch button for the selected option.
- **Persistent Profile risk acknowledgement** dialog with amber accents, a scrollable risk list, an unchecked acknowledgement checkbox and a Continue button that stays disabled until the box is ticked. Activation from Profiles & Backups goes through the same dialog.
- **Progress screen** shows game, operation, stage, progress bar driven by real backend progress, a Cancel button for cleaner operations and stage text. Only one operation can run at a time.
- **Result screen** shows status, duration, files processed, space recovered, backup status, skipped items, restart need, warnings and errors; includes Return to game, View Details and Restore backup buttons. Partial success and failure are not shown as complete success.
- **Profiles & Backups** page shows the active profile, closes active environments, lists persistent profiles with created/updated/active status, activates (with warning) or removes profiles with confirmation, and opens profile and cleaner backup managers.
- Cleaner flow checks free disk space before moving files and shows a clear error if space is insufficient.
- Bundled original abstract cover art in `src/hw_identity_sandbox/ui/assets/` and PyInstaller data entry; the attached mockup and ROB RUN artwork files were not available in the workspace.

### Tests and build

- New `tests/test_ui_flow.py` with 9 tests: game cards, artwork, status badges, function explanations, independent cleaner run with verified backup and restore, cleaner flow cancellation, temporary profile lifecycle, persistent profile acknowledgement and persistence, management removal with backup, conflicting operation refusal and Robrun selection.
- Full suite: 279 tests pass in 37.222 s during the final build. `ruff --check src tests --select F,E9` passes.
- Final build: `dist\HWIdentitySandbox.exe` 15,194,260 bytes (14.5 MB), version 1.6.0, SHA-256 `f2b439e43d0f82f891d9c9717fe8460806bf0824732d433e62155fce0fa40db7`. Distribution archive `dist\HWIdentitySandbox-1.6.0-win64.zip` 14,903,228 bytes, SHA-256 `182967f4c48260e69678e237ba9e1c82e3d050e9f357e492f87cb56a42225deb`. Packaged app verified from a copy outside the project folder: `--version`, headless diagnostics and mock-mode visual review with screenshots in `docs/screenshots/`.
- Post-audit fixes: the persistent-profile risk warning now also guards the Advanced Workspace save/load and saved-profile backup restore paths; fixed literal backslash-n text in error boxes; the result screen refreshes after Close environment; custom folder changes refresh game installation status; the progress screen keeps completed stages and shows scan warnings.

### Distribution

- Prepared Windows ZIP package with the executable, a short quick-start text and `SHA256SUMS.txt`.
- GitHub publication was not possible from this workspace: no Git remote is configured and no `gh` CLI or GitHub credentials are available.

## 1.5.0 - 2026-12-30

### Backup encryption and portable recovery

- Optional passphrase encryption for new cleaner backups. The Cleaner page has a masked **New backup passphrase (optional)** field that is never saved. Payloads use `HWIS-ENC2` + an ASCII JSON header + scrypt (N=32768, r=8, p=1, 16-byte salt) + a 12-byte nonce + AES-256-GCM ciphertext from `cryptography==51.0.1`; the header is authenticated as associated data. New passphrases need at least 8 characters. A missing or wrong passphrase and damaged files fail closed with a clear message; the backup is kept and unchanged. DPAPI (`HWIS-ENC1`) is unchanged. Saved-profile backups remain DPAPI-only.
- Restore and verify check the passphrase before any restore step. A wrong passphrase returns one clear `Restore problem` message instead of one error per file, writes no restore checkpoint and leaves the manifest `completed` and ready for a retry. The Cleaner backups dialog keeps that failure visible in its status line.
- Cleaner backups show `Passphrase`, `DPAPI` or `Off` in the Encrypted column and explain the encryption in the detail area. `verify_backups()` reports passphrase backups without a passphrase as `locked` (not failed). Restore and Verify all prompt for the passphrase with a masked dialog.

### Safe cancellation and transaction checkpoints

- **Cancel** is available for scan, cleanup, restore and verification (not delete, which stays atomic). Cleanup checks for cancellation between files and rolls back already moved files. Restore writes a `state: restoring` checkpoint before the first file, stops between files, removes restored files from the backup and reports how many remain. Verification cancels read-only.
- Startup and scan recovery now handle interrupted restores: a `restoring` manifest with a backup keeps the remaining files, a finished restore with no backup and existing destinations becomes `restored`, and a missing backup with a missing destination becomes `needs_attention`. Leftover `*.restore-part` files are removed.
- Restore preflight failure leaves the backup untouched: no data loss on encryption or credential errors.

### Compatibility, detection and mock environments

- The cleaner detector handles non-string or malformed registry values safely and no longer fails a scan on unusual uninstall entries. `tests/test_install_compatibility.py` adds 20 isolated fixture tests for custom directories, alternative drive-like layouts, missing files, unusual directory structures, permission-restricted folders and corrupt configuration.
- Added `--mock-cleaner` (development and testing only): runs the Cleaner against synthetic Rust and Robrun fixture folders inside a data folder below a unique system-temp folder. Real host mode refuses this flag outside the temp boundary. This enables safe end-to-end clean, passphrase backup, verify and restore checks in the packaged executable. New `cleaner/fixture.py`; no real game data is used.
- vTPM readiness reporting is consistent: the compatibility check warns with the readiness reason instead of passing when the host is not ready, and the unknown-edition reason names the edition. `tests/test_hyperv_mock.py` adds 36 simulated tests for provisioning logic, preflight, error handling and compatibility reporting. Real Hyper-V execution is still not verified.

### UI

- The passphrase field sits in the Cleaner options header row, so all option descriptions and the progress row fit at the standard window size. Preview and detail areas were made slightly shorter. The 150% layout test now asserts that option rows, the passphrase field, the Cancel button and the result card stay inside their cards and the window.
- Cleaner backups dialog: wider Game / option column; restore problems stay in the status line after the automatic scan refresh.
- Visually reviewed in the packaged 1.5.0 executable at 100% scaling: Workspace, Saved profiles, Saved-profile backups dialog (integrity check), Cleaner page, Cleaner backups dialog with passphrase backup, passphrase prompt for verify, restore confirmation, wrong-passphrase problem message, Folders dialog, forced-shutdown session recovery note, read-only auto scan. Window resized to 1060x720, maximized to 1920x1032 and restored. The app closed cleanly. Other DPI values were checked only by the programmatic layout tests.

### Tests, build and documentation

- Test suite grew from 182 to **269 tests**: `tests/test_passphrase_recovery.py` (26), `tests/test_install_compatibility.py` (20), `tests/test_hyperv_mock.py` (36), `tests/test_cleaner.py` mock fixture tests (2), and one new UI passphrase test. Final build after audit fixes: `scripts\build.ps1` ran all 269 tests in 29.676 s and built `dist\HWIdentitySandbox.exe` (14,996,682 bytes, 14.3 MB, version 1.5.0, unsigned).
- `--version` returns `Hardware Identity Sandbox 1.5.0`. Headless `--mock-inventory --diagnostics --report-out` exits 0 and includes `Passphrase backup encryption: available (self-test ok)`, `Backup encryption: off; passphrase encryption: available; checksum: SHA-256` and the vTPM readiness detail. `ruff --select F,E9` passes.
- New `docs/SIGNING.md` records signing options (SignPath Foundation, Certum OSS, Azure Trusted Signing, Store/MSIX) and states that the build is still unsigned.

### Audit fixes

- Interrupted passphrase-encrypted cleanup recovery: clean writes a small per-file `journal.jsonl` entry after each moved file. If the process stops before the cleanup finishes, the next start promotes the moved files to a completed, restorable passphrase backup instead of a hidden `needs_attention` folder. Files that were never moved stay in place. Without a journal line the backup is still restorable and reports as legacy.
- Empty files (0 bytes) now encrypt, clean, verify and restore with passphrase and DPAPI encryption. Earlier builds reported `Cannot encrypt empty backup data` for them.
- The passphrase field is cleared after a finished cleanup; the passphrase is never kept in the entry, settings or logs.
- `mock_cleaner_paths()` now refuses a data folder outside a unique system-temp folder itself, before it creates any directory, and an unused payload-size constant was removed.
- GUI startup no longer renders the Diagnostics report until the Diagnostics page is opened. The report runs the passphrase encryption self-test, which loads `cryptography`; deferring it removes about 38 MB and 350 ms from GUI startup. Actions that update diagnostics still render it when the page is visible.
- Documentation corrections: the real-host Clean confirmation dialog was not shown in the packaged app (fixture mode skips it; real-Tk tests cover it); the native Yes/No dialog inspected in the packaged app was the Restore confirmation.

### Performance (same 4,001-file fixture and script as 1.4.0; final build after audit fixes)

- Scan: 709.1 ms (1.4.0: 693.8 ms). Cleanup + backup: 3,335.8 ms (2,546.5 ms). Restore: 4,155.1 ms (3,656.1 ms). Clean and restore are slower than 1.4.0 because every clean writes a per-file journal record and every clean/restore reads each file for SHA-256; these are real costs, recorded as measured.
- Packaged GUI ready 666.6 ms (1.4.0: 717.1 ms), GUI peak 44.3 MB (47.5 MB), headless diagnostics 1,283.2 ms / 71.5 MB (897.0 ms / 36.7 MB), executable 14.3 MB (10.6 MB). Deferring the diagnostics render until its page opens removed the startup and memory regression. Headless diagnostics is still slower and uses more memory because it runs the encryption self-test, and the executable is larger because it bundles `cryptography`.
- Earlier 1.5.0 measurements before these fixes (scan 933.9 ms, clean 3,581.7 ms, restore 5,489.4 ms, GUI ready 1,023.5 ms, GUI peak 82.6 MB, headless 1,411.2 ms / 71.6 MB) are superseded by the final numbers above.

### Known limits in 1.5.0

- Passphrase encryption uses scrypt and AES-GCM but does not add a password-strength meter; anyone with the passphrase can decrypt the backup. Saved-profile backups do not support passphrases. The executable is unsigned.
- Passphrase encryption derives a separate scrypt key per file (about 40-50 ms per file on the development PC); a passphrase clean, restore or verify of thousands of files takes minutes. Benchmarks measure unencrypted backups only.
- A single backup file is read fully into memory during encryption/decryption; very large backup files are not supported.
- Verify all accepts one passphrase. A backup created with a different passphrase counts as failed, not locked.
- Clean and restore are slower than 1.4.0 as measured above (SHA-256 reads and the per-file journal). Headless diagnostics is slower and larger because it runs the encryption self-test, and the executable grew from 10.6 MB to 14.3 MB because of `cryptography`.
- Cancellation applies between files. A single file move or hash cannot be interrupted mid-step; encryption of a single very large file is not cancellable.
- Real Hyper-V/vTPM execution, real non-100% DPI by eye, and real game-layout variants beyond isolated fixtures remain unverified. Hyper-V and install tests are mocked or fixture-based.
- The 1.3.0 incident disclosure is unchanged and preserved below and in the QA report.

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
## 1.6.1 - 2026-12-30

Lifecycle review and truthful scope correction. Identity profiles are now explicitly documented and labelled as **simulated app data only**; the app does not create an isolated VM or OS environment.

### Lifecycle verification and fixes

- Verified the Cleaner independently with `scripts/verify_lifecycles.py`: child processes clean and restore 14 isolated fixture files; an external parent process checks every SHA-256 hash. All 14 backup files matched the removed files; restore returned byte-identical files; protected files stayed intact; a tampered backup file was refused with intact files restored byte-identically and the damaged backup kept; the operation stopped after the child process exited.
- Confirmed temporary simulated profile storage is discarded on process close/restart and persistent simulated profile storage is kept and reloaded across separate processes. This covers app storage only; it is not evidence of a virtualised hardware identity.
- Added `docs/LIFECYCLE_VERIFICATION.md` with the method, measured results, function classification (fully implemented / simulated / unsupported / unverified) and reasons a real isolated environment was not added.
- Updated README with a **Function status** table and corrected the overview, identity section, risks, troubleshooting and backup wording. Cleaner restore is explicitly per file.
- UI: Identity Sandbox card now shows `SIMULATION ONLY — NO VM OR OS ISOLATION` and states that games and Windows do not see the values. Buttons are **Activate Temporary Profile** / **Activate Persistent Profile**. Identity results use the status **Simulated only** with a Scope row and simulation/export warnings. **End session** replaces **Close environment**; Profiles & Backups and Advanced Workspace/session wording now describes simulated app profiles, not an isolated environment.
- Persistent warning body now says the app creates no VM or isolated OS, frames compatibility/licensing/authentication/virtualization/data-loss/restart/backup/ToS limits as applying to later use of an exported profile in a Hyper-V VM, and states that Hyper-V export is unverified and applies only static MAC addresses and vTPM to an empty VM.
- Fixed clipped sidebar status (`SIMULATION ACTIVE` / `SIMULATION ENDED`), warning subtitle wording, legacy page prompts and UI tests.

### Verification and build

- Full suite: **279 tests pass** (`Ran 279 tests in 43.019s` in the final build). `ruff check src tests scripts --select F,E9` passes.
- `scripts/verify_lifecycles.py` exits 0 with 4 checks passing (3 Cleaner file checks, 1 simulated profile storage check).
- Final build: `dist\HWIdentitySandbox.exe` 15,193,639 bytes (14.5 MB), version 1.6.1, SHA-256 `705009becf7f5c793c7cd5aa1fe976e04799d1a256641da9cf394c7a42c8095f`. Archive `dist\HWIdentitySandbox-1.6.1-win64.zip` 14,903,165 bytes, SHA-256 `3251e5ef145ef4d35578ed84c0e08fa7ac7f01badc8a531a9ba8e2a4bdf6a8e2`. Packaged exe copied outside the project: `--version` printed `Hardware Identity Sandbox 1.6.1`; headless diagnostics exited 0 with frozen build mode and passphrase backup self-test OK.
- Screenshots in `docs/screenshots/` were recaptured from the 1.6.1 packaged exe in mock mode. They show the new simulation labels, warning text, result scope and session wording.

### Known limitations

- Temporary and persistent identity profiles are **simulated functionality**. No isolated environment is created, so identity effects cannot be observed by Windows, games or independent OS diagnostic tools. A real isolated environment is **unsupported** in this app and would need Hyper-V on Windows Pro/Enterprise/Education with administrator rights and a guest OS.
- Hyper-V provisioning export is export-only and unverified; it does not apply serial numbers, SMBIOS UUID, machine ID or computer name inside a guest OS.
- No GitHub release was published: no remote or credentials are configured in this workspace.
- The attached mockup and ROB RUN artwork are still unavailable; bundled covers are original placeholders.
