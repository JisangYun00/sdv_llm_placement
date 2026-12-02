"""Experiment conditions and the request sample. Pure: the caller supplies config and scenarios."""

from __future__ import annotations

import collections
import random

# One row per architecture: whether it calls the local model and the cloud model.
ARCHITECTURE_USES = {
    "baseline": (False, False),
    "local": (True, False),
    "cloud": (False, True),
    "selective": (True, True),
    "parallel": (True, True),
}
LOADS = ("low", "high")


def uses_local(architecture: str) -> bool:
    return ARCHITECTURE_USES[architecture][0]


def uses_cloud(architecture: str) -> bool:
    return ARCHITECTURE_USES[architecture][1]


def sample(scenarios: list, n: int, seed: int) -> list:
    """Stratified sample: every category gets n // categories requests, the rest spread by seed."""
    groups = collections.defaultdict(list)
    for s in scenarios:
        groups[s["category"]].append(s["id"])
    if not len(groups) <= n <= len(scenarios):
        raise ValueError(f"questions must be {len(groups)}..{len(scenarios)}")
    rng = random.Random(seed)
    categories = sorted(groups)
    rng.shuffle(categories)
    base, extra = divmod(n, len(categories))
    chosen = []
    for i, category in enumerate(categories):
        chosen += rng.sample(sorted(groups[category]), base + (i < extra))
    return sorted(chosen)


def runs(c: dict, scenarios: list) -> tuple:
    """(selected ids, runs). Each repeat block replays one request order and shuffles condition order."""
    architectures, loads = c["architectures"], c["loads"]
    if not architectures or not set(architectures) <= set(ARCHITECTURE_USES):
        raise ValueError(f"architectures must be a subset of {sorted(ARCHITECTURE_USES)}")
    if not loads or not set(loads) <= set(LOADS):
        raise ValueError(f"loads must be a subset of {LOADS}")
    if type(c["repeats"]) is not int or c["repeats"] < 1:
        raise ValueError("repeats must be a positive integer")
    ids = sample(scenarios, c["questions"], c["seed"])
    planned = []
    for repeat in range(1, c["repeats"] + 1):
        order = ids.copy()
        random.Random(c["seed"] + repeat).shuffle(order)
        block = [
            {
                "id": f"{a}-{load}-r{repeat:02}",
                "architecture": a,
                "load": load,
                "repeat": repeat,
                "scenario_ids": [] if a == "baseline" else order,
            }
            for a in architectures
            for load in loads
        ]
        random.Random(c["seed"] + 10000 + repeat).shuffle(block)
        planned += block
    return ids, planned
