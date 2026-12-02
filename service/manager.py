"""Service Manager: route one request through the chosen architecture to one response of valid shape.

The common command validator runs after this, on whatever response comes out.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import time

import jsonschema

from core.command import shape
from service.errors import QUOTA_KINDS, CallError


def new_route() -> dict:
    return {"cloud_called": False, "fallback_reason": None}


def handle(
    models, scenario: dict, architecture: str, deadline_ns: int, c: dict, route: dict
) -> dict:
    """Response for one request. Fills `route` as it goes, so it is accurate even when this raises."""

    def call(provider, stage="direct", deadline=deadline_ns, evidence=None):
        if provider == "cloud":
            route["cloud_called"] = True
        return shape(models.call(provider, scenario, stage, deadline, evidence))

    if architecture == "local":
        return call("local")
    if architecture == "cloud":
        return call("cloud")
    if architecture == "selective":
        # Local gets a fixed share of the deadline so a fallback still has time to answer.
        local_deadline = min(
            deadline_ns, time.monotonic_ns() + int(c["selective_local_budget_ms"] * 1e6)
        )
        try:
            return call("local", deadline=local_deadline)
        except (CallError, KeyError, ValueError, jsonschema.ValidationError) as error:
            # Local gave no usable answer: timeout, transport, invalid JSON or shape. A valid
            # reject or clarify is an answer and does not fall back.
            route["fallback_reason"] = getattr(error, "kind", type(error).__name__)
        return call("cloud")
    if architecture == "parallel":
        with cf.ThreadPoolExecutor(2) as pool:
            local, cloud = pool.submit(call, "local"), pool.submit(call, "cloud")
            a, b = local.result(), cloud.result()
        if _canonical(a) == _canonical(b):
            return a
        if c["parallel_policy"] == "strict_agreement":
            raise CallError("parallel_disagreement")
        return call("local", "fusion", evidence={"local": a, "cloud": b})
    raise ValueError(f"no LLM path for architecture {architecture!r}")


def is_quota(error: Exception) -> bool:
    return getattr(error, "kind", None) in QUOTA_KINDS


def _canonical(response: dict) -> str:
    """Same plan regardless of key or command order."""
    commands = sorted(response["commands"], key=lambda x: x["function"])
    return json.dumps({**response, "commands": commands}, sort_keys=True)
