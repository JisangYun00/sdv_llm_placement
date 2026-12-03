"""Subscription-authenticated Codex CLI backend; no API-key fallback."""
from __future__ import annotations

import json
import hashlib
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


# Feature names verified against the rust-v0.173.0 release source.
_DISABLED = ("shell_tool", "unified_exec", "apps", "hooks", "code_mode",
             "code_mode_only", "code_mode_host", "skill_search", "multi_agent",
             "multi_agent_v2", "tool_suggest", "sleep_tool", "standalone_web_search")
_TOOL_ITEMS = {"command_execution", "file_change", "mcp_tool_call",
               "collab_tool_call", "web_search", "todo_list", "plan"}


def _usage(u):
    if not isinstance(u, dict):
        u = {}
    usage = {k: u[k] for k in ("input_tokens", "cached_input_tokens",
             "cache_write_input_tokens", "output_tokens", "reasoning_output_tokens")
             if type(u.get(k)) is int and u[k] >= 0}
    usage["total_tokens"] = (usage["input_tokens"] + usage["output_tokens"]
                             if "input_tokens" in usage and "output_tokens" in usage else None)
    return usage


def _safe_type(value):
    # Only event identifiers, never arbitrary payloads, commands or credentials.
    import re
    return value if isinstance(value, str) and re.fullmatch(r"[a-z_][a-z0-9_.]{0,63}", value) else "unknown"


def _error_category(message):
    """Classify locally; never persist arbitrary provider text or credentials."""
    if not isinstance(message, str):
        return "missing_message"
    text = message.lower()
    for category, terms in (
        ("code_mode_host", ("code-mode host", "code mode is unavailable", "codex-code-mode-host")),
        ("feature_configuration", ("deprecated feature", "unknown feature", "removed feature")),
        ("sandbox", ("sandbox", "permission denied")),
        ("network", ("connection", "network", "timeout", "timed out")),
        ("authentication", ("unauthorized", "authentication", "not logged in", "forbidden", "401", "403")),
        ("quota", ("rate limit", "usage limit", "quota", "429", "credits")),
    ):
        if any(term in text for term in terms):
            return category
    return "unclassified"


def parse_events(stdout: str, returncode=0, stderr="", *,
                 pilot_allow_nonfatal=False, final_answer=None, diagnostics_out=None) -> dict:
    """Inspect the entire stream; retain reported usage even on rejected turns."""
    completed, failures, blocked, item_errors, unknown = [], [], [], [], []
    malformed = False
    final_messages, error_categories, error_fingerprints = [], [], []
    for line in stdout.splitlines():
        if not line.strip():
            continue
        try:
            event = json.loads(line)
            kind = event["type"]
            if not isinstance(kind, str):
                raise ValueError
        except (ValueError, KeyError, TypeError):
            malformed = True
            continue
        if kind in ("turn.failed", "error"):
            failures.append(_failure(json.dumps(event)))
        elif kind in ("item.started", "item.updated", "item.completed"):
            item = event.get("item")
            typ = item.get("type") if isinstance(item, dict) else None
            if typ in ("agent_message", "reasoning"):
                if typ == "agent_message" and kind == "item.completed":
                    final_messages.append(item.get("text"))
                continue
            if typ == "error":
                item_errors.append("error")
                message = item.get("message")
                error_categories.append(_error_category(message))
                if isinstance(message, str):
                    error_fingerprints.append(hashlib.sha256(message.encode("utf-8")).hexdigest()[:16])
                failures.append(_failure(json.dumps(item)))
            elif isinstance(typ, str) and typ in _TOOL_ITEMS:
                blocked.append(typ)
            else:
                unknown.append(_safe_type(typ))
        elif kind == "turn.completed":
            completed.append(event.get("usage", {}))
        elif kind not in ("thread.started", "turn.started"):
            unknown.append(_safe_type(kind))
    # A pilot may inspect a completed response despite a nonfatal error item.
    # Require the last completed agent message to match the output file exactly
    # as JSON. This is NOT permission to ignore fatal events or tool activity.
    matches = False
    if final_messages and isinstance(final_messages[-1], str) and isinstance(final_answer, str):
        try:
            a, b = json.loads(final_messages[-1]), json.loads(final_answer)
            matches = isinstance(a, dict) and isinstance(b, dict) and a == b
        except ValueError:
            pass
    fatal_stream = any(e.kind in ("http_429", "codex_chatgpt_login_required") for e in failures)
    # Nonfatal item failures only: a top-level error or turn.failed is never waived.
    # Count separately rather than infer from process exit status.
    top_level_failure = False
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
            if isinstance(event, dict) and event.get("type") in ("turn.failed", "error"):
                top_level_failure = True
        except ValueError:
            pass
    warning_accepted = bool(pilot_allow_nonfatal and item_errors and matches
        and not returncode and not blocked and not unknown and not malformed
        and not fatal_stream and not top_level_failure
        and set(error_categories) == {"code_mode_host"}
        and len(completed) == 1 and isinstance(completed[0], dict))
    usage = _usage(completed[0]) if len(completed) == 1 else _usage({})
    if returncode:
        failures.append(_failure(stderr))
    error = next((e for e in failures if e.kind == "http_429"), None)
    if error is None:
        error = next((e for e in failures if e.kind == "codex_chatgpt_login_required"), None)
    if error is None:
        if blocked:
            error = CallError("codex_tool_activity", "Blocked: " + ", ".join(sorted(set(blocked))))
        elif unknown:
            error = CallError("codex_unknown_event", "Unknown: " + ", ".join(sorted(set(unknown))))
        elif item_errors and not warning_accepted:
            error = CallError("codex_item_error", "CLI reported an error item: " + ", ".join(sorted(set(error_categories))))
        elif failures and not warning_accepted:
            error = failures[0]
        elif malformed:
            error = CallError("codex_invalid_event")
        elif len(completed) != 1 or not isinstance(completed[0], dict):
            error = CallError("codex_incomplete_turn")
    diagnostics = {"blocked_items": sorted(set(blocked)),
            "unknown_events": sorted(set(unknown)), "error_items": len(item_errors),
            "malformed_events": malformed, "completed_turns": len(completed),
            "returncode": returncode, "error_categories": sorted(set(error_categories)),
            "error_fingerprints": sorted(set(error_fingerprints)),
            "pilot_warning_accepted": warning_accepted, "final_message_matches": matches}
    if diagnostics_out is not None:
        diagnostics_out.update(diagnostics)
    if error is not None:
        error.codex_usage = usage
        error.codex_diagnostics = diagnostics
        raise error
    return usage


def _allow_known_warning(c: dict) -> bool:
    """Explicit, version-bound consent; parser still requires only code_mode_host."""
    return bool((c.get("codex_pilot_allow_nonfatal") is True
                 and c.get("pilot_confirmed") is False)
                or (c.get("codex_research_allow_known_warning") is True
                    and c.get("codex_cli_version") == "codex-cli 0.173.0"))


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
        prompt = (messages[0]["content"] + "\n\n" + messages[1]["content"]
                  + "\n\nReturn the JSON plan directly. Do not call tools, inspect files, "
                    "run commands, search, delegate, or create a task plan.")
        cmd = [binary(c), "-a", "never", "exec", "--skip-git-repo-check",
               "--sandbox", "read-only", "--json", "--ephemeral", "--ignore-user-config",
               "-c", 'forced_login_method="chatgpt"', "-c", 'model_provider="openai"',
               "-c", 'web_search="disabled"', "-c", "mcp_servers={}",
               "--output-last-message", str(answer)]
        for feature in _DISABLED:
            cmd += ["-c", "features." + feature + "=false"]
        if c.get("cloud_model"):
            cmd += ["--model", c["cloud_model"]]
        # No automatic model substitutions, retries, or API-key fallback.
        done = _run(cmd + ["-"], env, remaining, input=prompt, cwd=td)
        raw = answer.read_text(encoding="utf-8").strip() if answer.is_file() else None
        diagnostics = {}
        usage = parse_events(done.stdout, done.returncode, done.stderr,
            pilot_allow_nonfatal=_allow_known_warning(c),
            final_answer=raw, diagnostics_out=diagnostics)
        if raw is None:
            error = CallError("codex_missing_answer")
            error.codex_usage = usage
            error.codex_diagnostics = diagnostics
            raise error
        try:
            if not isinstance(json.loads(raw), dict):
                raise ValueError
        except ValueError:
            error = CallError("invalid_json")
            error.codex_usage = usage
            error.codex_diagnostics = diagnostics
            raise error from None
    return raw, usage, {"cli_duration_ms": (time.monotonic_ns() - start) / 1e6,
                        "cli_version": c.get("codex_cli_version"),
                        "cloud_model_requested": c.get("cloud_model"), "codex_diagnostics": diagnostics}
