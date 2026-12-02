"""Vehicle software alone, for calibrating load before the experiment. No LLM is called.

  python3 -m vehicle --iterations 1000 --rate 0 --seconds 10                 # low load
  python3 -m vehicle --iterations 1000 --rate 100 --background-iterations 1000  # high load
Stop ollama.service first if the numbers should match a baseline run.
"""

import argparse
import json
import math
import multiprocessing as mp
import sys
import tempfile
import time
from pathlib import Path

from core import metrics
from vehicle import tasks


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m vehicle",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--iterations", type=int, required=True, help="work per periodic cycle")
    parser.add_argument(
        "--rate", type=float, default=0, help="background jobs per second (0 = low load)"
    )
    parser.add_argument(
        "--background-iterations", type=int, default=1000, help="work per background job"
    )
    parser.add_argument("--workers", type=int, default=1)
    parser.add_argument("--period-ms", type=float, default=20)
    parser.add_argument("--deadline-ms", type=float, default=20)
    parser.add_argument("--seconds", type=float, default=10)
    args = parser.parse_args(argv)
    if (
        min(args.iterations, args.background_iterations, args.workers, args.seconds) <= 0
        or args.rate < 0
    ):
        parser.error("settings must be positive (rate may be 0)")

    c = {
        "period_ms": args.period_ms,
        "vehicle_deadline_ms": args.deadline_ms,
        "vehicle_iterations": args.iterations,
        "background_iterations": args.background_iterations,
    }
    start = time.monotonic_ns() + int(1e9)
    end = start + int(args.seconds * 1e9)
    with tempfile.TemporaryDirectory(prefix="sdv-vehicle-") as td:
        out = Path(td)
        procs = [mp.Process(target=tasks.periodic, args=(c, start, end, out / "periodic.jsonl"))]
        procs += [
            mp.Process(
                target=tasks.background,
                args=(c, args.rate, w, args.workers, start, end, out / f"background_{w}.jsonl"),
            )
            for w in range(args.workers if args.rate > 0 else 0)
        ]
        for p in procs:
            p.start()
        for p in procs:
            p.join()
        if any(p.exitcode for p in procs):
            print("a vehicle process failed", file=sys.stderr)
            return 1
        cycles = _read(out / "periodic.jsonl")
        jobs = [j for path in out.glob("background_*.jsonl") for j in _read(path)]
    scheduled = math.ceil((end - start) / (args.period_ms * 1e6))
    report = {
        **vars(args),
        **metrics.vehicle(cycles, scheduled),
        **metrics.background(jobs, args.seconds),
        "note": "load calibration only; not a baseline run",
    }
    print(json.dumps(report, indent=2))
    return 0


def _read(path: Path) -> list:
    return [json.loads(line) for line in path.read_text().splitlines()]


if __name__ == "__main__":
    sys.exit(main())
