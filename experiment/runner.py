"""Run one condition: vehicle processes and monitors in the background, LLM requests on a fixed clock."""

from __future__ import annotations

import json
import multiprocessing as mp
import time
from pathlib import Path

import jsonschema

from core.command import validate
from core.plan import uses_local
from dataset import validate_dataset as ref
from experiment import monitor, ollama
from experiment.config import digest
from service.backends import Models
from service.errors import CallError
from service.manager import handle, is_quota, new_route
from service.quota import Quota
from vehicle import tasks

NOW = time.monotonic_ns
BY_ID = {s["id"]: s for s in ref.scenarios}


def save(path: Path, value) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def run(c: dict, plan: dict, condition: dict, out: Path, mock: bool) -> None:
    """Write every raw log for `condition` into `out`; `complete.json` marks a usable run."""
    out.mkdir(parents=True, exist_ok=False)
    save(
        out / "run.json",
        {"condition": condition, "config": c, "plan_digest": digest(plan), "mock": mock},
    )
    arch = condition["architecture"]
    models = Models(
        c, Quota(c["cloud_limits"], out.parent / "cloud_ledger.jsonl"), out / "calls.jsonl", mock
    )
    if not mock:
        ollama.check(uses_local(arch))
        if uses_local(arch):  # load the model before the clock starts, and log the call apart
            warmup = BY_ID[ref.load("smoke_test_12.json")["scenario_ids"][0]]
            models.call("local", warmup, "direct", NOW() + int(120e9))
            (out / "calls.jsonl").rename(out / "warmup_calls.jsonl")
            save(out / "ollama_before.json", ollama.runtime(c))
        time.sleep(c["warmup_s"])

    start = NOW() + int((0.15 if mock else 2) * 1e9)
    end = start + int(c["questions"] * c["interval_s"] * 1e9)
    procs = _start_background(c, condition["load"], start, end, out, mock)
    try:
        for i, sid in enumerate(condition["scenario_ids"]):
            arrival = start + int(i * c["interval_s"] * 1e9)
            tasks.sleep_until(arrival)
            row = request(models, BY_ID[sid], arch, arrival, c)
            row.update(
                run_id=condition["id"],
                request_id=f"{condition['id']}-{i:03}",
                architecture=arch,
                load=condition["load"],
            )
            with open(out / "requests.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=False) + "\n")
            if row.get("quota_stop"):
                raise RuntimeError("cloud budget exhausted: condition incomplete, logs kept")
        tasks.sleep_until(end)
    finally:
        for p in procs:
            p.join(timeout=10)
        for p in procs:
            if p.is_alive():
                p.terminate()
                p.join()
        save(
            out / "measurement.json",
            {"start_ns": start, "end_ns": end, "exitcodes": [p.exitcode for p in procs]},
        )
    if any(p.exitcode != 0 for p in procs):
        raise RuntimeError("a vehicle or monitor process failed: condition incomplete")
    if not mock and uses_local(arch):
        save(out / "ollama_after.json", ollama.runtime(c))
    save(out / "complete.json", {"complete": True})


def request(models, scenario: dict, arch: str, arrival_ns: int, c: dict) -> dict:
    """One request from arrival to validated state. Scoring against the answer happens afterwards."""
    deadline_ms = c["deadline_ms"][scenario["deadline_class"]]
    limit = arrival_ns + int(deadline_ms * 1e6)
    route = new_route()
    row = {
        "scenario": scenario["id"],
        "command_type": scenario["category"],
        "arrival_ns": arrival_ns,
        "deadline_ms": deadline_ms,
    }
    try:
        if NOW() >= limit:
            raise CallError("queue_expired")
        response = handle(models, scenario, arch, limit, c, route)
        validate(scenario, response)
        row["response"] = response
    except (CallError, ValueError, KeyError, TypeError, jsonschema.ValidationError) as error:
        # A model failure is a measured outcome of this request, not a crash of the run.
        row["error"] = getattr(error, "kind", type(error).__name__)
        row["detail"] = str(error)[:300]
        row["quota_stop"] = is_quota(error)
    row["end_ns"] = NOW()
    row["latency_ms"] = (row["end_ns"] - arrival_ns) / 1e6
    row.update(route)
    # The reference evaluator applies the state only if valid and on time (atomic, no late commit).
    score = (
        {
            "semantic_correct": False,
            "on_time_correct": False,
            "actual_state": scenario["initial_state"],
        }
        if "response" not in row
        else ref.evaluate(scenario, row["response"], row["latency_ms"], deadline_ms)
    )
    row.update(
        semantic_correct=score["semantic_correct"],
        on_time_correct=score["on_time_correct"],
        result=row["response"]["response_type"] if "response" in row else row["error"],
    )
    return row


def _start_background(c: dict, load: str, start: int, end: int, out: Path, mock: bool) -> list:
    rate = c["background_rate"][load]
    procs = [
        mp.Process(target=tasks.periodic, args=(c, start, end, out / "periodic.jsonl")),
        mp.Process(
            target=monitor.sample_proc,
            args=(c["monitor_interval_s"], start, end, out / "resources.jsonl"),
        ),
    ]
    procs += [
        mp.Process(
            target=tasks.background,
            args=(c, rate, w, c["background_workers"], start, end, out / f"background_{w}.jsonl"),
        )
        for w in range(c["background_workers"] if rate > 0 else 0)
    ]
    if not mock:
        procs.append(
            mp.Process(
                target=monitor.capture_tegrastats,
                args=(c["monitor_interval_s"], start, end, out / "tegrastats.jsonl"),
            )
        )
    for p in procs:
        p.start()
    return procs
