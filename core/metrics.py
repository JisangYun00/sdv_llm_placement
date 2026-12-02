"""Per-run metrics from raw log records. Pure: the caller reads the files and passes the rows."""

from __future__ import annotations

import collections
import math
import re
import statistics


def percentile(values, p):
    """Nearest-rank percentile; None when there is nothing to rank."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * p) - 1)]


def _mean(values):
    return statistics.mean(values) if values else None


def vehicle(cycles: list, scheduled: int) -> dict:
    """Periodic task timing. A skipped or missing cycle counts as a deadline miss."""
    done = [c for c in cycles if not c["skipped"]]
    response = [c["response_ms"] for c in done]
    misses = sum(c["deadline_miss"] for c in cycles) + max(0, scheduled - len(cycles))
    return {
        "scheduled_cycles": scheduled,
        "response_p99_ms": percentile(response, 0.99),
        "response_median_ms": statistics.median(response) if response else None,
        "response_max_ms": max(response) if response else None,
        "execution_p99_ms": percentile([c["execution_ms"] for c in done], 0.99),
        "jitter_p99_ms": percentile([c["jitter_ms"] for c in done], 0.99),
        "deadline_miss_pct": 100 * misses / scheduled if scheduled else None,
    }


def background(jobs: list, duration_s: float) -> dict:
    done = [j for j in jobs if not j["dropped"]]
    return {
        "background_jobs_per_s": len(done) / duration_s if duration_s else None,
        "background_latency_p95_ms": percentile([j["latency_ms"] for j in done], 0.95),
    }


def requests(rows: list, calls: list) -> dict:
    """LLM service metrics. The denominator is every request, failures included."""
    n = len(rows)
    if not n:
        return {"requests": 0}
    latency = [r["latency_ms"] for r in rows]
    cloud = [c for c in calls if c["provider"] == "cloud"]
    return {
        "requests": n,
        "success_pct": 100 * sum(r["on_time_correct"] for r in rows) / n,
        "correct_pct": 100 * sum(r["semantic_correct"] for r in rows) / n,
        "timeout_pct": 100 * sum(r["latency_ms"] > r["deadline_ms"] for r in rows) / n,
        "error_pct": 100 * sum("error" in r for r in rows) / n,
        "latency_mean_ms": _mean(latency),
        "latency_p95_ms": percentile(latency, 0.95),
        "latency_max_ms": max(latency),
        "cloud_call_pct": 100 * sum(r["cloud_called"] for r in rows) / n,
        "fallback_pct": 100 * sum(r["fallback_reason"] is not None for r in rows) / n,
        "cloud_tokens": sum((c.get("usage") or {}).get("total_tokens") or 0 for c in cloud),
        "errors": dict(collections.Counter(r["error"] for r in rows if "error" in r)),
        "success_by_type": {
            k: 100 * sum(r["on_time_correct"] for r in g) / len(g)
            for k, g in _group(rows, "command_type").items()
        },
    }


def local_window_p99(cycles: list, calls: list):
    """P99 response of cycles released while a local model call was in flight."""
    windows = [(c["start_ns"], c["end_ns"]) for c in calls if c["provider"] == "local"]
    inside = [
        c["response_ms"]
        for c in cycles
        if not c["skipped"] and any(a <= c["release_ns"] < b for a, b in windows)
    ]
    return percentile(inside, 0.99)


def _group(rows, key):
    groups = collections.defaultdict(list)
    for r in rows:
        groups[r[key]].append(r)
    return groups


def cpu_counters(raw: str) -> dict:
    """{cpuN: (total, busy)} jiffies from one /proc/stat snapshot."""
    out = {}
    for line in raw.splitlines():
        parts = line.split()
        if not parts or not re.fullmatch(r"cpu\d+", parts[0]):
            continue
        values = list(map(int, parts[1:9]))
        total = sum(values)
        out[parts[0]] = (total, total - values[3] - values[4])
    return out


_TEGRA = [
    ("gpu_pct", r"\bGR3D_FREQ\s+(\d+)%"),
    ("emc_pct", r"\bEMC_FREQ\s+(\d+)%"),
    ("board_power_mw", r"\bVDD_IN\s+(\d+)mW"),
    ("ram_used_mb", r"\bRAM\s+(\d+)/\d+MB"),
]


def parse_tegra(raw: str) -> dict:
    """Fields tegrastats printed on this board; absent fields stay absent."""
    out: dict = {k: float(m.group(1)) for k, pattern in _TEGRA if (m := re.search(pattern, raw))}
    temps = {k: float(v) for k, v in re.findall(r"([\w-]+)@(-?\d+(?:\.\d+)?)C", raw)}
    # tegrastats prints -256C for a powered-off sensor (CV0-2, and GPU while idle on AGX Orin).
    out["temperatures_c"] = {k: v for k, v in temps.items() if v > -256}
    return out


def resources(samples: list, tegra_lines: list) -> dict:
    """CPU busy % from consecutive /proc/stat deltas, plus tegrastats means."""
    total = busy = 0
    previous = {}
    for sample in samples:
        now = cpu_counters(sample["cpu"])
        for core, (t, b) in now.items():
            if core in previous and t > previous[core][0]:
                total += t - previous[core][0]
                busy += b - previous[core][1]
        previous = now
    parsed = [parse_tegra(line) for line in tegra_lines]
    out = {"cpu_busy_pct_mean": 100 * busy / total if total else None}
    for key, _ in _TEGRA:
        out[key + "_mean"] = _mean([p[key] for p in parsed if key in p])
    temps = collections.defaultdict(list)
    for p in parsed:
        for sensor, value in p["temperatures_c"].items():
            temps[sensor].append(value)
    out["temperature_max_c"] = {k: max(v) for k, v in temps.items()}
    return out


def add_baseline_deltas(rows: list) -> list:
    """Each run's vehicle P99 and miss rate minus the baseline run with the same load and repeat."""
    base = {(r["load"], r["repeat"]): r for r in rows if r["architecture"] == "baseline"}
    for r in rows:
        b = base.get((r["load"], r["repeat"]), {})
        for key in ("response_p99_ms", "deadline_miss_pct"):
            ok = r[key] is not None and b.get(key) is not None
            r[key + "_vs_baseline"] = r[key] - b[key] if ok else None
    return rows
