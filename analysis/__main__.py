"""Turn a results directory into comparison tables. Reads logs only; never runs anything.

  python3 -m analysis results/
Writes summary.json and run_metrics.csv (one row per run), condition_metrics.csv (mean/sd over repeats).
Each run is one sample: thousands of periodic cycles inside a run are not independent repeats.
"""

import argparse
import collections
import csv
import json
import math
import statistics
import sys
from pathlib import Path

from core import metrics

COMPARED = (
    "success_pct",
    "correct_pct",
    "timeout_pct",
    "latency_mean_ms",
    "latency_p95_ms",
    "cloud_call_pct",
    "fallback_pct",
    "response_p99_ms",
    "jitter_p99_ms",
    "deadline_miss_pct",
    "response_p99_ms_vs_baseline",
    "deadline_miss_pct_vs_baseline",
    "local_window_p99_ms",
    "background_jobs_per_s",
    "cpu_busy_pct_mean",
    "gpu_pct_mean",
    "ram_used_mb_mean",
    "board_power_mw_mean",
)


def read(path: Path) -> list:
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def summarize_run(folder: Path) -> dict:
    run = json.loads((folder / "run.json").read_text())
    condition, c = run["condition"], run["config"]
    window = json.loads((folder / "measurement.json").read_text())
    duration_s = (window["end_ns"] - window["start_ns"]) / 1e9
    cycles, calls = read(folder / "periodic.jsonl"), read(folder / "calls.jsonl")
    jobs = [j for p in sorted(folder.glob("background_*.jsonl")) for j in read(p)]
    tegra = [row["raw"] for row in read(folder / "tegrastats.jsonl")]
    row = {k: condition[k] for k in ("id", "architecture", "load", "repeat")}
    row.update(mock=run["mock"], plan_digest=run["plan_digest"])
    row.update(metrics.vehicle(cycles, math.ceil(duration_s * 1000 / c["period_ms"])))
    row.update(metrics.background(jobs, duration_s))
    row.update(metrics.requests(read(folder / "requests.jsonl"), calls))
    row["local_window_p99_ms"] = metrics.local_window_p99(cycles, calls)
    row.update(metrics.resources(read(folder / "resources.jsonl"), tegra))
    return row


def summarize(root: Path) -> list:
    rows = [summarize_run(d) for d in sorted(root.iterdir()) if (d / "complete.json").exists()]
    if len({(r["plan_digest"], r["mock"]) for r in rows}) > 1:
        raise SystemExit(
            "results mix plans or mock and real runs; keep each plan in its own directory"
        )
    return metrics.add_baseline_deltas(rows)


def by_condition(rows: list) -> list:
    groups = collections.defaultdict(list)
    for r in rows:
        groups[(r["architecture"], r["load"])].append(r)
    table = []
    for (arch, load), group in sorted(groups.items()):
        out = {"architecture": arch, "load": load, "repeats": len(group)}
        for key in COMPARED:
            values = [r[key] for r in group if r.get(key) is not None]
            out[key + "_mean"] = statistics.mean(values) if values else None
            out[key + "_sd"] = statistics.stdev(values) if len(values) > 1 else None
        table.append(out)
    return table


def write_csv(path: Path, rows: list) -> None:
    keys = list(dict.fromkeys(k for r in rows for k in r))
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(
            {
                k: json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v
                for k, v in r.items()
            }
            for r in rows
        )


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m analysis",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("results", type=Path)
    args = parser.parse_args(argv)
    rows = summarize(args.results)
    if not rows:
        raise SystemExit(f"no completed runs in {args.results}")
    (args.results / "summary.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2))
    write_csv(args.results / "run_metrics.csv", rows)
    write_csv(args.results / "condition_metrics.csv", by_condition(rows))
    print(
        f"{len(rows)} runs -> {args.results}/summary.json, run_metrics.csv, condition_metrics.csv"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
