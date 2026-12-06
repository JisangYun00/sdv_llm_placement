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
            self.assertTrue(kwargs["input"].startswith("system\n\nuser\n\n"))
            self.assertIn("features.code_mode_host=false", cmd)
            self.assertIn("Do not call tools", kwargs["input"])
            return subprocess.CompletedProcess(cmd, 0, '{"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":3}}', "")
        c = {"codex_cli_confirmed": True, "cloud_model": "test-model"}
        with patch.dict(os.environ, dict(HOME=str(Path.home()), USERPROFILE=str(Path.home())), clear=True), patch.object(codex_cli, "_run", side_effect=fake):
            raw, usage, _ = codex_cli.invoke(c, [{"content":"system"},{"content":"user"}], time.monotonic_ns()+int(10e9))
        self.assertEqual(json.loads(raw), {"ok": True})
        self.assertEqual(usage["total_tokens"], 13)

    def test_error_item_is_not_tool_activity(self):
        stream = '\n'.join(['{"type":"item.completed","item":{"type":"error","message":"private text"}}',
                            '{"type":"turn.completed","usage":{"input_tokens":100,"output_tokens":5}}'])
        with self.assertRaises(CallError) as ctx:
            codex_cli.parse_events(stream)
        self.assertEqual(ctx.exception.kind, "codex_item_error")
        self.assertEqual(ctx.exception.codex_usage["total_tokens"], 105)
        self.assertNotIn("private text", str(ctx.exception.codex_diagnostics))

    def test_all_tool_types_remain_blocked(self):
        for typ in ("command_execution", "file_change", "mcp_tool_call", "collab_tool_call", "web_search", "todo_list", "plan"):
            with self.subTest(typ=typ), self.assertRaises(CallError) as ctx:
                codex_cli.parse_events(json.dumps({"type":"item.started","item":{"type":typ}}))
            self.assertEqual(ctx.exception.kind, "codex_tool_activity")
            self.assertEqual(ctx.exception.codex_diagnostics["blocked_items"], [typ])

    def test_unknown_event_fails_closed(self):
        for event in ({"type":"item.started","item":{"type":"future_tool"}}, {"type":"future.event"}):
            with self.assertRaises(CallError) as ctx:
                codex_cli.parse_events(json.dumps(event))
            self.assertEqual(ctx.exception.kind, "codex_unknown_event")

    def test_quota_priority_and_usage_on_failure(self):
        stream = '\n'.join(['{"type":"item.started","item":{"type":"command_execution"}}',
                            '{"type":"turn.failed","error":{"message":"usage limit"}}',
                            '{"type":"turn.completed","usage":{"input_tokens":20,"output_tokens":3}}'])
        with self.assertRaises(CallError) as ctx:
            codex_cli.parse_events(stream)
        self.assertEqual(ctx.exception.kind, "http_429")
        self.assertEqual(ctx.exception.codex_usage["total_tokens"], 23)

    def test_normal_event_stream(self):
        stream = '\n'.join(json.dumps(x) for x in [
            {"type":"thread.started"}, {"type":"turn.started"},
            {"type":"item.completed","item":{"type":"reasoning"}},
            {"type":"item.completed","item":{"type":"agent_message"}},
            {"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":2}}])
        self.assertEqual(codex_cli.parse_events(stream)["total_tokens"], 12)

    def test_pilot_completed_nonfatal_item(self):
        answer = '{"response_type":"execute"}'
        events = [{"type":"item.completed","item":{"type":"error","message":"Code Mode is unavailable"}},
                  {"type":"item.completed","item":{"type":"agent_message","text":answer}},
                  {"type":"turn.completed","usage":{"input_tokens":15253,"output_tokens":52}}]
        stream = "\n".join(map(json.dumps, events))
        diagnostics = {}
        usage = codex_cli.parse_events(stream, pilot_allow_nonfatal=True,
                                      final_answer=answer, diagnostics_out=diagnostics)
        self.assertEqual(usage["total_tokens"], 15305)
        self.assertTrue(diagnostics["pilot_warning_accepted"])
        self.assertEqual(diagnostics["error_categories"], ["code_mode_host"])
        with self.assertRaises(CallError):
            codex_cli.parse_events(stream, final_answer=answer)

    def test_pilot_never_waives_fatal_or_tool_activity(self):
        answer = '{"ok":true}'
        tail = [{"type":"item.completed","item":{"type":"agent_message","text":answer}},
                {"type":"turn.completed","usage":{}}]
        for event in ({"type":"turn.failed","error":{"message":"bad"}},
                      {"type":"item.completed","item":{"type":"error","message":"usage limit"}},
                      {"type":"item.completed","item":{"type":"error","message":"permission denied"}},
                      {"type":"item.completed","item":{"type":"command_execution"}},
                      {"type":"future.event"}):
            stream = "\n".join(map(json.dumps, [event]+tail))
            with self.subTest(event=event), self.assertRaises(CallError):
                codex_cli.parse_events(stream, pilot_allow_nonfatal=True, final_answer=answer)

    def test_pilot_requires_matching_final_and_success_exit(self):
        events = [{"type":"item.completed","item":{"type":"error","message":"Code Mode is unavailable because failed to spawn code-mode host"}},
                  {"type":"item.completed","item":{"type":"agent_message","text":"{}"}},
                  {"type":"turn.completed","usage":{}}]
        stream = "\n".join(map(json.dumps, events))
        for answer, rc in ((None, 0), ('{"different":true}', 0), ('{}', 1)):
            with self.assertRaises(CallError):
                codex_cli.parse_events(stream, rc, pilot_allow_nonfatal=True, final_answer=answer)

    def test_invoke_pilot_warning_and_strict_main(self):
        answer = '{"ok":true}'
        stream = "\n".join(map(json.dumps, [
            {"type":"item.completed","item":{"type":"error","message":"Code Mode is unavailable because failed to spawn code-mode host"}},
            {"type":"item.completed","item":{"type":"agent_message","text":answer}},
            {"type":"turn.completed","usage":{"input_tokens":15253,"output_tokens":52}}]))
        def fake(cmd, env, timeout, **kwargs):
            Path(cmd[cmd.index("--output-last-message") + 1]).write_text(answer)
            return subprocess.CompletedProcess(cmd, 0, stream, "")
        c = {"codex_cli_confirmed":True,"pilot_confirmed":False,"codex_pilot_allow_nonfatal":True}
        messages = [{"content":"system"},{"content":"user"}]
        with patch.dict(os.environ, dict(HOME=str(Path.home()), USERPROFILE=str(Path.home())), clear=True), patch.object(codex_cli, "_run", side_effect=fake):
            raw, usage, meta = codex_cli.invoke(c, messages, time.monotonic_ns()+int(10e9))
            self.assertEqual(raw, answer)
            self.assertEqual(usage["total_tokens"], 15305)
            self.assertTrue(meta["codex_diagnostics"]["pilot_warning_accepted"])
            c["pilot_confirmed"] = True
            with self.assertRaises(CallError):
                codex_cli.invoke(c, messages, time.monotonic_ns()+int(10e9))

    def test_unknown_item_warning_is_not_waived(self):
        answer = '{"ok":true}'
        stream = "\n".join(map(json.dumps, [
            {"type":"item.completed","item":{"type":"error","message":"unclassified notice"}},
            {"type":"item.completed","item":{"type":"agent_message","text":answer}},
            {"type":"turn.completed","usage":{"input_tokens":10,"output_tokens":2}}]))
        with self.assertRaises(CallError):
            codex_cli.parse_events(stream, pilot_allow_nonfatal=True, final_answer=answer)

    def test_timeout(self):
        with patch("subprocess.run", side_effect=subprocess.TimeoutExpired([], 1)):
            with self.assertRaises(CallError) as err:
                codex_cli._run([], {}, 1)
        self.assertEqual(err.exception.kind, "transport_or_timeout")


if __name__ == "__main__":
    unittest.main()
