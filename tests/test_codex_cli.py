import json
import os
import subprocess
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from service import codex_cli
from service.errors import CallError


class CodexTests(unittest.TestCase):
    def test_usage_not_double_counted(self):
        data = {"type": "turn.completed", "usage": {"input_tokens": 100,
                "cached_input_tokens": 90, "output_tokens": 20, "reasoning_output_tokens": 10}}
        self.assertEqual(codex_cli.parse_events(json.dumps(data))["total_tokens"], 120)

    def test_missing_usage_not_invented(self):
        self.assertIsNone(codex_cli.parse_events('{"type":"turn.completed"}')["total_tokens"])

    def test_tool_event_rejected(self):
        with self.assertRaises(CallError) as err:
            codex_cli.parse_events('{"type":"item.started","item":{"type":"command_execution"}}')
        self.assertEqual(err.exception.kind, "codex_tool_activity")

    def test_quota_error(self):
        with self.assertRaises(CallError) as err:
            codex_cli.parse_events('{"type":"turn.failed","error":{"message":"usage limit"}}')
        self.assertEqual(err.exception.kind, "http_429")

    def test_incomplete_and_malformed(self):
        for s in ('not json', '{"type":"turn.started"}'):
            with self.assertRaises(CallError):
                codex_cli.parse_events(s)

    def test_api_key_refused(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "do-not-print"}, clear=True):
            with self.assertRaises(CallError):
                codex_cli._env()

    def test_auth_preflight(self):
        c = {"codex_cli_confirmed": True, "codex_cli_version": "codex-cli test"}
        with patch.dict(os.environ, dict(HOME=str(Path.home()), USERPROFILE=str(Path.home())), clear=True), patch.object(codex_cli, "_run", side_effect=[
            subprocess.CompletedProcess([], 0, "codex-cli test", ""),
            subprocess.CompletedProcess([], 0, "", "Logged in using ChatGPT")]):
            self.assertEqual(codex_cli.check(c), "codex-cli test")

    def test_api_login_rejected(self):
        c = {"codex_cli_confirmed": True, "codex_cli_version": "codex-cli test"}
        with patch.dict(os.environ, dict(HOME=str(Path.home()), USERPROFILE=str(Path.home())), clear=True), patch.object(codex_cli, "_run", side_effect=[
            subprocess.CompletedProcess([], 0, "codex-cli test", ""),
            subprocess.CompletedProcess([], 0, "Logged in using an API key", "")]):
            with self.assertRaises(CallError):
                codex_cli.check(c)

    def test_invoke(self):
        def fake(cmd, env, timeout, **kwargs):
            Path(cmd[cmd.index("--output-last-message") + 1]).write_text('{"ok":true}')
            self.assertIn("--ignore-user-config", cmd)
            self.assertIn("--ephemeral", cmd)
            self.assertIn('forced_login_method="chatgpt"', cmd)
            self.assertEqual(kwargs["input"], "system\n\nuser")
            return subprocess.CompletedProcess(cmd, 0, '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":3}}', "")
        c = {"codex_cli_confirmed": True, "cloud_model": "test-model"}
        with patch.dict(os.environ, dict(HOME=str(Path.home()), USERPROFILE=str(Path.home())), clear=True), patch.object(codex_cli, "_run", side_effect=fake):
            raw, usage, _ = codex_cli.invoke(c, [{"content":"system"},{"content":"user"}], time.monotonic_ns()+int(10e9))
        self.assertEqual(json.loads(raw), {"ok": True})
        self.assertEqual(usage["total_tokens"], 13)

    def test_timeout(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired([], 1)):
            with self.assertRaises(CallError) as err:
                codex_cli._run([], {}, 1)
        self.assertEqual(err.exception.kind, "transport_or_timeout")


if __name__ == "__main__":
    unittest.main()
