#!/usr/bin/env python3
"""Run a command for a fixed time while sampling its memory, then summarize.

Wraith is a long-running monitor, so its interesting failure mode is slow:
memory growth or a crash after an hour. This runner makes that reproducible
with no third-party packages.

Resident memory is read portably:
  * Windows - GetProcessMemoryInfo (psapi) through ctypes
  * Linux   - /proc/<pid>/status VmRSS
  * macOS   - ``ps -o rss= -p <pid>``

Usage:
  python3 scripts/soak.py --minutes 60 -- python3 -m wraith --headless --json
  python3 scripts/soak.py --seconds 30 --sample-every 5 -- python3 scripts/smoke.py
"""

import argparse
import json
import os
import subprocess
import sys
import time


def rss_mb(pid: int):
    """Resident set size of a process in MB, or None when unavailable."""
    if sys.platform == "win32":
        import ctypes
        from ctypes import wintypes

        class _PMC(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _PMC()
        counters.cb = ctypes.sizeof(counters)
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(0x0400 | 0x0010, False, pid)
        if not handle:
            return None
        try:
            try:
                fn = ctypes.windll.psapi.GetProcessMemoryInfo
            except (AttributeError, OSError):
                fn = ctypes.windll.kernel32.K32GetProcessMemoryInfo
            if not fn(handle, ctypes.byref(counters), counters.cb):
                return None
            return counters.WorkingSetSize / (1024.0 * 1024.0)
        finally:
            kernel32.CloseHandle(handle)

    if sys.platform.startswith("linux"):
        try:
            with open(f"/proc/{pid}/status", encoding="utf-8") as f:
                for line in f:
                    if line.startswith("VmRSS:"):
                        return float(line.split()[1]) / 1024.0
        except OSError:
            return None
        return None

    try:
        out = subprocess.check_output(["ps", "-o", "rss=", "-p", str(pid)],
                                      text=True)
        return float(out.strip()) / 1024.0
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def summarize(samples):
    """Memory summary: min/max/first/last and growth in MB."""
    vals = [float(v) for v in samples if v is not None]
    if not vals:
        return {"n": 0, "min_mb": None, "max_mb": None, "first_mb": None,
                "last_mb": None, "growth_mb": None}
    return {"n": len(vals), "min_mb": round(min(vals), 1),
            "max_mb": round(max(vals), 1), "first_mb": round(vals[0], 1),
            "last_mb": round(vals[-1], 1),
            "growth_mb": round(vals[-1] - vals[0], 1)}


def run(cmd, seconds, sample_every, out=sys.stderr):
    """Run ``cmd`` for at most ``seconds``, sampling RSS; returns the summary."""
    proc = subprocess.Popen(cmd)
    samples = []
    terminated = False
    start = time.monotonic()
    try:
        while time.monotonic() - start < seconds:
            left = seconds - (time.monotonic() - start)
            time.sleep(max(0.0, min(sample_every, left)))
            if proc.poll() is not None:
                break
            samples.append(rss_mb(proc.pid))
    finally:
        if proc.poll() is None:
            terminated = True  # expected for a long-running monitor
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
    summary = summarize(samples)
    summary["terminated"] = terminated
    summary["exit_code"] = proc.returncode
    summary["seconds"] = round(time.monotonic() - start, 1)
    print(json.dumps(summary, indent=2), file=out)
    return summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--minutes", type=float, default=None)
    ap.add_argument("--seconds", type=float, default=None)
    ap.add_argument("--sample-every", type=float, default=30.0)
    ap.add_argument("command", nargs=argparse.REMAINDER,
                    help="command after --")
    args = ap.parse_args(argv)

    cmd = args.command
    if cmd and cmd[0] == "--":
        cmd = cmd[1:]
    seconds = (args.seconds if args.seconds is not None
               else (args.minutes if args.minutes is not None else 10.0) * 60.0)
    if not cmd:
        ap.error("a command is required after --")
        return 2
    if seconds <= 0 or args.sample_every <= 0:
        ap.error("times must be positive")
        return 2
    summary = run(cmd, seconds, args.sample_every)
    # Terminating a long-running monitor at the deadline is success; a crash
    # or a non-zero exit before the deadline is not.
    return 0 if summary.get("terminated") or summary.get("exit_code") == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
