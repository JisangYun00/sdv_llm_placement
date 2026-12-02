"""LLM service console: send dataset requests or your own text through one architecture.

Pilot (scored against the dataset answer):
  python3 -m service --architecture local --count 3
Free text on a dataset scenario's vehicle state (validated, not scored):
  python3 -m service --architecture cloud --scenario AI01 --text "에어컨 켜줘"
Prints one JSON line per request. Needs the real model; nothing here is mocked.
"""

import argparse
import json
import sys
import time
from pathlib import Path

import jsonschema

from core.command import validate
from core.plan import ARCHITECTURE_USES, uses_cloud
from dataset import validate_dataset as ref
from service.backends import Models, check_cloud
from service.errors import CallError
from service.manager import handle, new_route
from service.quota import Quota

BY_ID = {s["id"]: s for s in ref.scenarios}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m service",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", default="configs/experiment.json")
    parser.add_argument(
        "--architecture", required=True, choices=[a for a in ARCHITECTURE_USES if a != "baseline"]
    )
    parser.add_argument("--count", type=int, default=1, help="smoke-test scenarios to send (1..12)")
    parser.add_argument("--scenario", help="use this scenario's state and context with --text")
    parser.add_argument("--text", help="your own request instead of the dataset request")
    parser.add_argument("--timeout", type=float, default=60, help="seconds per request")
    parser.add_argument("--out", default="results", help="shared cloud ledger and pilot logs")
    args = parser.parse_args(argv)

    c = json.loads(Path(args.config).read_text(encoding="utf-8"))
    if uses_cloud(args.architecture):
        check_cloud(c)
    if args.text:
        scenarios = [{**BY_ID[args.scenario or "AI01"], "request": args.text}]
    else:
        ids = ref.load("smoke_test_12.json")["scenario_ids"]
        if not 1 <= args.count <= len(ids):
            parser.error(f"--count must be 1..{len(ids)}")
        scenarios = [BY_ID[i] for i in ids[: args.count]]

    out = Path(args.out)
    log = out / "pilot" / f"{time.time_ns()}.jsonl"
    log.parent.mkdir(parents=True, exist_ok=True)
    models = Models(c, Quota(c["cloud_limits"], out / "cloud_ledger.jsonl"), log)
    for scenario in scenarios:
        start = time.monotonic_ns()
        route = new_route()
        row = {"scenario": scenario["id"], "request": scenario["request"]}
        try:
            response = handle(
                models, scenario, args.architecture, start + int(args.timeout * 1e9), c, route
            )
            row.update(response=response, state=validate(scenario, response))
            if not args.text:
                score = ref.evaluate(
                    scenario, response, (time.monotonic_ns() - start) / 1e6, args.timeout * 1000
                )
                row["correct"] = score["semantic_correct"]
        except (CallError, ValueError, KeyError, TypeError, jsonschema.ValidationError) as error:
            row["error"] = getattr(error, "kind", type(error).__name__)
            row["detail"] = str(error)[:300]
        row.update(route, latency_ms=round((time.monotonic_ns() - start) / 1e6, 1))
        print(json.dumps(row, ensure_ascii=False), flush=True)
    print(f"call log: {log}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
