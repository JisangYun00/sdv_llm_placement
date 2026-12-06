"""Provider routing regression: no real model calls."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from dataset import validate_dataset as ref
from service.backends import Models, check_cloud, oracle
from service.quota import Quota
from experiment.config import _needed


class CodexBackendIntegrationTests(unittest.TestCase):
    def test_cloud_routing_and_mock_never_calls_cli(self):
        scenario = ref.scenarios[0]
        answer = oracle(scenario)
        c = {"cloud_provider": "codex_cli"}
        limits = dict(rpm=9, rpd=9, tpm=9999, tpd=9999,
                      estimated_tokens_per_call=100, budget_fraction=1)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            q = Quota(limits, root / "ledger")
            log = root / "calls.jsonl"
            with patch("service.backends.codex_cli.invoke", return_value=(
                    json.dumps(answer), {"total_tokens": 12}, {"cli_duration_ms": 50})) as invoke:
                deadline = time.monotonic_ns() + int(5e9)
                self.assertEqual(Models(c, q, log).call("cloud", scenario, "direct", deadline), answer)
                self.assertEqual(Models(c, q, log, mock=True).call("cloud", scenario, "direct", deadline), answer)
                self.assertEqual(invoke.call_count, 1)
            rows = [json.loads(line) for line in log.read_text().splitlines()]
            self.assertEqual(rows[0]["cloud_provider"], "codex_cli")
            self.assertEqual(rows[0]["usage"]["total_tokens"], 12)
            self.assertTrue(rows[1]["mock"])
            self.assertEqual(q.usage()["rpd"], 1)

    def test_rejected_call_keeps_usage_and_diagnostics(self):
        from service.errors import CallError
        error = CallError("codex_tool_activity")
        error.codex_usage = {"total_tokens": 150}
        error.codex_diagnostics = {"blocked_items": ["command_execution"]}
        limits = dict(rpm=9, rpd=9, tpm=9999, tpd=9999,
                      estimated_tokens_per_call=100, budget_fraction=1)
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            q = Quota(limits, root / "ledger")
            log = root / "calls.jsonl"
            with patch("service.backends.codex_cli.invoke", side_effect=error):
                with self.assertRaises(CallError):
                    Models({"cloud_provider":"codex_cli"}, q, log).call(
                        "cloud", ref.scenarios[0], "direct", time.monotonic_ns()+int(5e9))
            row = json.loads(log.read_text())
            self.assertEqual(row["usage"]["total_tokens"], 150)
            self.assertEqual(row["codex_diagnostics"]["blocked_items"], ["command_execution"])
            self.assertEqual(q.usage()["tpd"], 150)

    def test_codex_preflight_routed(self):
        with patch("service.backends.codex_cli.check") as check:
            check_cloud({"cloud_provider": "codex_cli"})
            check.assert_called_once()

    def test_provider_specific_version_requirement(self):
        c = {"architectures": ["cloud"], "cloud_provider": "codex_cli"}
        self.assertTrue(_needed("codex_cli_version", c))
        self.assertFalse(_needed("claude_cli_version", c))
        c["cloud_provider"] = "claude_cli"
        self.assertFalse(_needed("codex_cli_version", c))
        self.assertTrue(_needed("claude_cli_version", c))


if __name__ == "__main__":
    unittest.main()
