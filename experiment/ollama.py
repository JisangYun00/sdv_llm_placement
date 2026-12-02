"""The local model server. Checks are read-only; prepare/restore change ollama.service via sudo."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from core.plan import uses_local

DROPIN = Path("/run/systemd/system/ollama.service.d/zz-sdv-llm-placement.conf")
MARK = "# sdv_llm_placement temporary override\n"
SAVED_STATE = Path("/run/sdv-llm-placement-ollama-state")


def is_active() -> str:
    return subprocess.run(
        ["systemctl", "is-active", "ollama"], capture_output=True, text=True, check=False
    ).stdout.strip()


def check(should_run: bool) -> None:
    """Baseline and cloud runs need no model resident; local runs need the service up."""
    state = is_active()
    if should_run and state != "active":
        raise RuntimeError("start ollama.service before a local run")
    if not should_run:
        if state != "inactive":
            raise RuntimeError(
                "stop ollama.service: no model may stay loaded in baseline or cloud runs"
            )
        for comm in Path("/proc").glob("[0-9]*/comm"):
            try:
                if comm.read_text(errors="ignore").startswith("ollama"):
                    raise RuntimeError("an ollama process is still running")
            except OSError:
                pass


def runtime(c: dict) -> dict:
    """Ollama version, the single loaded model, and where it sits; raise if they differ from config."""

    def get(path):
        with urllib.request.urlopen("http://127.0.0.1:11434" + path, timeout=5) as res:
            return json.load(res)

    version, models = get("/api/version")["version"], get("/api/ps")["models"]
    if version != c["ollama_version"]:
        raise RuntimeError(f"Ollama version {version} != configured {c['ollama_version']}")
    if len(models) != 1:
        raise RuntimeError("exactly one local model must be loaded")
    model = models[0]
    if model.get("digest") != c["model_digest"]:
        raise RuntimeError("loaded model digest differs from configured model_digest")
    vram, size, mode = model.get("size_vram", 0), model.get("size", 0), c["local_gpu_mode"]
    if (
        (mode == "gpu_any" and vram <= 0)
        or (mode == "gpu_full" and (size <= 0 or vram < size))
        or (mode == "cpu_only" and vram > 0)
    ):
        raise RuntimeError(f"model placement does not match local_gpu_mode={mode}")
    return {"version": version, "model": model}


def prepare(architecture: str) -> None:
    """Stop the server for baseline/cloud; otherwise restart it with one model and loopback only."""
    if DROPIN.exists() and not DROPIN.read_text().startswith(MARK):
        raise RuntimeError(f"{DROPIN} was not written by this project; refusing to touch it")
    if not SAVED_STATE.exists():
        state = is_active()
        if state not in ("active", "inactive"):
            raise RuntimeError("ollama.service must exist and be active or inactive")
        _install(state + "\n", SAVED_STATE)
    if not uses_local(architecture):
        _sudo("systemctl", "stop", "ollama.service")
        return
    _sudo("mkdir", "-p", str(DROPIN.parent))
    _install(
        MARK
        + "[Service]\n"
        + "".join(
            f'Environment="{e}"\n'
            for e in (
                "OLLAMA_NUM_PARALLEL=1",
                "OLLAMA_MAX_LOADED_MODELS=1",
                "OLLAMA_NO_CLOUD=1",
                "OLLAMA_HOST=127.0.0.1:11434",
            )
        ),
        DROPIN,
    )
    _sudo("systemctl", "daemon-reload")
    _sudo("systemctl", "restart", "ollama.service")


def restore() -> None:
    """Remove the override and return the service to the state it had before the first prepare."""
    if not SAVED_STATE.exists():
        return
    state = SAVED_STATE.read_text().strip()
    if DROPIN.exists():
        if not DROPIN.read_text().startswith(MARK):
            raise RuntimeError(f"{DROPIN} was not written by this project; refusing to remove it")
        _sudo("rm", "--", str(DROPIN))
    _sudo("systemctl", "daemon-reload")
    _sudo("systemctl", "restart" if state == "active" else "stop", "ollama.service")
    _sudo("rm", "--", str(SAVED_STATE))


def _sudo(*args) -> None:
    subprocess.run(["sudo", *args], check=True)


def _install(text: str, dest: Path) -> None:
    with tempfile.NamedTemporaryFile("w", delete=False) as f:
        f.write(text)
    try:
        _sudo("install", "-m", "0644", f.name, str(dest))
    finally:
        os.unlink(f.name)
