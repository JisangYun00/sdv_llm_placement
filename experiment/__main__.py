"""Experiment entry point. Start it with bringup/experiment.sh.

plan   write plan.json for a config (fixes request sample, order, and code/config/dataset digests)
run    one condition of a plan with real models (low-level; batch calls this)
batch  every condition of a plan in order; --apply lets it stop/restart ollama.service via sudo
mock   the whole plan with oracle answers and no models, GPU or network: a pipeline check
"""

import argparse
import copy
import fcntl
import subprocess
import sys
import time
from pathlib import Path

from core.plan import runs, uses_cloud
from dataset import validate_dataset as ref
from experiment import ollama
from experiment.config import MOCK, ROOT, code_digest, digest, live_check, load, verify_dataset
from experiment.runner import run, save
from service.quota import Quota


def make_plan(c: dict) -> dict:
    selected, planned = runs(c, ref.scenarios)
    return {
        "config_digest": digest(c),
        "code_digest": code_digest(),
        "dataset_digest": digest(ref.scenarios),
        "selected": selected,
        "runs": planned,
    }


def check_plan(c: dict, plan: dict) -> None:
    """A plan only runs with the exact config, code and dataset it was made from."""
    if (plan["config_digest"], plan["code_digest"], plan["dataset_digest"]) != (
        digest(c),
        code_digest(),
        digest(ref.scenarios),
    ):
        raise SystemExit(
            "config, code or dataset changed since the plan was made; make a new plan "
            "and use a new results directory"
        )


def run_one(c: dict, plan: dict, run_id: str, out: Path) -> None:
    condition = next((r for r in plan["runs"] if r["id"] == run_id), None)
    if condition is None:
        raise SystemExit(f"no run {run_id} in the plan")
    live_check(c)
    out.mkdir(parents=True, exist_ok=True)
    with open(out / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)  # one experiment per results directory
        if uses_cloud(condition["architecture"]):
            Quota(c["cloud_limits"], out / "cloud_ledger.jsonl").check_run(
                c["questions"], c["interval_s"]
            )
        run(c, plan, condition, out / run_id, mock=False)


def batch(config_path: str, plan_path: str, plan: dict, out: Path, retry: bool) -> int:
    """Each condition in its own process, so a crash leaves the others and the service state intact."""
    out.mkdir(parents=True, exist_ok=True)
    try:
        for condition in plan["runs"]:
            folder = out / condition["id"]
            if (folder / "complete.json").exists():
                continue
            if folder.exists():
                if not retry:
                    raise SystemExit(
                        f"{folder} is incomplete; inspect it, then rerun with --retry-incomplete"
                    )
                folder.rename(out / f"incomplete-{condition['id']}-{time.time_ns()}")
            ollama.prepare(condition["architecture"])
            code = subprocess.call(
                [
                    sys.executable,
                    "-m",
                    "experiment",
                    "run",
                    "--config",
                    config_path,
                    "--plan",
                    plan_path,
                    "--id",
                    condition["id"],
                    "--out",
                    str(out),
                ],
                cwd=ROOT,
            )
            if code:
                print(f"stopped at {condition['id']} (exit {code}); logs kept", file=sys.stderr)
                return code
    finally:
        ollama.restore()
    return 0


def mock(c: dict, out: Path) -> None:
    c = copy.deepcopy(c)
    c.update(MOCK)
    plan = make_plan(c)
    out.mkdir(parents=True, exist_ok=False)
    save(out / "plan.json", plan)
    for condition in plan["runs"]:
        run(c, plan, condition, out / condition["id"], mock=True)
        print(f"MOCK {condition['id']}", flush=True)
    print(f"mock pipeline complete: {out} (oracle answers, not model results)")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python3 -m experiment",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("plan", "run", "batch", "mock"):
        p = sub.add_parser(name)
        p.add_argument("--config", default="configs/experiment.json")
        if name != "mock":
            p.add_argument("--plan", default="results/plan.json")
        p.add_argument("--out", default="results")
    sub.choices["run"].add_argument("--id", required=True)
    sub.choices["batch"].add_argument(
        "--apply", action="store_true", help="allow sudo changes to ollama.service"
    )
    sub.choices["batch"].add_argument("--retry-incomplete", action="store_true")
    args = parser.parse_args(argv)

    verify_dataset()
    c = load(args.config)
    if args.command == "mock":
        mock(c, Path(args.out))
        return 0
    if args.command == "plan":
        if Path(args.plan).exists():
            raise SystemExit(f"{args.plan} exists; a plan is never overwritten")
        Path(args.plan).parent.mkdir(parents=True, exist_ok=True)
        save(Path(args.plan), make_plan(c))
        print(f"wrote {args.plan}")
        return 0
    if not Path(args.plan).exists():
        raise SystemExit(f"{args.plan} not found; make it with `bringup/experiment.sh plan` first")
    plan = load(args.plan)
    check_plan(c, plan)
    if args.command == "run":
        run_one(c, plan, args.id, Path(args.out))
        return 0
    if not args.apply:
        raise SystemExit("batch stops and restarts ollama.service; pass --apply to allow it")
    live_check(c)
    return batch(args.config, args.plan, plan, Path(args.out), args.retry_incomplete)


if __name__ == "__main__":
    sys.exit(main())
