"""System monitoring processes: raw /proc snapshots and tegrastats lines, stamped on the monotonic clock."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

NOW = time.monotonic_ns


def sample_proc(interval_s: float, start_ns: int, end_ns: int, log: Path) -> None:
    """Raw /proc/stat and the head of /proc/meminfo; analysis turns them into CPU and RAM use."""
    while (left := start_ns - NOW()) > 0:
        time.sleep(left / 1e9)
    with open(log, "w", encoding="utf-8") as f:
        while (now := NOW()) < end_ns:
            mem = Path("/proc/meminfo").read_text().splitlines()[:8]
            row = {"ts_ns": now, "cpu": Path("/proc/stat").read_text(), "mem": "\n".join(mem)}
            f.write(json.dumps(row) + "\n")
            time.sleep(max(0.0, interval_s - (NOW() - now) / 1e9))


def capture_tegrastats(interval_s: float, start_ns: int, end_ns: int, log: Path) -> None:
    """GPU, EMC, RAM, power and temperatures as tegrastats prints them on this board."""
    proc = subprocess.Popen(
        ["tegrastats", "--interval", str(int(interval_s * 1000))],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    try:
        with open(log, "w", encoding="utf-8") as f:
            assert proc.stdout is not None
            for line in proc.stdout:
                now = NOW()
                if now >= end_ns:
                    break
                if now >= start_ns:
                    f.write(json.dumps({"ts_ns": now, "raw": line.strip()}) + "\n")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
