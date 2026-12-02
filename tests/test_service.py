import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from dataset import validate_dataset as ref
from service.backends import Models, oracle
from service.errors import CallError
from service.manager import handle, new_route
from service.quota import Quota

S = {s["id"]: s for s in ref.scenarios}["AI01"]
ANSWER = oracle(S)
C = {"selective_local_budget_ms": 1000, "parallel_policy": "local_judge"}


class FakeModels:
    """Scripted provider answers; an Exception value is raised instead of returned."""

    def __init__(self, **answers):
        self.answers, self.calls = answers, []

    def call(self, provider, scenario, stage, deadline_ns, evidence=None):
        self.calls.append((provider, stage))
        answer = self.answers[
            f"{provider}_{stage}" if f"{provider}_{stage}" in self.answers else provider
        ]
        if isinstance(answer, Exception):
            raise answer
        return answer


def deadline():
    return time.monotonic_ns() + int(5e9)


class ManagerTests(unittest.TestCase):
    def test_selective_keeps_a_valid_local_answer(self):
        m, route = FakeModels(local=ANSWER, cloud=ANSWER), new_route()
        handle(m, S, "selective", deadline(), C, route)
        self.assertEqual(m.calls, [("local", "direct")])
        self.assertEqual(route, {"cloud_called": False, "fallback_reason": None})

    def test_selective_keeps_a_local_rejection(self):
        reject = {**ANSWER, "response_type": "reject", "commands": [], "reason_code": "UNSUPPORTED"}
        m = FakeModels(local=reject, cloud=ANSWER)
        self.assertEqual(handle(m, S, "selective", deadline(), C, new_route()), reject)

    def test_selective_falls_back_on_timeout_and_bad_shape(self):
        for failure, reason in (
            (CallError("timeout"), "timeout"),
            ({"oops": 1}, "ValidationError"),
        ):
            m, route = FakeModels(local=failure, cloud=ANSWER), new_route()
            self.assertEqual(handle(m, S, "selective", deadline(), C, route), ANSWER)
            self.assertEqual(route, {"cloud_called": True, "fallback_reason": reason})

    def test_parallel_agreement_ignores_key_order(self):
        reordered = json.loads(json.dumps(dict(reversed(list(ANSWER.items())))))
        m = FakeModels(local=ANSWER, cloud=reordered)
        handle(m, S, "parallel", deadline(), C, new_route())
        self.assertNotIn(("local", "fusion"), m.calls)

    def test_parallel_disagreement_asks_local_to_reconcile(self):
        other = {
            **ANSWER,
            "response_type": "clarify",
            "commands": [],
            "clarification_topic": "desired_action",
        }
        m = FakeModels(local=ANSWER, cloud=other, local_fusion=ANSWER)
        handle(m, S, "parallel", deadline(), C, new_route())
        self.assertIn(("local", "fusion"), m.calls)

    def test_cloud_failure_marks_cloud_called(self):
        route = new_route()
        with self.assertRaises(CallError):
            handle(FakeModels(cloud=CallError("http_429")), S, "cloud", deadline(), C, route)
        self.assertTrue(route["cloud_called"])


class QuotaTests(unittest.TestCase):
    def test_reservation_stops_at_the_limit(self):
        with tempfile.TemporaryDirectory() as td:
            q = Quota(
                {
                    "rpm": 2,
                    "rpd": 4,
                    "tpm": 20,
                    "tpd": 40,
                    "estimated_tokens_per_call": 8,
                    "budget_fraction": 1,
                },
                Path(td) / "ledger",
            )
            q.settle(q.reserve(), 10)
            self.assertEqual(q.usage()["tpm"], 10)
            q.reserve()
            with self.assertRaises(CallError):
                q.reserve()


class BackendTests(unittest.TestCase):
    def test_anthropic_http_call_logs_without_the_key(self):
        c = {
            "cloud_provider": "anthropic_api",
            "cloud_model": "m",
            "max_tokens": 64,
            "temperature": 0,
        }
        limits = {
            "rpm": 9,
            "rpd": 9,
            "tpm": 9999,
            "tpd": 9999,
            "estimated_tokens_per_call": 100,
            "budget_fraction": 1,
        }
        res = MagicMock()
        res.__enter__.return_value = res
        res.read.return_value = json.dumps(
            {
                "content": [{"type": "text", "text": json.dumps(ANSWER)}],
                "usage": {"input_tokens": 50, "output_tokens": 5},
            }
        ).encode()
        with tempfile.TemporaryDirectory() as td, patch.dict(
            os.environ, {"ANTHROPIC_API_KEY": "secret-x"}
        ), patch("urllib.request.urlopen", return_value=res) as stub:
            log = Path(td) / "calls.jsonl"
            m = Models(c, Quota(limits, Path(td) / "ledger"), log)
            self.assertEqual(m.call("cloud", S, "direct", deadline()), ANSWER)
            self.assertEqual(
                stub.call_args.args[0].full_url, "https://api.anthropic.com/v1/messages"
            )
            self.assertNotIn("secret-x", log.read_text())
            self.assertEqual(json.loads(log.read_text())["usage"]["total_tokens"], 55)


if __name__ == "__main__":
    unittest.main()
