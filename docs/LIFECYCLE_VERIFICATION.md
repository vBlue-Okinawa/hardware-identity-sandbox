# Lifecycle verification — version 1.8.1

Date: 2026-12-30. Host: Windows 11 Home (build 26300), AMD64, Python 3.12.10.

Version 1.8.1 is a packaging release (application icon, version resource and standalone build); no Cleaner, profile storage or lifecycle code changed. `PYTHONPATH=src .venv/Scripts/python.exe scripts/verify_lifecycles.py` was re-run on 2026-12-30 and exited 0 with the same results recorded below (cleaner clean/backup with 14 matching SHA-256 files, byte-identical restore in a second process, tamper refusal with backup kept, and simulated profile storage lifecycle across two processes). Version 1.8.0 was a visual refinement with the same unchanged lifecycle results. The sections below retain the full 1.7.0 evidence and classification.
All checks used isolated fixture folders under the system temporary folder. No real game installation, personal file, registry identity value, hardware setting or VM was touched.

## Purpose

This document separates verified behaviour from simulation and unsupported claims for the three advertised functions:

1. Cleaner
2. Temporary identity profile
3. Persistent identity profile

The verification script is `scripts/verify_lifecycles.py`. It runs operations in child processes and checks files and SHA-256 hashes from the parent process. It does not accept a success message, progress result or configuration file as proof.

## Command

```powershell
$env:PYTHONPATH = "src"
.\.venv\Scripts\python.exe scripts\verify_lifecycles.py
```

## Measured results (version 1.7.0)

The script was re-run for 1.7.0 and exited 0 with the same checks and results. The 1.7.0 UI redesign does not change the Cleaner or profile storage backends.

The script exited 0 and reported these checks:

- `cleaner_clean_and_backup`: **pass**. A child process cleaned 14 synthetic Rust and Robrun fixture files. The parent compared file hashes before and after: all 14 removed files matched the 14 files in the backup folder byte-for-byte. Protected fixture files (executables, keep/config files, unrelated crash dump, fixture marker) stayed in place. No surviving file changed. After a 0.6 s wait with the child process already exited, nothing changed: the operation is one-shot and does not require the app to stay open.
- `cleaner_restore`: **pass**. A second child process restored the backup. All 14 files returned with byte-identical SHA-256 hashes. The completed transaction folder was removed. Protected files were unchanged.
- `cleaner_tamper_refused`: **pass**. After a clean, one byte of one backup file was changed and restore ran in a child process. Restore reported failure for the damaged file. Every restored intact file was byte-identical; the damaged backup and remaining backup files stayed on disk; `verify_backups()` reported the failure. Restore is per file, so intact files can be restored while the damaged file is skipped and reported. Use **Verify all** before restoring if all-or-nothing detection is wanted.
- `profile_storage_lifecycle`: **pass, simulated data only**. A child process created a temporary simulated profile and a persistent simulated profile, then closed. A second process opened the same data folder: the temporary profile was gone, `discarded_at_startup` was 0 because the first process closed normally, the temporary session file was absent, and the persistent profile file was unchanged and reloaded into the app workspace. This proves the storage lifecycle only.

## Function classification

| Function | Classification | Evidence and limits |
|---|---|---|
| Cleaner | **Fully implemented** (file engine) | Verified above with independent filesystem and hash checks and cross-process restore. Automated tests never run it against real game folders. A real-host run needs explicit confirmation and a non-temp data folder. |
| Temporary identity profile | **Simulated functionality** (storage lifecycle implemented) | Session-only simulated record is discarded on session end, app close or stale-session recovery. There is **no isolated environment**, and Windows, games and independent OS diagnostic tools cannot observe the simulated values. |
| Persistent identity profile | **Simulated functionality** (storage lifecycle implemented) | Record is saved and reloaded across app restarts; acknowledgement warning blocks activation without the checkbox. There is **no VM or isolated OS** where the identity would take effect. |
| Real isolated hardware environment | **Unsupported** | This app does not create, start or manage virtual machines or guest operating systems. Hyper-V needs Windows Pro/Enterprise/Education, administrator rights and a guest OS; this host is Windows 11 Home. |
| Hyper-V provisioning script export | **Export-only, unverified** | Script syntax was parsed. It was not executed. It applies only static MAC addresses and optional vTPM to a new empty Gen 2 VM; it does not apply board serial, SMBIOS UUID, storage serials, machine ID or computer name in a guest OS. |
| "Identity effects observable inside the environment" | **Not delivered** | No isolated runtime exists, so no independent diagnostic tool inside an environment can observe a temporary or persistent profile identity. The interface and README now state this openly. |

## Why a real isolated environment was not added

A real isolated hardware identity needs a virtual machine (for example Hyper-V) or kernel/firmware-level interception. On this host, Hyper-V is not available (Windows 11 Home, no vmms, missing cmdlets), and the product constraints forbid drivers, host-wide spoofing, host identifier changes and automatic VM/network/certificate changes. Bundling a hypervisor and guest OS would also break the lightweight single-executable design and would still require administrator rights and a large download. The supported scope is therefore: real Cleaner plus simulated identity records and an export-only Hyper-V script. The app does not present the simulated profiles as a working isolated environment.

## Remaining unverified items

- Real Hyper-V execution of `provision-hyperv.ps1` (VM creation, static MACs, vTPM, certificate protector). Needs a Hyper-V-capable test host.
- Real-host Cleaner run against actual game installations (intentionally not done by automated tests).
- A full guest OS diagnostic run to confirm that MAC and vTPM changes appear inside a newly created VM.
- Non-100% DPI by eye; covered only by the automated 150% layout test.
