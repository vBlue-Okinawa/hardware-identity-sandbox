# AGENTS.md

Operating guide for AI coding agents in the Hardware Identity Sandbox project.

## What this project is

A standalone Windows Tkinter app with a real Game Cleaner and simulated hardware-profile records. It shows real physical identifiers in read-only mode, generates simulated profiles as app data only, manages temporary and saved simulated profiles with checksummed automatic backups, checks compatibility, and exports an optional Hyper-V vTPM provisioning bundle. It does not create a VM or isolate an OS; games and Windows do not see simulated values. The Cleaner tab handles Rust, Robrun (ROB RUN) and sandbox leftover cleanup with backups and restore. Shared backup retention limits and custom game paths live in `<data_dir>/settings.json`. Runtime is Python 3.12 standard library, the pinned `cryptography==51.0.1` package for optional passphrase backup encryption, and Windows PowerShell for read-only queries.

Read `README.md`, then `docs/AI_HANDOVER.md`, `docs/ARCHITECTURE.md`, `docs/CLEANER.md` and `docs/QA_REPORT.md` before changes.

## Commands

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1        # tests + exe + ZIP + README.txt + SHA256SUMS.txt
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1         # tests only
.venv\Scripts\python.exe scripts\benchmark.py                              # cleaner + packaged app benchmark
.\dist\HWIdentitySandbox.exe --mock-inventory --data-dir "$env:TEMP\hwis-demo"
# Safe packaged-exe Cleaner UI test (fixture folders stay inside the temp data folder):
.\dist\HWIdentitySandbox.exe --mock-inventory --mock-cleaner --data-dir "$env:TEMP\hwis-mock\data"
```

From Git Bash:

```bash
PYTHONPATH=src .venv/Scripts/python.exe -m unittest discover -s tests -v
PYTHONPATH=src .venv/Scripts/python.exe -m hw_identity_sandbox --diagnostics --mock-inventory --data-dir .verify-data
```

Use `.venv` (Python 3.12, PyInstaller 6.22.3). Remove temporary data folders after use.

## Hard rules

- Do not modify host firmware, SMBIOS, disk firmware, boot configuration, registry identity values, host MAC addresses or the physical TPM.
- Do not add drivers, injection, WMI-provider replacement, kernel patching, host-wide spoofing, security-control bypasses, licensing/activation tampering or anti-cheat evasion.
- Never describe temporary or persistent identity profiles as a working isolated environment or as visible to games/Windows. They are simulated app records. Keep the `SIMULATION ONLY — NO VM OR OS ISOLATION` label, `Simulated only` result status, Scope row and export warnings. Run `scripts/verify_lifecycles.py` after Cleaner or session-storage changes.
- The app never executes exported scripts or Hyper-V commands. Export writes files only.
- Keep logs, reports, tests, docs and screenshots free of raw physical identifiers. Use `--mock-inventory` for screenshots and demos.
- Do not run real VM/certificate/network changes without the user's explicit request on a suitable test host.
- Do not touch the unrelated `rust-monitor/` folder.
- GitHub maintenance is a standing requirement from the user (see GitHub workflow below). Do not force-push, delete or move tags/releases, or change repository visibility without explicit user confirmation.

## Architecture in one breath

`ui/app.py` hosts the advanced windows; `ui/flow.py` (`FlowMixin`) adds the primary game-first pages (home, game, progress, result, manage) on the dark theme. `ui/app.py` calls `service.py` (`SandboxService`). The service owns environment active/stopped state, the current profile, dirty state, saved cache, and delegates to `store.py` (atomic JSON, temp session, instance lock), `generator.py`, `inventory.py` / `capabilities.py` (read-only PowerShell providers), `compatibility.py`, `provisioning.py` and `diagnostics.py`. Models and validation are in `models.py`. `cleaner/` (`CleanerService`) owns targeted scanning, allow-listed cleanup rules, transactional backups, restore and interrupted-cleanup recovery. The PyInstaller entry is `packaging/launcher.py`; `HWIdentitySandbox.spec` points to it.

## Invariants

- Temporary profiles live only in `session/session.json` and expire on restart, shutdown, app close or stale-session recovery. Saved profiles live in `profiles/<uuid>.json` and persist.
- Before `save_current` overwrites a saved profile or `delete_saved` removes it, `ProfileStore.backup_saved` writes a backup in `profile-backups/<id>.json` with `profile_sha256`. If that backup fails, the edit save or delete aborts and the library copy stays unchanged. `restore_profile_backup` checks the checksum, backs up any replaced version first, writes atomically, then removes only the used backup file. Legacy backups without a checksum stay readable and are marked unverified. Backups stay out of `profiles/*.json` scanning and Cleaner rules.
- Shared backup policy (`BackupPolicy`: age days, count, total MB; 0 disables one limit; newest always kept) lives in `settings.json`. Backups prune after create, restore and cleanup and when policy is updated or **Remove expired now** is used; the Backups dialog calls the service APIs for selected restore/delete, verification, policy update and immediate pruning. Restore defers pruning until after the restored profile is written. Custom Rust/Robrun install paths come from the same settings file and must contain install markers (`RustClient.exe`/`RustClient_Data`; Robrun exe/`_Data`). Invalid settings fall back to defaults with a warning.
- `service.session` must stay in sync with the store after temp saves/removals. `save_temporary` returns the updated session; call `_reload_session_locked()` after removal.
- `service.close()` must stay idempotent and must close log handlers and release the instance lock.
- Corrupt profile/session files are quarantined (`.corrupt-<stamp>`), not deleted.
- Cleaner cleanup must only target files under current allow-listed rule roots matching rule patterns; never arbitrary paths, saved profiles, configs, saves, credentials, anti-cheat folders or symlinks. Restore never overwrites an existing file. Validated install rules are non-recursive: Rust root `output_log*.txt`, `<Rust install>\temp` media files, Robrun `LocalLow\Kefir\<variant>` logs.
- Cleaner backups: manifest `state: in_progress` is written before moves; `completed` after success; `in_progress` manifests are rolled back on next start/scan, except `encryption: passphrase` manifests. Passphrase cleanups append one JSON line per moved file to `<txn>/journal.jsonl` after the move; on recovery `_promote_interrupted_passphrase_locked` promotes moved files to a completed, restorable backup (never-moved files stay in place; items without a journal line remain restorable and verify as legacy). The successful clean removes `journal.jsonl`. Restore writes `state: restoring` before the first file; interrupted restores are reconciled on next start/scan (remaining files stay in the backup, finished restores become `restored`, missing backup plus missing destination becomes `needs_attention`) and leftover `*.restore-part` files are removed. New backups store a per-file SHA-256 (plaintext) and optional DPAPI (`HWIS-ENC1`) or passphrase (`HWIS-ENC2`) encryption; restore checks size and SHA-256 and removes the transaction folder when fully restored. Legacy size-only backups and items without a checksum stay readable. Backups share the retention policy; backups from another isolation boundary or with paths outside the current boundary are never restored, pruned or deleted.
- UI cleaner workers must never call Tk directly; use `_start_cleaner_job` + queue. UI tests must collect Tk objects on the main thread after destroying a window (`del app; gc.collect()`), so a worker thread never runs `tkinter.Variable.__del__` and blocks on Tcl.
- Fixture, benchmark or audit use of `CleanerService(env=...)` is isolated mode: it must also pass `registry_reader` (an empty/fake registry), the data folder and every environment root must share one unique narrow boundary inside the system temporary folder, and every rule/detected install/custom path/backup target must stay inside it. Broad or mixed roots raise `IsolationError` before the store is created. Never call `clean()` on a plan made with the real registry outside an explicit user request. Real-host cleaning requires `confirm_real_host=True` and refuses a backup folder inside the system temp folder (temporary cleanup could delete real-file backups).
- Never write ad-hoc scripts that construct `CleanerService` with real registry access, call `clean()`, or clean/restore/delete against real game installations. Automated audits must use temporary fixtures, fake providers, and `unittest` suites only. The 1.3.0 audit loss of 102 real Rust log/cache files must stay disclosed in `docs/QA_REPORT.md`, `docs/AI_HANDOVER.md`, `docs/CLEANER.md` and `CHANGELOG.md`.
- Optional backup encryption lives in `backup_crypto.py`: Windows DPAPI (`HWIS-ENC1`, per user/computer, also used for saved-profile backups) or portable passphrase encryption (`HWIS-ENC2`, scrypt N=32768 r=8 p=1 + AES-256-GCM via `cryptography`, header authenticated as AAD). Passphrases are never stored; new passphrases need at least 8 characters. Restore/verify check the passphrase on the first encrypted file before writing a checkpoint or changing the manifest, so a wrong passphrase fails once and leaves the backup `completed`. Empty (0-byte) files encrypt and decrypt with both backends. The UI clears the passphrase entry after a finished cleanup. Do not write unencrypted data when `encrypt_backups` is on; fail closed with a clear error if the backend is unavailable.
- Cancellation: scan, cleanup, restore and verification accept `cancel_event`; delete stays atomic and uncancellable. Cleanup cancels between files and rolls back already moved files. Restore cancels between files, keeps restored files restored, removes them from the backup and reports remaining files. Never interrupt a single file move/hash mid-step. UI Cancel button is enabled only for cancellable jobs.
- `--mock-cleaner` (development/testing only) uses `cleaner/fixture.py`: synthetic Rust/Robrun files under `<data_dir>/fixture-env`, isolated Cleaner boundary = the parent of `--data-dir`. CLI and `mock_cleaner_paths()` refuse it unless `--data-dir` is inside a unique folder below the system temp folder (for example `%TEMP%\hwis-mock\data`). Never loosen this boundary or point it at a real data folder.
- TPM config is a plan only: `hyper-v`, version `2.0`, `certificate` key protector. No host-TPM path.
- Export bundle is exactly `profile.json`, `provision-hyperv.ps1`, `README.txt`; script is ASCII and parse-tested, never executed by tests.
- The primary flow is game -> function -> identity profile (when applicable) -> progress -> result, with management pages for Profiles, Backups and Settings. Persistent profile activation must always pass `_show_persistent_warning` and cannot be bypassed; the Continue button is disabled until `_persistent_ack_var` is true. Cleaner and Identity Sandbox never run each other. Bundle assets live in `src/hw_identity_sandbox/ui/assets/<game>/{card,banner,logo}@{1x,1.25x,1.5x,1.75x,2x}.png` (game ids `robrun`, `rust`; generated by `scripts/generate_artwork.py`, Rust logo source in `scripts/artwork_sources/rust_logo.png`) and must stay bundled by `HWIdentitySandbox.spec`. Application icon: `src/hw_identity_sandbox/resources/app.ico`, generated by development-only `scripts/generate_icon.py`, embedded as the exe icon resource (`HWIdentitySandbox.spec` `EXE(icon=...)`), bundled as data for the Tk window icon (`ui/app.py` `_resource_path`), and checked by a test. Primary UI modules: `ui/flow.py` (pages and flow), `ui/widgets.py` (`RoundedCard`), `ui/icons.py` (canvas icons), `ui/app.py` (custom chrome, footer, legacy pages). Keep progress honest: Cleaner is indeterminate while scanning and determinate only from real `done/total`; identity operations are indeterminate; stages are real step markers; no fabricated percentages or success.
- Diagnostic reports and logs never include raw physical or simulated identifier values. The GUI renders diagnostics only on the Diagnostics page so `cryptography` is not loaded at startup; `_show_page("diagnostics")` renders the current report.

## GitHub workflow (standing requirement)

GitHub is the permanent repository for this project. Treat GitHub maintenance, version management, documentation, changelog updates and release preparation as routine work for every development assignment; the user must not need to ask for them each time.

- **Repository:** `https://github.com/vBlue-Okinawa/hardware-identity-sandbox` (owner `vBlue-Okinawa`, default branch `master`, currently **PUBLIC**). Confirm visibility with the user before any change to public or private visibility; do not change visibility on your own. Public release downloads need no GitHub account.
- **Authentication:** the official GitHub CLI (`gh`) is installed at `C:/Users/vblue/AppData/Local/Programs/GitHub CLI/gh.exe` and its folder was added to the user PATH. Use `gh` (or the full path if a shell has an old PATH). Login is stored in the Windows keyring for `vBlue-Okinawa`; never read, print, commit or extract tokens, browser credentials, passwords or session data. If auth is missing, run the official device flow (`gh auth login --hostname github.com --git-protocol https --web`) and ask the user only to approve the one-time code in the browser.
- **Commit identity:** this repository uses local `user.name=vBlue-Okinawa` and `user.email=173771349+vBlue-Okinawa@users.noreply.github.com`. Preserve existing history; never force-push or rewrite public commits. Never commit `dist/`, `build/`, `.venv/`, data folders, logs, tokens or personal paths. Audit tracked files and history for secrets/personal data before publishing.

For every update, improvement, bug fix or visual refinement:

1. Implement the requested change without unrelated redesigns or features.
2. Run relevant tests, lint and audit checks. For UI changes, inspect the real window/captures at 100% and common DPI scales; state what was not viewed.
3. Update `CHANGELOG.md` under the new version.
4. Update applicable docs (`README.md`, `docs/ARCHITECTURE.md`, `docs/TESTING.md`, `docs/CLEANER.md`, `docs/QA_REPORT.md`, `docs/AI_HANDOVER.md`), README screenshots, known limitations and verification claims.
5. Increment the application version in `src/hw_identity_sandbox/__init__.py`, `packaging/version_info.txt` and `pyproject.toml` when the application changes. Do not invent a new version for docs-only maintenance.
6. Make meaningful Git commits that explain why; keep generated artifacts out of Git.
7. Push verified commits to `origin master` (`git push origin master`).
8. For application changes, rebuild the executable with `scripts/build.ps1` (which runs the test suite first).
9. Prepare distribution files in `dist/`: `HWIdentitySandbox.exe`, `dist/README.txt`, `dist/HWIdentitySandbox-<version>-win64.zip` (exe + README.txt only) and `dist/SHA256SUMS.txt` with LF line endings. `scripts/build.ps1` generates `README.txt`, the versioned ZIP and `SHA256SUMS.txt` automatically after every successful build through `scripts/package_dist.py`; the README text comes from `packaging/README.dist.txt` with the app version from `src/hw_identity_sandbox/__init__.py`. To rebuild only the package files from an existing `dist/HWIdentitySandbox.exe`, run `.venv\Scripts\python.exe scripts\package_dist.py`. Remove the previous version's ZIP only after the new release is verified; keep the new assets for release upload.
10. Create a new release only when the changes warrant it and all checks pass. Use an annotated tag `v<version>` on the verified commit, push the tag, and publish with `gh release create v<version> ... --verify-tag` with accurate release notes, testing limits and SHA-256 values. Never publish broken, incomplete or unverified builds as a stable release. Never delete, overwrite or force-move an existing release tag. Minor changes may be committed and pushed without a release.
11. Verify the published release: check `releases/latest`, download assets with `gh release download v<version> --dir <temp>`, run `sha256sum -c SHA256SUMS.txt`, confirm byte-for-byte matches with local `dist/` files, and confirm the release is neither draft nor prerelease. Remove temporary folders afterwards.

Workflow commands (Git Bash):

```bash
GH="C:/Users/vblue/AppData/Local/Programs/GitHub CLI/gh.exe"
git push origin master
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/build.ps1
"$GH" release create v<version> dist/HWIdentitySandbox.exe dist/HWIdentitySandbox-<version>-win64.zip dist/SHA256SUMS.txt --title "Hardware Identity Sandbox <version>" --notes-file <notes.md> --verify-tag
"$GH" release download v<version> --dir "$TEMP/hwis-release-verify"
```

Keep the repository presentation current: README with screenshots, download and usage steps, system requirements, known limitations, security/privacy notes, bug-reporting instructions, changelog, previous releases and clearly named release assets. Preserve previous releases and history.

## Checks for a change

- Run the smallest relevant tests, then `scripts\test.ps1` or `scripts\build.ps1` when runtime code changes.
- For UI changes, inspect the real built window; do not claim visual correctness without viewing it.
- Update `README.md`, `docs/ARCHITECTURE.md`, `docs/TESTING.md`, `docs/CLEANER.md`, `docs/QA_REPORT.md` and `docs/AI_HANDOVER.md` when behavior, structure, checks or gaps change.
- Never run destructive cleaner tests against real game installations; always use temporary fixture folders. No Revo comparison claim without a measured test.
- Hyper-V vTPM execution is still unverified on this Windows 11 Home development machine. Keep that caveat unless it is tested on a Hyper-V-capable host and recorded. Readiness requires the running service, all 10 cmdlets (including `New-SelfSignedCertificate`), Windows 10 or newer and explicit CPU virtualization/SLAT availability.
- See `CHANGELOG.md` for version history; current version is 1.8.1.
- Run the real-Tk UI smoke tests and the 150% layout test for UI changes; a dialog that was not viewed in the built window must be reported as not visually inspected.
