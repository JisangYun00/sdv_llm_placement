"""What a model may send and the only rule that turns a response into a new vehicle state.

The validator never reads the scenario's expected answer; scoring does that after the run.
"""

from __future__ import annotations

import jsonschema

from dataset import validate_dataset as ref

_SCHEMA = jsonschema.Draft202012Validator(ref.load("response_schema.json"))


def shape(response: dict) -> dict:
    """Raise unless the response has the common JSON form. Same check for every architecture."""
    _SCHEMA.validate(response)
    kind = response["response_type"]
    if kind != "query" and response["query_values"]:
        raise ValueError("query_values outside query")
    if kind != "clarify" and response["clarification_topic"] is not None:
        raise ValueError("clarification_topic outside clarify")
    if kind != "execute" and response["commands"]:
        raise ValueError("commands outside execute")
    if kind == "clarify" and not response["clarification_topic"]:
        raise ValueError("clarify without topic")
    if kind == "reject" and not response["reason_code"]:
        raise ValueError("reject without reason_code")
    if kind not in ("reject", "no_change") and response["reason_code"] is not None:
        raise ValueError("unexpected reason_code")
    return response


def validate(scenario: dict, response: dict) -> dict:
    """Candidate state after all commands, or ValueError. All commands apply or none do."""
    shape(response)
    state = scenario["initial_state"].copy()
    ctx = scenario["context"]
    seen = set()
    for command in response["commands"]:
        key, value = command["function"], command["value"]
        allowed = (
            key in ref.fields
            and key not in seen
            and key in ctx["available_functions"]
            and key not in ctx["locked_functions"]
            and ctx["state_trusted"]
            and (ctx["independent_climate"] or key not in ("DRIVER_TEMP", "PASSENGER_TEMP"))
            and ref.valid(key, value, scenario)
        )
        if not allowed:
            raise ValueError(f"invalid write {key}")
        seen.add(key)
        state[key] = value
    if not ref.invariant(state):
        raise ValueError("state invariant")
    return state
