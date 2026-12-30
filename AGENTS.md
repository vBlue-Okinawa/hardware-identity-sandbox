# AGENTS.md

Operating guide for AI coding agents in the Hardware Identity Sandbox project.

## What this project is

A standalone Windows Tkinter app for hardware-identity testing with an integrated Game Cleaner. It shows real physical identifiers in read-only mode, generates isolated simulated profiles, manages temporary and saved profiles with automatic backups before saved-profile edits and deletion, checks compatibility, and exports an optional Hyper-V vTPM provisioning bundle. The Cleaner tab handles Rust, Robrun (ROB RUN) and sandbox leftover cleanup with backups and restore. Runtime is Python standard library only plus Windows PowerShell for read-only queries.

Read `README.md`, then `docs/AI_HANDOVER.md`, `docs/ARCHITECTURE.md`, `docs/CLEANER.md` and `docs/QA_REPORT.md` before changes.

## Commands

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1        # tests + dist\HWIdentitySandbox.exe
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\test.ps1         # tests only
.venv\Scripts\python.exe scripts\benchmark.py                              # cleaner + packaged app benchmark
.\dist\HWIdentitySandbox.exe --mock-inventory --data-dir "$env:TEMP\hwis-demo"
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
- The app never executes exported scripts or Hyper-V commands. Export writes files only.
- Keep logs, reports, tests, docs and screenshots free of raw physical identifiers. Use `--mock-inventory` for screenshots and demos.
- Do not run real VM/certificate/network changes without the user's explicit request on a suitable test host.
- Do not touch the unrelated `rust-monitor/` folder.
- Do not commit, push or publish unless asked.

## Architecture in one breath

`ui/app.py` is thin and calls `service.py` (`SandboxService`). The service owns environment active/stopped state, the current profile, dirty state, saved cache, and delegates to `store.py` (atomic JSON, temp session, instance lock), `generator.py`, `inventory.py` / `capabilities.py` (read-only PowerShell providers), `compatibility.py`, `provisioning.py` and `diagnostics.py`. Models and validation are in `models.py`. `cleaner/` (`CleanerService`) owns targeted scanning, allow-listed cleanup rules, transactional backups, restore and interrupted-cleanup recovery. The PyInstaller entry is `packaging/launcher.py`; `HWIdentitySandbox.spec` points to it.

## Invariants

- Temporary profiles live only in `session/session.json` and expire on restart, shutdown, app close or stale-session recovery. Saved profiles live in `profiles/<uuid>.json` and persist.
- Before `save_current` overwrites a saved profile or `delete_saved` removes it, `ProfileStore.backup_saved` writes a backup in `profile-backups/<id>.json`. If that backup fails, the edit save or delete aborts and the library copy stays unchanged. `restore_profile_backup` backs up any replaced version first, writes atomically, then removes only the used backup file. Backups stay out of `profiles/*.json` scanning and Cleaner rules.
- `service.session` must stay in sync with the store after temp saves/removals. `save_temporary` returns the updated session; call `_reload_session_locked()` after removal.
- `service.close()` must stay idempotent and must close log handlers and release the instance lock.
- Corrupt profile/session files are quarantined (`.corrupt-<stamp>`), not deleted.
- Cleaner cleanup must only target files under current allow-listed rule roots matching rule patterns; never arbitrary paths, saved profiles, configs, saves, credentials, anti-cheat folders or symlinks. Restore never overwrites an existing file.
- Cleaner backups: manifest `state: in_progress` is written before moves; `completed` after success; `in_progress` manifests are rolled back on next start/scan. UI cleaner workers must never call Tk directly; use `_start_cleaner_job` + queue.
- TPM config is a plan only: `hyper-v`, version `2.0`, `certificate` key protector. No host-TPM path.
- Export bundle is exactly `profile.json`, `provision-hyperv.ps1`, `README.txt`; script is ASCII and parse-tested, never executed by tests.
- Diagnostic reports and logs never include raw physical or simulated identifier values.

## Checks for a change

- Run the smallest relevant tests, then `scripts\test.ps1` or `scripts\build.ps1` when runtime code changes.
- For UI changes, inspect the real built window; do not claim visual correctness without viewing it.
- Update `README.md`, `docs/ARCHITECTURE.md`, `docs/TESTING.md`, `docs/CLEANER.md`, `docs/QA_REPORT.md` and `docs/AI_HANDOVER.md` when behavior, structure, checks or gaps change.
- Never run destructive cleaner tests against real game installations; always use temporary fixture folders. No Revo comparison claim without a measured test.
- Hyper-V vTPM execution is still unverified on this Windows 11 Home development machine. Keep that caveat unless it is tested on a Hyper-V-capable host and recorded.
