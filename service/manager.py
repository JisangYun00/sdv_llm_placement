"""Service Manager: route one request through the chosen architecture to one response of valid shape.

The common command validator runs after this, on whatever response comes out.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import time

import jsonschema

from core.command import shape, validate
from service.errors import QUOTA_KINDS, CallError
from service.intent_risk import risk_reason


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

    def trace(decision, reason):
        if c.get("routing_trace"):
            route.update(routing_decision=decision, routing_reason=reason)

    def valid_policy(response):
        try:
            validate(scenario, response)
            return True
        except (ValueError, KeyError, TypeError, jsonschema.ValidationError):
            return False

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
            a = call("local", deadline=local_deadline)
            policy = c.get("selective_policy", "legacy")
            if policy in ("validated", "risk_aware") and not valid_policy(a):
                route["fallback_reason"] = "local_policy_invalid"
            elif policy == "risk_aware" and risk_reason(scenario["request"], a):
                route["fallback_reason"] = risk_reason(scenario["request"], a)
            else:
                trace("local", "risk_screen_pass" if policy == "risk_aware" else ("shape_policy_pass" if policy == "validated" else "shape_pass"))
                return a
        except (CallError, KeyError, ValueError, jsonschema.ValidationError) as error:
            # Local gave no usable answer: timeout, transport, invalid JSON or shape. A valid
            # reject or clarify is an answer and does not fall back.
            route["fallback_reason"] = getattr(error, "kind", type(error).__name__)
        trace("cloud", route["fallback_reason"])
        return call("cloud")
    if architecture == "parallel":
        with cf.ThreadPoolExecutor(2) as pool:
            local, cloud = pool.submit(call, "local"), pool.submit(call, "cloud")
            a, b = local.result(), cloud.result()
        if c["parallel_policy"] == "validated_cloud_priority":
            av, bv = valid_policy(a), valid_policy(b)
            if not av and not bv:
                trace("none", "both_policy_invalid")
                raise CallError("parallel_both_policy_invalid")
            if av and bv and _canonical(a) == _canonical(b):
                trace("local", "agreement")
                return a
            if bv:
                trace("cloud", "local_policy_invalid" if not av else "both_valid_disagree_cloud_priority")
                return b
            trace("local", "cloud_policy_invalid")
            return a
        if _canonical(a) == _canonical(b):
            trace("local", "agreement")
            return a
        if c["parallel_policy"] == "strict_agreement":
            raise CallError("parallel_disagreement")
        trace("local_fusion", "disagreement")
        return call("local", "fusion", evidence={"local": a, "cloud": b})
    raise ValueError(f"no LLM path for architecture {architecture!r}")


def is_quota(error: Exception) -> bool:
    return getattr(error, "kind", None) in QUOTA_KINDS


def _canonical(response: dict) -> str:
    """Same plan regardless of key or command order."""
    commands = sorted(response["commands"], key=lambda x: x["function"])
    return json.dumps({**response, "commands": commands}, sort_keys=True)
