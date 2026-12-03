"""Experiment configuration: load, fingerprint, and refuse a live run until every setting is frozen."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path

from core.plan import uses_cloud, uses_local
from service.backends import check_cloud

ROOT = Path(__file__).resolve().parents[1]
CODE_PACKAGES = ("core", "service", "vehicle", "experiment")

# Fast, model-free settings for `python3 -m experiment mock`. Tests the pipeline, never research data.
MOCK = {
    "architectures": ["baseline", "local", "cloud", "selective", "parallel"],
    "interval_s": 0.025,
    "period_ms": 5,
    "vehicle_deadline_ms": 5,
    "vehicle_iterations": 20,
    "background_rate": {"low": 0, "high": 100},
    "background_iterations": 20,
    "background_workers": 1,
    "deadline_ms": {"simple": 1000, "complex": 1000},
    "monitor_interval_s": 0.05,
    "warmup_s": 0,
    "selective_local_budget_ms": 500,
    "parallel_policy": "local_judge",
}


def load(path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def digest(value) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def code_digest() -> str:
    files = sorted(p for pkg in CODE_PACKAGES for p in (ROOT / pkg).rglob("*.py"))
    return digest(
        {str(p.relative_to(ROOT)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    )


def verify_dataset() -> None:
    """The dataset is frozen v1.0. Any byte change makes earlier and later results incomparable."""
    manifest = load(ROOT / "dataset" / "dataset_manifest.json")
    for name, expected in manifest["files"].items():
        if hashlib.sha256((ROOT / "dataset" / name).read_bytes()).hexdigest() != expected:
            raise RuntimeError(f"dataset file changed: dataset/{name}")


def pending(c: dict, prefix: str = "") -> list:
    """Every null setting, as dotted paths."""
    out = []
    for key, value in c.items():
        if isinstance(value, dict):
            out += pending(value, f"{prefix}{key}.")
        elif value is None:
            out.append(prefix + key)
    return out


def live_check(c: dict) -> None:
    """Raise unless the config is complete and consistent for a run with real models and hardware."""
    archs = c["architectures"]
    needed = [k for k in pending(c) if _needed(k, c)]
    if needed or c.get("pilot_confirmed") is not True:
        raise RuntimeError(
            "settings not frozen: "
            + ", ".join(needed)
            + "; set pilot_confirmed=true only after the real pilot"
        )
    if c["background_rate"]["low"] != 0 or c["background_rate"]["high"] <= 0:
        raise ValueError("background_rate: low must be 0, high must be positive")
    if max(c["deadline_ms"].values()) > 1000 * c["interval_s"]:
        raise ValueError("a request deadline is longer than the request interval")
    if "selective" in archs and not 0 < c["selective_local_budget_ms"] < min(
        c["deadline_ms"].values()
    ):
        raise ValueError("selective_local_budget_ms must leave time inside the shortest deadline")
    if any(uses_local(a) for a in archs) and c["ollama_url"] != "http://127.0.0.1:11434":
        raise ValueError("the local model must run on this board (loopback Ollama)")
    if c["parallel_policy"] not in ("local_judge", "strict_agreement"):
        raise ValueError("parallel_policy must be local_judge or strict_agreement")
    if not shutil.which("tegrastats"):
        raise RuntimeError("tegrastats not found; run on the Jetson")
    if any(uses_cloud(a) for a in archs):
        check_cloud(c)


def _needed(key: str, c: dict) -> bool:
    """A null setting only blocks the run if some planned architecture reads it."""
    archs = c["architectures"]
    local_keys = (
        "local_model",
        "local_threads",
        "num_ctx",
        "ollama_think",
        "local_gpu_mode",
        "ollama_version",
        "model_digest",
    )
    if key.startswith(local_keys):
        return any(uses_local(a) for a in archs)
    if key.startswith(("cloud_model", "cloud_limits.")):
        return any(uses_cloud(a) for a in archs)
    if key == "claude_cli_version":
        return any(uses_cloud(a) for a in archs) and c["cloud_provider"] == "claude_cli"
    if key == "codex_cli_version":
        return any(uses_cloud(a) for a in archs) and c["cloud_provider"] == "codex_cli"
    if key == "selective_local_budget_ms":
        return "selective" in archs
    return True
