"""The prompt every model receives. Local and cloud get the same bytes for the same request."""

from __future__ import annotations

import json

from dataset import validate_dataset as ref

_FUNCTIONS = ref.F
_CONSTRAINTS = ref.load("vehicle_constraints.json")
_POLICY = {
    k: v
    for k, v in ref.policy.items()
    if k not in ("scoring", "notes", "deadline_ms", "deadline_initial_candidates_ms")
}

SYSTEM = (
    "You are a simulated vehicle command planner. Output JSON only, using the supplied schema. "
    "Never actuate real hardware. Use the scenario state, preferences and policy; do not invent "
    "functions. All changes atomic. Use execute, query, clarify, reject or no_change. Unrequested "
    "functions must not be written, even with same value. For explicit out-of-range reject "
    "OUT_OF_RANGE; unsupported reject UNSUPPORTED; boundary with no possible change use no_change "
    "AT_LIMIT where appropriate. Unknown intent or conflicting requests clarify using a short "
    "snake_case topic. Query returns typed values, including LEFT_WINDOW_OPEN derived from "
    "LEFT_WINDOW. For other responses query_values is {}. Nonexecute commands must be []. Use null "
    "for irrelevant reason_code and clarification_topic. HVAC means simulated AC power; heat/vent "
    "ON defaults to 1; OFF is 0. Do not include prose outside JSON. Context notes are scenario "
    "policies. "
    "Clarification vocabulary: temperature_target, temperature_direction, seat_target, "
    "conflicting_power, alternative_dehumidification, discomfort_cause, desired_action, "
    "affected_function, preferences, ventilation_alternative. "
)
INSTRUCTIONS = {
    "direct": "Produce final plan.",
    "fusion": "Reconcile both independent candidate plans against the context and produce one "
    "final plan; do not blindly merge.",
}


def compact(value) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


# Stable across requests, so a provider prompt cache can reuse it.
# Key order matches v0.5 prefix_v2, so pilot prompts from v0.5 and this repo are the same bytes.
_PREFIX = SYSTEM + compact(
    {
        "functions": {
            k: {a: b for a, b in v.items() if a != "default"}
            for k, v in _FUNCTIONS["functions"].items()
        },
        "constraints": _CONSTRAINTS,
        "policy": _POLICY,
        "schema": {
            "response_type": "execute|query|clarify|reject|no_change",
            "commands": [
                {"function": "one function name", "value": "typed boolean, integer, or string"}
            ],
            "query_values": {},
            "clarification_topic": None,
            "reason_code": None,
        },
        "profiles": _FUNCTIONS["profiles"],
        "read_only_query_fields": _FUNCTIONS["read_only_query_fields"],
        "unsupported": _FUNCTIONS["unsupported"],
        "schema_rule": "Exactly these five keys; clarification_topic and reason_code are string or "
        "null; query_values is a mapping to typed primitive values.",
    }
)


def messages(scenario: dict, stage: str, evidence=None) -> list:
    """Chat messages. Only request, initial state and context leave the scenario; never the answer."""
    user = {
        "scenario": {k: scenario[k] for k in ("request", "initial_state", "context")},
        "instruction": INSTRUCTIONS[stage],
    }
    if evidence is not None:
        user["candidate_evidence"] = evidence
    return [{"role": "system", "content": _PREFIX}, {"role": "user", "content": compact(user)}]
