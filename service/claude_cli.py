"""Official Claude CLI as a cloud backend. Uses the user's own login; never reads or stores tokens."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from service.errors import CallError

_LIMIT_WORDS = ("rate limit", "usage limit", "limit reached", "out of extra usage", "429")
# Any of these would bill an API key instead of the subscription login, so refuse to run.
_OTHER_AUTH = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_CODE_OAUTH_TOKEN",
    "ANTHROPIC_BASE_URL",
    "CLAUDE_CODE_USE_BEDROCK",
    "CLAUDE_CODE_USE_VERTEX",
    "CLAUDE_CODE_USE_FOUNDRY",
)


def check(c: dict) -> str:
    """Installed version must equal the frozen one, and the user must be logged in with claude.ai."""
    if c.get("claude_cli_confirmed") is not True:
        raise CallError("cli_usage_confirmation_required")
    if not shutil.which("claude"):
        raise CallError("claude_not_installed")
    version = subprocess.run(
        ["claude", "--version"], capture_output=True, text=True, timeout=10, check=True
    ).stdout.strip()
    if version != c.get("claude_cli_version"):
        raise CallError("claude_version_mismatch", version)
    auth = subprocess.run(
        ["claude", "auth", "status"], capture_output=True, text=True, timeout=10, check=False
    )
    try:
        state = json.loads(auth.stdout)
    except ValueError:
        raise CallError("cli_auth_status_invalid") from None
    if (
        auth.returncode
        or state.get("loggedIn") is not True
        or state.get("authMethod") != "claude.ai"
    ):
        raise CallError("claude_account_login_required")
    return version


def invoke(c: dict, messages: list, deadline_ns: int) -> tuple:
    """(raw text, usage, metadata) for one single-turn, tool-free CLI call."""
    if c.get("claude_cli_confirmed") is not True:
        raise CallError("cli_usage_confirmation_required")
    remaining = (deadline_ns - time.monotonic_ns()) / 1e9
    if remaining <= 0:
        raise CallError("timeout", "before call")
    if any(os.environ.get(k) for k in _OTHER_AUTH):
        raise CallError("ambiguous_cli_auth")
    with tempfile.TemporaryDirectory(prefix="sdv-claude-") as td:
        mcp = Path(td) / "mcp.json"
        mcp.write_text('{"mcpServers":{}}')
        system = Path(td) / "system.txt"
        system.write_text(messages[0]["content"], encoding="utf-8")
        cmd = [
            "claude",
            "-p",
            "--output-format",
            "json",
            "--model",
            c["cloud_model"],
            "--restricted",
            "--safe-mode",
            "--tools",
            "",
            "--disallowedTools",
            "mcp__*",
            "--strict-mcp-config",
            "--mcp-config",
            str(mcp),
            "--setting-sources",
            "",
            "--no-session-persistence",
            "--max-turns",
            "1",
            "--system-prompt-file",
            str(system),
        ]
        try:
            done = subprocess.run(
                cmd,
                input=messages[1]["content"],
                encoding="utf-8",
                capture_output=True,
                cwd=td,
                timeout=remaining,
                check=False,
            )
        except subprocess.TimeoutExpired:
            raise CallError("transport_or_timeout") from None
        except OSError:
            raise CallError("cli_launch_failed") from None
    if done.returncode:
        raise _failure(done.stdout + " " + done.stderr)
    try:
        data = json.loads(done.stdout)
    except ValueError:
        raise CallError("cli_invalid_envelope") from None
    if not isinstance(data, dict):
        raise CallError("cli_invalid_envelope")
    if data.get("is_error") or data.get("subtype") != "success":
        raise _failure(str(data.get("result", "")))
    if data.get("permission_denials"):
        raise CallError("cli_tool_attempt")
    raw, usage = data.get("result"), data.get("usage") or {}
    if not isinstance(raw, str):
        raise CallError("cli_invalid_result")
    keys = (
        "input_tokens",
        "output_tokens",
        "cache_creation_input_tokens",
        "cache_read_input_tokens",
    )
    total = sum(usage.get(k) or 0 for k in keys) if any(k in usage for k in keys) else None
    meta = {
        "cli_duration_ms": data.get("duration_ms"),
        "cli_api_duration_ms": data.get("duration_api_ms"),
    }
    return raw, dict(usage, total_tokens=total), meta


def _failure(text: str) -> CallError:
    text = text.lower()
    return CallError("http_429" if any(w in text for w in _LIMIT_WORDS) else "cli_failed")
