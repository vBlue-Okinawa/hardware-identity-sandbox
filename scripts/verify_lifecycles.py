"""Independent lifecycle verification for Hardware Identity Sandbox.

This script uses only isolated fixture folders under the system temp folder.
It checks observable filesystem results and real process exits, not only
service messages:

1. Cleaner: run one clean in a child process, inspect removed files, backup
   hashes and protected files from the parent, confirm the operation stops,
   then restore in another child process and verify byte-identical files.
2. Cleaner tamper check: damage one backup file and confirm restore refuses it.
3. Profile storage: create a persistent and a temporary simulated profile in
   one process, close it, then open a new process and check what remains.

The profile check verifies app storage only. It does not prove a virtualised
hardware identity because the identity feature is a simulation (no VM or OS
isolation is started by this app).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SRC = PROJECT_ROOT / "src"
for entry in (str(SRC), str(Path(__file__).resolve().parent)):
    if entry not in sys.path:
        sys.path.insert(0, entry)


def snapshot(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    if not root.exists():
        return result
    for current, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(current, d))]
        for name in files:
            path = Path(current) / name
            if path.is_file():
                result[path.relative_to(root).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return result


def run_phase(base: Path, phase: str) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    return subprocess.run(
        [sys.executable, str(Path(__file__).resolve()), "--phase", phase, "--base", str(base)],
        capture_output=True,
        text=True,
        timeout=120,
        env=env,
    )


# ----------------------------------------------------------------- child phases
def phase_clean(base: Path, data_dir: Path) -> int:
    from hw_identity_sandbox.cleaner import GROUP_ROBRUN, GROUP_RUST, create_mock_cleaner

    cleaner = create_mock_cleaner(data_dir)
    plan = cleaner.scan()
    result = cleaner.clean(plan, [GROUP_RUST, GROUP_ROBRUN])
    print(json.dumps({"backup_id": result.backup_id, "files": result.file_count}))
    return 0


def phase_restore(base: Path, data_dir: Path, backup_id: str | None) -> int:
    from hw_identity_sandbox.cleaner import CleanerError, create_mock_cleaner

    cleaner = create_mock_cleaner(data_dir)
    try:
        result = cleaner.restore_backup(backup_id)
    except CleanerError as exc:
        print(json.dumps({"restored": False, "message": str(exc)}))
        return 3
    print(json.dumps({"restored": bool(result.ok)}))
    return 0 if result.ok else 4


def phase_profile_session(base: Path) -> int:
    from hw_identity_sandbox.capabilities import MockCapabilityProvider
    from hw_identity_sandbox.inventory import MockInventoryProvider
    from hw_identity_sandbox.service import SandboxService

    data_dir = base / "profile-data"
    service = SandboxService(
        data_dir,
        inventory_provider=MockInventoryProvider(),
        capability_provider=MockCapabilityProvider(hyperv_service="NotInstalled"),
    )
    service.start()
    temporary = service.generate_profile()
    persistent = service.save_current()
    second_temporary = service.generate_profile()
    print(
        json.dumps(
            {
                "persistent_id": persistent.profile_id,
                "temporary_id": second_temporary.profile_id,
                "first_temporary_id": temporary.profile_id,
            }
        )
    )
    service.close()
    return 0


def phase_profile_reopen(base: Path, persistent_id: str) -> int:
    from hw_identity_sandbox.capabilities import MockCapabilityProvider
    from hw_identity_sandbox.inventory import MockInventoryProvider
    from hw_identity_sandbox.service import SandboxService

    data_dir = base / "profile-data"
    service = SandboxService(
        data_dir,
        inventory_provider=MockInventoryProvider(),
        capability_provider=MockCapabilityProvider(hyperv_service="NotInstalled"),
    )
    result = service.start()
    ids = [profile.profile_id for profile in service.saved_profiles]
    profile = service.load_saved(persistent_id)
    print(
        json.dumps(
            {
                "saved_ids": ids,
                "discarded_at_startup": result.discarded,
                "temporary_count": service.temporary_count,
                "current_id": profile.profile_id if profile else None,
            }
        )
    )
    service.close()
    return 0


def run_child(base: Path, phase: str, extra: list[str] | None = None, data_dir: Path | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env["PYTHONPATH"] = str(SRC)
    command = [sys.executable, str(Path(__file__).resolve()), "--phase", phase, "--base", str(base)]
    if data_dir is not None:
        command.extend(["--data-dir", str(data_dir)])
    command.extend(extra or [])
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        timeout=180,
        env=env,
    )


def verify_cleaner(base: Path, checks: list[dict]) -> None:
    from hw_identity_sandbox.cleaner.fixture import mock_cleaner_paths

    data_dir = base / "data"
    fixture_root, _env = mock_cleaner_paths(data_dir)
    before = snapshot(fixture_root)

    proc = run_child(base, "clean", data_dir=data_dir)
    assert proc.returncode == 0, proc.stderr
    payload = json.loads(proc.stdout.strip().splitlines()[-1])
    backup_id = payload["backup_id"]

    after = snapshot(fixture_root)
    removed = {path: digest for path, digest in before.items() if path not in after}
    remaining = {path: digest for path, digest in before.items() if path in after}
    changed = {path for path, digest in remaining.items() if after[path] != digest}
    assert removed, "clean removed no fixture files"
    assert not changed, f"clean changed surviving files: {sorted(changed)}"

    protected_names = {
        "RustClient.exe",
        "important.dat",
        "keep.ini",
        "keep.cfg",
        "keep.bin",
        "other_app.dmp",
        "RobRun.exe",
        "settings.ini",
        "prefs.json",
        "settings.dat",
        ".seeded",
    }
    surviving_names = {Path(path).name for path in after}
    assert protected_names <= surviving_names, f"protected fixture files missing: {protected_names - surviving_names}"
    # Only fixture temporary/log/cache/dump files were removed; no config or save files.
    removed_names = {Path(path).name.lower() for path in removed}
    forbidden_fragments = ("keep", "important", "settings", "prefs", "config", "save", "exe")
    assert not any(fragment in name for name in removed_names for fragment in forbidden_fragments), removed_names

    transactions = list((data_dir / "cleaner" / "transactions").glob(backup_id))
    assert len(transactions) == 1, "transaction folder missing"
    backup_hashes = []
    for path in sorted((transactions[0] / "files").rglob("*")):
        if path.is_file():
            backup_hashes.append(hashlib.sha256(path.read_bytes()).hexdigest())
    assert sorted(backup_hashes) == sorted(removed.values()), "backup bytes do not match removed files"
    checks.append(
        {
            "name": "cleaner_clean_and_backup",
            "ok": True,
            "detail": f"{len(removed)} fixture files removed in a child process; {len(backup_hashes)} backup files match original SHA-256; protected files intact; no change to surviving files",
        }
    )

    # One-shot check: wait after the child process has exited; cleaned files must stay gone.
    time.sleep(0.6)
    assert snapshot(fixture_root) == after, "fixture changed after the cleaner process exited"

    restore_proc = run_child(base, "restore", ["--backup-id", backup_id], data_dir=data_dir)
    assert restore_proc.returncode == 0, restore_proc.stdout + restore_proc.stderr
    restored = snapshot(fixture_root)
    assert restored == before, "restore did not bring back byte-identical fixture files"
    assert not transactions[0].exists(), "restored transaction folder was not removed"
    checks.append(
        {
            "name": "cleaner_restore",
            "ok": True,
            "detail": f"second child process restored all {len(removed)} files byte-identically; backup removed after success; protected files unchanged",
        }
    )


def verify_cleaner_tamper(base: Path, checks: list[dict]) -> None:
    from hw_identity_sandbox.cleaner.fixture import mock_cleaner_paths

    data_dir = base / "tamper-data"
    fixture_root, _env = mock_cleaner_paths(data_dir)
    before = snapshot(fixture_root)
    proc = run_child(base, "clean", data_dir=data_dir)
    assert proc.returncode == 0, proc.stderr
    backup_id = json.loads(proc.stdout.strip().splitlines()[-1])["backup_id"]
    after = snapshot(fixture_root)
    removed = {path: digest for path, digest in before.items() if path not in after}
    assert removed

    txn = data_dir / "cleaner" / "transactions" / backup_id
    backup_file = next(path for path in sorted((txn / "files").rglob("*")) if path.is_file())
    data = bytearray(backup_file.read_bytes())
    data[0] ^= 0xFF
    backup_file.write_bytes(bytes(data))

    result = run_child(base, "restore", ["--backup-id", backup_id], data_dir=data_dir)
    assert result.returncode != 0, f"tampered backup restore was not refused: {result.stdout}"
    outcome = json.loads(result.stdout.strip().splitlines()[-1])
    assert outcome.get("restored") is False, outcome
    final = snapshot(fixture_root)
    # The restore is per-file: intact files may be restored, but every restored
    # file must be byte-identical to the pre-clean snapshot and the damaged file
    # must stay unrestored. The damaged backup stays on disk.
    for rel, digest in final.items():
        if rel in after:
            assert digest == after[rel], f"tampered restore changed existing file {rel}"
        else:
            assert digest == before[rel], f"restored file is not byte-identical: {rel}"
    # Check a file still backed up by the damaged transaction stays absent.
    remaining_backups = [p for p in (txn / "files").rglob("*") if p.is_file()]
    assert remaining_backups, "damaged backup file was discarded"
    assert txn.exists(), "tampered backup was deleted"
    from hw_identity_sandbox.cleaner import create_mock_cleaner

    report = create_mock_cleaner(data_dir).verify_backups()
    assert report.failed >= 1, "verify_backups did not report the damaged file"
    checks.append(
        {
            "name": "cleaner_tamper_refused",
            "ok": True,
            "detail": "restore refused the damaged SHA-256 file; every restored intact file is byte-identical; the damaged backup and remaining files stayed on disk; verify_backups reported the failure",
        }
    )


def verify_profile_storage(base: Path, checks: list[dict]) -> None:
    proc = run_child(base, "profile-session")
    assert proc.returncode == 0, proc.stderr
    ids = json.loads(proc.stdout.strip().splitlines()[-1])
    persistent_id = ids["persistent_id"]
    temporary_id = ids["temporary_id"]
    data_dir = base / "profile-data"
    saved_path = data_dir / "profiles" / f"{persistent_id}.json"
    assert saved_path.is_file(), "persistent profile file was not written"
    assert not (data_dir / "session" / "session.json").exists(), "temporary session survived a normal process close"
    saved_hash = hashlib.sha256(saved_path.read_bytes()).hexdigest()

    reopen = run_child(base, "profile-reopen", ["--persistent-id", persistent_id])
    assert reopen.returncode == 0, reopen.stderr
    reopened = json.loads(reopen.stdout.strip().splitlines()[-1])
    assert persistent_id in reopened["saved_ids"], "persistent profile did not survive process restart"
    assert temporary_id not in reopened["saved_ids"], "temporary profile was listed as persistent"
    assert reopened["discarded_at_startup"] == 0
    assert reopened["temporary_count"] == 0, "temporary profile remained after process restart"
    assert reopened["current_id"] == persistent_id
    assert hashlib.sha256(saved_path.read_bytes()).hexdigest() == saved_hash, "persistent profile file changed on reopen"
    assert not (data_dir / "session" / "session.json").exists()
    checks.append(
        {
            "name": "profile_storage_lifecycle",
            "ok": True,
            "detail": "across two separate processes: temporary simulated profile was discarded on exit/restart; persistent simulated profile file stayed unchanged and was reloaded. This verifies app storage only, not a virtualised hardware identity.",
            "classification": "SIMULATED",
        }
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--phase")
    parser.add_argument("--base")
    parser.add_argument("--backup-id")
    parser.add_argument("--persistent-id")
    parser.add_argument("--data-dir")
    args = parser.parse_args(argv)

    if args.phase:
        base = Path(args.base)
        data_dir = Path(args.data_dir) if args.data_dir else base / "data"
        if args.phase == "clean":
            return phase_clean(base, data_dir)
        if args.phase == "restore":
            return phase_restore(base, data_dir, args.backup_id)
        if args.phase == "profile-session":
            return phase_profile_session(base)
        if args.phase == "profile-reopen":
            return phase_profile_reopen(base, args.persistent_id)
        print(f"unknown phase: {args.phase}", file=sys.stderr)
        return 2

    checks: list[dict] = []
    with tempfile.TemporaryDirectory(prefix="hwis-lifecycles-") as temp:
        root = Path(temp)
        verify_cleaner(root / "clean", checks)
        verify_cleaner_tamper(root / "tamper", checks)
        verify_profile_storage(root / "profiles", checks)
    report = {
        "cleaner": "VERIFIED with isolated fixture files and external hash checks",
        "profile_storage": "VERIFIED across process restarts (simulated profiles only)",
        "virtualised_identity_environment": "NOT IMPLEMENTED / UNSUPPORTED in this app; no VM or OS isolation is started",
        "checks": checks,
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
