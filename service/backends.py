"""Local and cloud model calls behind one method. Every call is logged with its timing and error."""

from __future__ import annotations

import json
import os
import socket
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from core.prompt import compact, messages
from service import claude_cli, codex_cli
from service.errors import CallError

NOW = time.monotonic_ns

# provider -> (endpoint, key environment variable, config flag that must be true or None)
_HTTP = {
    "anthropic_api": (
        "https://api.anthropic.com/v1/messages",
        "ANTHROPIC_API_KEY",
        "allow_paid_anthropic_api",
    ),
    "groq": ("https://api.groq.com/openai/v1/chat/completions", "GROQ_API_KEY", None),
    "openai": (
        "https://api.openai.com/v1/chat/completions",
        "OPENAI_API_KEY",
        "allow_paid_openai_api",
    ),
}
CLOUD_PROVIDERS = ("claude_cli", "codex_cli") + tuple(_HTTP)


def check_cloud(c: dict) -> None:
    """Fail before a run if the configured cloud provider cannot be called. Never prints a key."""
    provider = c["cloud_provider"]
    if provider == "claude_cli":
        claude_cli.check(c)
        return
    if provider == "codex_cli":
        codex_cli.check(c)
        return
    if provider not in _HTTP:
        raise ValueError(f"cloud_provider must be one of {CLOUD_PROVIDERS}")
    _, key, consent = _HTTP[provider]
    if consent and c.get(consent) is not True:
        raise RuntimeError(f"{provider} may charge the account; set {consent}=true to allow it")
    if not os.environ.get(key):
        raise RuntimeError(f"set {key} in the environment")


class Models:
    """Calls one provider per request stage and appends one row per call to `log`."""

    def __init__(self, c: dict, quota, log: Path, mock: bool = False) -> None:
        self.c, self.quota, self.log, self.mock = c, quota, log, mock
        self.lock = threading.Lock()

    def call(
        self, provider: str, scenario: dict, stage: str, deadline_ns: int, evidence=None
    ) -> dict:
        start = NOW()
        row = {"scenario": scenario["id"], "provider": provider, "stage": stage, "start_ns": start}
        if provider == "cloud":
            row["cloud_provider"] = self.c.get("cloud_provider")
        reserved = actual = None
        try:
            if deadline_ns <= start:
                raise CallError("timeout", "before call")
            msg = messages(scenario, stage, evidence)
            row["prompt_bytes"] = len(compact(msg).encode())
            if self.mock:
                row["mock"] = True
                return oracle(scenario)
            if provider == "local":
                raw, row["usage"] = self._ollama(msg, deadline_ns)
            elif self.c["cloud_provider"] == "codex_cli":
                reserved = self.quota.reserve()
                raw, row["usage"], meta = codex_cli.invoke(self.c, msg, deadline_ns)
                row.update(meta)
                actual = row["usage"].get("total_tokens")
            elif self.c["cloud_provider"] == "claude_cli":
                reserved = self.quota.reserve()
                raw, row["usage"], meta = claude_cli.invoke(self.c, msg, deadline_ns)
                row.update(meta)
                actual = row["usage"].get("total_tokens")
            else:
                reserved = self.quota.reserve()
                raw, row["usage"] = self._http(msg, deadline_ns)
                actual = row["usage"].get("total_tokens")
            row["raw_content"] = raw
            if NOW() > deadline_ns:
                raise CallError("late_reply")
            try:
                return json.loads(raw)
            except ValueError:
                raise CallError("invalid_json") from None
        except (socket.timeout, TimeoutError) as error:
            # Python 3.8 socket.timeout is distinct from built-in TimeoutError.
            row["error"] = "transport_or_timeout"
            row["exception_type"] = type(error).__name__
            raise CallError("transport_or_timeout", str(error)) from error
        except Exception as error:
            row["error"] = getattr(error, "kind", type(error).__name__)
            if provider == "cloud" and self.c.get("cloud_provider") == "codex_cli":
                usage = getattr(error, "codex_usage", None)
                if usage is not None:
                    row["usage"] = usage
                    actual = usage.get("total_tokens")
                diagnostics = getattr(error, "codex_diagnostics", None)
                if diagnostics is not None:
                    row["codex_diagnostics"] = diagnostics
            raise
        finally:
            if reserved is not None:
                self.quota.settle(reserved, actual)
            row["end_ns"] = NOW()
            with self.lock, open(self.log, "a", encoding="utf-8") as f:
                f.write(compact(row) + "\n")

    def _ollama(self, msg: list, deadline_ns: int) -> tuple:
        c = self.c
        body = {
            "model": c["local_model"],
            "messages": msg,
            "stream": False,
            "format": "json",
            "keep_alive": -1,
            "options": {
                "temperature": c["temperature"],
                "num_thread": c["local_threads"],
                "num_ctx": c["num_ctx"],
                "num_predict": c["max_tokens"],
            },
        }
        if c["ollama_think"] is not None:
            body["think"] = c["ollama_think"]
        data = _post(c["ollama_url"].rstrip("/") + "/api/chat", body, {}, deadline_ns)
        usage = {
            k: data.get(k)
            for k in (
                "total_duration",
                "load_duration",
                "prompt_eval_count",
                "prompt_eval_duration",
                "eval_count",
                "eval_duration",
            )
        }
        return data["message"]["content"], usage

    def _http(self, msg: list, deadline_ns: int) -> tuple:
        c, provider = self.c, self.c["cloud_provider"]
        url, key, _ = _HTTP[provider]
        if provider == "anthropic_api":
            headers = {"x-api-key": os.environ[key], "anthropic-version": "2023-06-01"}
            body = {
                "model": c["cloud_model"],
                "system": msg[0]["content"],
                "messages": [msg[1]],
                "max_tokens": c["max_tokens"],
                "temperature": c["temperature"],
            }
            data = _post(url, body, headers, deadline_ns)
            usage = data.get("usage", {})
            usage["total_tokens"] = sum(
                usage.get(k) or 0
                for k in (
                    "input_tokens",
                    "output_tokens",
                    "cache_creation_input_tokens",
                    "cache_read_input_tokens",
                )
            )
            return "".join(x["text"] for x in data["content"] if x["type"] == "text"), usage
        body = {
            "model": c["cloud_model"],
            "messages": msg,
            "temperature": c["temperature"],
            "max_completion_tokens": c["max_tokens"],
            "response_format": {"type": "json_object"},
            **c.get("cloud_extra", {}),
        }
        data = _post(url, body, {"Authorization": "Bearer " + os.environ[key]}, deadline_ns)
        return data["choices"][0]["message"]["content"], data.get("usage", {})


def _post(url: str, body: dict, headers: dict, deadline_ns: int) -> dict:
    request = urllib.request.Request(
        url, data=compact(body).encode(), headers={"Content-Type": "application/json", **headers}
    )
    try:
        with urllib.request.urlopen(
            request, timeout=max(0.001, (deadline_ns - NOW()) / 1e9)
        ) as res:
            return json.load(res)
    except urllib.error.HTTPError as error:
        raise CallError(f"http_{error.code}", str(error)) from error
    except (socket.timeout, TimeoutError, urllib.error.URLError) as error:
        # The socket timeout stops waiting; it does not cancel work already running on the server.
        raise CallError("transport_or_timeout", str(error)) from error


def oracle(scenario: dict) -> dict:
    """Expected answer built from the dataset. Tests the pipeline only; never a model result."""
    expected = scenario["expected"]
    alt = expected["alternatives"][0]
    target = {**alt["required"], **{k: v[0] for k, v in alt["ranges"].items()}}
    return {
        "response_type": expected["response_type"],
        "commands": [
            {"function": k, "value": v}
            for k, v in target.items()
            if scenario["initial_state"][k] != v
        ],
        "query_values": expected["query_values"],
        "clarification_topic": next(iter(expected["clarification_topics"]), None),
        "reason_code": expected["reason_code"],
    }
