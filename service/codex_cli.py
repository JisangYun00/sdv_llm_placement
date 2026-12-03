"""Subscription-authenticated Codex CLI backend; no API-key fallback."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from service.errors import CallError


_AUTH_OVERRIDES = (
    "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "CODEX_BASE_URL",
    "OPENAI_AUTH_TOKEN", "CODEX_AUTH_TOKEN", "CHATGPT_BASE_URL",
)


def binary(c: dict) -> str:
    return str(Path(c.get("codex_cli_path") or "~/sdv-tools/codex/codex").expanduser().resolve())


def _env() -> dict:
    if any(os.environ.get(k) for k in _AUTH_OVERRIDES):
        raise CallError("ambiguous_codex_auth", "Remove API-key/provider overrides for this run")
    # Use the same CODEX_HOME as the successful manual login. Never copy credentials.
    return dict(os.environ)


def _run(args, env, timeout, **kwargs):
    try:
        return subprocess.run(args, env=env, timeout=timeout, capture_output=True,
                              encoding="utf-8", errors="replace", check=False, **kwargs)
    except subprocess.TimeoutExpired:
        raise CallError("transport_or_timeout") from None
    except OSError:
        raise CallError("codex_launch_failed") from None


def version(c: dict) -> str:
    r = _run([binary(c), "--version"], _env(), 10)
    if r.returncode or not r.stdout.strip().startswith("codex-cli "):
        raise CallError("codex_version_unavailable")
    return r.stdout.strip()


def check(c: dict) -> str:
    if c.get("codex_cli_confirmed") is not True:
        raise CallError("cli_usage_confirmation_required")
    v = version(c)
    if v != c.get("codex_cli_version"):
        raise CallError("codex_version_mismatch", v)
    r = _run([binary(c), "login", "status"], _env(), 10)
    status = (r.stdout + " " + r.stderr).lower()
    if r.returncode or "logged in using chatgpt" not in status:
        raise CallError("codex_chatgpt_login_required")
    return v


def _failure(text: str) -> CallError:
    text = text.lower()
    if any(x in text for x in ("rate limit", "usage limit", "limit reached", "429", "quota exceeded", "out of credits")):
        return CallError("http_429")
    if any(x in text for x in ("unauthorized", "not logged in", "authentication failed", "401")):
        return CallError("codex_chatgpt_login_required")
    return CallError("codex_cli_failed")


def parse_events(stdout: str) -> dict:
    """Reject failed turns and tool activity; return only provider-reported usage."""
    completed = []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            kind = event["type"]
            if not isinstance(kind, str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            raise CallError("codex_invalid_event") from None
        if kind in ("turn.failed", "error"):
            raise _failure(json.dumps(event))
        if kind.startswith("item."):
            item = event.get("item") or {}
            # Never accept a tool-assisted answer as a model-only measurement.
            if not isinstance(item, dict) or item.get("type") not in ("agent_message", "reasoning", "plan"):
                raise CallError("codex_tool_activity")
        if kind == "turn.completed":
            completed.append(event.get("usage") or {})
    if len(completed) != 1 or not isinstance(completed[0], dict):
        raise CallError("codex_incomplete_turn")
    u = completed[0]
    usage = {k: u[k] for k in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
             if type(u.get(k)) is int and u[k] >= 0}
    # Cached input is part of input_tokens; reasoning is part of output_tokens.
    usage["total_tokens"] = (usage["input_tokens"] + usage["output_tokens"]
                             if "input_tokens" in usage and "output_tokens" in usage else None)
    return usage


def invoke(c: dict, messages: list, deadline_ns: int) -> tuple:
    if c.get("codex_cli_confirmed") is not True:
        raise CallError("cli_usage_confirmation_required")
    env = _env()
    start = time.monotonic_ns()
    remaining = (deadline_ns - start) / 1e9
    if remaining <= 0:
        raise CallError("timeout", "before call")
    with tempfile.TemporaryDirectory(prefix="sdv-codex-") as td:
        answer = Path(td) / "answer.json"
        # Codex exec has one prompt channel. Preserve the common system/user contents,
        # but disclose the role framing difference relative to HTTP/Ollama.
        prompt = messages[0]["content"] + "\n\n" + messages[1]["content"]
        cmd = [binary(c), "-a", "never", "exec", "--skip-git-repo-check",
               "--sandbox", "read-only", "--json", "--ephemeral", "--ignore-user-config",
               "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"',
               "-c", 'web_search="disabled"', "-c", "mcp_servers={}",
               "-c", "features.shell_tool=false", "-c", "features.unified_exec=false",
               "-c", "features.apps=false", "-c", "features.hooks=false",
               "--output-last-message", str(answer)]
        if c.get("cloud_model"):
            cmd += ["--model", c["cloud_model"]]
        # No automatic model substitutions, retries, or API-key fallback.
        done = _run(cmd + ["-"], env, remaining, input=prompt, cwd=td)
        if done.returncode:
            raise _failure(done.stdout + " " + done.stderr)
        usage = parse_events(done.stdout)
        if not answer.is_file():
            raise CallError("codex_missing_answer")
        raw = answer.read_text(encoding="utf-8").strip()
        try:
            if not isinstance(json.loads(raw), dict):
                raise ValueError
        except ValueError:
            raise CallError("invalid_json") from None
    return raw, usage, {"cli_duration_ms": (time.monotonic_ns() - start) / 1e6,
                        "cli_version": c.get("codex_cli_version"),
                        "cloud_model_requested": c.get("cloud_model")}
