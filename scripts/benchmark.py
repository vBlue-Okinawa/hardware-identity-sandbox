"""Local performance benchmark for the Game Cleaner and packaged app.

Run from the project root with:
    .venv\\Scripts\\python.exe scripts\\benchmark.py

It creates a temporary fixture only. It never reads or cleans real game folders.
Output is plain text and is saved to docs/benchmark-results.json.
"""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

from hw_identity_sandbox.cleaner import GROUP_ROBRUN, GROUP_RUST, CleanerService  # noqa: E402
from test_cleaner import FakeRegistry  # noqa: E402


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", wt.DWORD),
        ("PageFaultCount", wt.DWORD),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


class _ProcessEntry(ctypes.Structure):
    _fields_ = [
        ("dwSize", wt.DWORD),
        ("cntUsage", wt.DWORD),
        ("th32ProcessID", wt.DWORD),
        ("th32DefaultHeapID", ctypes.c_void_p),
        ("th32ModuleID", wt.DWORD),
        ("cntThreads", wt.DWORD),
        ("th32ParentProcessID", wt.DWORD),
        ("pcPriClassBase", wt.LONG),
        ("dwFlags", wt.DWORD),
        ("szExeFile", wt.WCHAR * 260),
    ]


KERNEL32 = ctypes.windll.kernel32 if os.name == "nt" else None
USER32 = ctypes.windll.user32 if os.name == "nt" else None
PSAPI = ctypes.windll.psapi if os.name == "nt" else None
if os.name == "nt":
    KERNEL32.OpenProcess.restype = wt.HANDLE
    KERNEL32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    KERNEL32.CloseHandle.argtypes = [wt.HANDLE]
    KERNEL32.CreateToolhelp32Snapshot.restype = wt.HANDLE
    KERNEL32.CreateToolhelp32Snapshot.argtypes = [wt.DWORD, wt.DWORD]
    KERNEL32.Process32FirstW.argtypes = [wt.HANDLE, ctypes.POINTER(_ProcessEntry)]
    KERNEL32.Process32NextW.argtypes = [wt.HANDLE, ctypes.POINTER(_ProcessEntry)]
    PSAPI.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(_ProcessMemoryCounters), wt.DWORD]


def _memory_for_pid(pid: int) -> tuple[int, int] | None:
    """Return (working_set_bytes, peak_working_set_bytes) for a process."""
    if os.name != "nt":
        return None
    handle = KERNEL32.OpenProcess(0x0400 | 0x0010, False, pid)
    if not handle:
        return None
    try:
        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        if not PSAPI.GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb):
            return None
        return int(counters.WorkingSetSize), int(counters.PeakWorkingSetSize)
    finally:
        KERNEL32.CloseHandle(handle)


def _child_pids(parent_pid: int) -> list[int]:
    if os.name != "nt":
        return []
    snapshot = KERNEL32.CreateToolhelp32Snapshot(0x2, 0)
    if not snapshot or snapshot == wt.HANDLE(-1).value:
        return []
    children: list[int] = []
    try:
        entry = _ProcessEntry()
        entry.dwSize = ctypes.sizeof(entry)
        ok = KERNEL32.Process32FirstW(snapshot, ctypes.byref(entry))
        while ok:
            if int(entry.th32ParentProcessID) == parent_pid:
                children.append(int(entry.th32ProcessID))
            ok = KERNEL32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        KERNEL32.CloseHandle(snapshot)
    return children


def _process_tree_peak(root_pid: int) -> int:
    total = 0
    for pid in [root_pid] + _child_pids(root_pid):
        memory = _memory_for_pid(pid)
        if memory:
            total += memory[1]
    return total


def _kill_tree(pid: int) -> None:
    if os.name != "nt":
        return
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=False)


def _find_app_window(tree_pids: set[int]) -> tuple[int, int] | None:
    if os.name != "nt":
        return None
    found: list[tuple[int, int]] = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def callback(hwnd, _lparam):
        if not USER32.IsWindowVisible(hwnd):
            return True
        length = USER32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buffer = ctypes.create_unicode_buffer(length + 1)
        USER32.GetWindowTextW(hwnd, buffer, length + 1)
        if buffer.value.startswith("Hardware Identity Sandbox"):
            pid = wt.DWORD()
            USER32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) in tree_pids:
                found.append((int(hwnd), int(pid.value)))
                return False
        return True

    USER32.EnumWindows(callback, 0)
    return found[0] if found else None


def _fixture(root: Path, file_count: int) -> tuple[dict[str, str], FakeRegistry]:
    local = root / "Local"
    roaming = root / "Roaming"
    temp = root / "TempDir"
    programs = root / "ProgramFiles"
    programs_x86 = root / "ProgramFilesX86"
    profile = root / "Profile"
    for folder in (local, roaming, temp, programs, programs_x86, profile):
        folder.mkdir(parents=True, exist_ok=True)
    env = {
        "LOCALAPPDATA": str(local),
        "APPDATA": str(roaming),
        "TEMP": str(temp),
        "PROGRAMFILES": str(programs),
        "PROGRAMFILES(X86)": str(programs_x86),
        "USERPROFILE": str(profile),
    }
    rust_cache = local / "Rust" / "cache"
    robrun_logs = local / "Robrun" / "logs"
    rust_logs = local / "Rust" / "logs"
    rust_temp = temp / "Rust"
    for folder in (rust_cache, robrun_logs, rust_logs, rust_temp):
        folder.mkdir(parents=True, exist_ok=True)
    payload = b"x" * 256
    for index in range(file_count):
        (rust_temp if index % 3 else rust_cache).joinpath(f"entry-{index:05d}.tmp").write_bytes(payload)
    for index in range(file_count // 3):
        (robrun_logs / f"log-{index:05d}.log").write_bytes(payload)
    (rust_logs / "client.log").write_bytes(payload)
    (rust_cache / "settings.ini").write_bytes(b"keep")
    (local / "Robrun" / "config.json").write_bytes(b"keep")
    custom = root / "CustomApps" / "Robrun"
    custom.mkdir(parents=True, exist_ok=True)
    (custom / "Robrun.exe").write_bytes(b"MZ")
    return env, FakeRegistry([{"displayname": "Robrun", "installlocation": str(custom)}])


def benchmark_cleaner(file_count: int = 3000) -> dict:
    temp_root = Path(tempfile.mkdtemp(prefix="hwis-bench-"))
    try:
        env, registry = _fixture(temp_root, file_count)
        cleaner = CleanerService(temp_root / "data", env=env, registry_reader=registry)
        tracemalloc.start()
        cpu0 = time.process_time()
        wall0 = time.perf_counter()
        plan = cleaner.scan()
        scan_wall = (time.perf_counter() - wall0) * 1000
        scan_cpu = (time.process_time() - cpu0) * 1000
        _current, scan_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        files, size = plan.totals(list(plan.candidates))
        cpu0 = time.process_time()
        wall0 = time.perf_counter()
        result = cleaner.clean(plan, [GROUP_RUST, GROUP_ROBRUN])
        clean_wall = (time.perf_counter() - wall0) * 1000
        clean_cpu = (time.process_time() - cpu0) * 1000
        cpu0 = time.process_time()
        wall0 = time.perf_counter()
        restored = cleaner.restore_backup()
        restore_wall = (time.perf_counter() - wall0) * 1000
        restore_cpu = (time.process_time() - cpu0) * 1000
        return {
            "fixture_files": file_count,
            "scanned_candidates": len(plan.candidates),
            "scanned_files": files,
            "scanned_bytes": size,
            "scan_wall_ms": round(scan_wall, 1),
            "scan_cpu_ms": round(scan_cpu, 1),
            "scan_tracemalloc_peak_mb": round(scan_peak / (1024 * 1024), 2),
            "clean_wall_ms": round(clean_wall, 1),
            "clean_cpu_ms": round(clean_cpu, 1),
            "clean_files": result.file_count,
            "clean_ok": result.ok,
            "restore_wall_ms": round(restore_wall, 1),
            "restore_cpu_ms": round(restore_cpu, 1),
            "restore_files": restored.restored_files,
            "restore_ok": restored.ok,
        }
    finally:
        shutil.rmtree(temp_root, ignore_errors=True)


def benchmark_exe_startup(runs: int = 3) -> dict:
    exe = ROOT / "dist" / "HWIdentitySandbox.exe"
    if not exe.exists():
        return {"error": "dist/HWIdentitySandbox.exe not found"}
    gui_times: list[float] = []
    gui_peaks: list[int] = []
    headless_times: list[float] = []
    headless_peaks: list[int] = []
    for _ in range(runs):
        temp_root = Path(tempfile.mkdtemp(prefix="hwis-bench-exe-"))
        try:
            started = time.perf_counter()
            proc = subprocess.Popen(
                [str(exe), "--mock-inventory", "--data-dir", str(temp_root / "data")],
                cwd=str(ROOT),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            window = None
            peak = 0
            deadline = time.time() + 25
            while time.time() < deadline and proc.poll() is None:
                tree_pids = {proc.pid, *_child_pids(proc.pid)}
                window = _find_app_window(tree_pids)
                if window:
                    memory = _memory_for_pid(window[1])
                    peak = max(peak, memory[1] if memory else 0)
                    break
                peak = max(peak, _process_tree_peak(proc.pid))
                time.sleep(0.01)
            elapsed = (time.perf_counter() - started) * 1000
            if window:
                gui_times.append(elapsed)
                gui_peaks.append(peak)
                USER32.PostMessageW(window[0], 0x0010, 0, 0)  # WM_CLOSE
                try:
                    proc.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    _kill_tree(proc.pid)
                    time.sleep(0.5)
            else:
                _kill_tree(proc.pid)
                time.sleep(0.3)
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)

        temp_root = Path(tempfile.mkdtemp(prefix="hwis-bench-diag-"))
        try:
            started = time.perf_counter()
            proc = subprocess.Popen(
                [
                    str(exe),
                    "--mock-inventory",
                    "--diagnostics",
                    "--report-out",
                    str(temp_root / "report.txt"),
                    "--data-dir",
                    str(temp_root / "data"),
                ],
                cwd=str(ROOT),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            peak = 0
            deadline = time.time() + 25
            while time.time() < deadline and proc.poll() is None:
                peak = max(peak, _process_tree_peak(proc.pid))
                time.sleep(0.005)
            if proc.poll() is None:
                _kill_tree(proc.pid)
                time.sleep(0.3)
            elapsed = (time.perf_counter() - started) * 1000
            headless_times.append(elapsed)
            headless_peaks.append(peak)
        finally:
            shutil.rmtree(temp_root, ignore_errors=True)
    return {
        "exe_size_mb": round(exe.stat().st_size / (1024 * 1024), 2),
        "gui_window_ready_ms_median": round(statistics.median(gui_times), 1) if gui_times else None,
        "gui_window_ready_ms_runs": [round(v, 1) for v in gui_times],
        "gui_peak_working_set_mb_median": round(statistics.median(gui_peaks) / (1024 * 1024), 1) if gui_peaks else None,
        "headless_diagnostics_ms_median": round(statistics.median(headless_times), 1) if headless_times else None,
        "headless_diagnostics_ms_runs": [round(v, 1) for v in headless_times],
        "headless_peak_working_set_mb_median": round(statistics.median(headless_peaks) / (1024 * 1024), 1)
        if headless_peaks
        else None,
        "runs": runs,
    }


def main() -> int:
    output = {
        "platform": sys.platform,
        "machine": os.environ.get("PROCESSOR_ARCHITECTURE", "unknown"),
        "cleaner": benchmark_cleaner(),
        "packaged": benchmark_exe_startup(),
    }
    text = json.dumps(output, indent=2)
    print(text)
    (ROOT / "docs" / "benchmark-results.json").write_text(text + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
