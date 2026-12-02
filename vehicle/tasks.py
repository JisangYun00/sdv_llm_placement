"""Vehicle software processes. Each runs on its own fixed schedule and never waits for the LLM service."""

from __future__ import annotations

import json
import time
from pathlib import Path

from vehicle.workload import background_work, periodic_work

NOW = time.monotonic_ns


def sleep_until(t_ns: int) -> None:
    while (left := t_ns - NOW()) > 0:
        time.sleep(left / 1e9)


def periodic(c: dict, start_ns: int, end_ns: int, log: Path) -> None:
    """Release a cycle every period_ms from start_ns (absolute schedule, so delays never accumulate).

    A cycle that cannot start before the next release is skipped and logged as a deadline miss.
    """
    period = int(c["period_ms"] * 1e6)
    deadline = int(c["vehicle_deadline_ms"] * 1e6)
    with open(log, "w", buffering=65536) as f:
        seq = 0
        while (release := start_ns + seq * period) < end_ns:
            sleep_until(release)
            begin = NOW()
            if begin >= release + period:
                row = {"seq": seq, "release_ns": release, "skipped": True, "deadline_miss": True}
            else:
                result = periodic_work(c["vehicle_iterations"])
                end = NOW()
                row = {
                    "seq": seq,
                    "release_ns": release,
                    "start_ns": begin,
                    "end_ns": end,
                    "jitter_ms": (begin - release) / 1e6,
                    "execution_ms": (end - begin) / 1e6,
                    "response_ms": (end - release) / 1e6,
                    "deadline_miss": end - release > deadline,
                    "skipped": False,
                    "result": result,
                }
            f.write(json.dumps(row) + "\n")
            seq += 1


def background(
    c: dict, rate: float, worker: int, workers: int, start_ns: int, end_ns: int, log: Path
) -> None:
    """Worker `worker` of `workers` takes every workers-th job of a fixed `rate` jobs/s arrival stream."""
    gap = 1e9 / rate
    with open(log, "w", buffering=65536) as f:
        seq = worker
        while (arrival := start_ns + int(seq * gap)) < end_ns:
            sleep_until(arrival)
            begin = NOW()
            if begin >= end_ns:
                row = {"seq": seq, "arrival_ns": arrival, "dropped": True}
            else:
                result = background_work(c["background_iterations"], seq)
                end = NOW()
                row = {
                    "seq": seq,
                    "arrival_ns": arrival,
                    "start_ns": begin,
                    "end_ns": end,
                    "latency_ms": (end - arrival) / 1e6,
                    "dropped": False,
                    "result": result,
                }
            f.write(json.dumps(row) + "\n")
            seq += workers
