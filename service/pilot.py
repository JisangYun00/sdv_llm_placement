"""One explicitly requested pilot call, separate from the frozen experiment."""
import argparse
import contextlib
import io
import json
import os
import time
from pathlib import Path

from service import codex_cli
from service.__main__ import main as service_main
from service.errors import CallError


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("local", "codex"))
    p.add_argument("--model", help="explicit model for the Codex pilot (otherwise CLI default)")
    args = p.parse_args()
    c = json.loads(Path("configs/experiment.json").read_text(encoding="utf-8"))
    c.update(local_model="qwen3:4b", local_threads=4, num_ctx=8192,
             max_tokens=512, ollama_think=False, pilot_confirmed=False)
    out = Path("results") / (args.mode + "_pilot")
    out.mkdir(parents=True, exist_ok=True)
    architecture = "local"
    if args.mode == "codex":
        architecture = "cloud"
        c.update(cloud_provider="codex_cli", codex_cli_confirmed=True,
                 cloud_model=args.model or os.environ.get("SDV_CODEX_MODEL") or None)
        try:
            c["codex_cli_version"] = codex_cli.version(c)
            codex_cli.check(c)
        except CallError as e:
            print("Codex preflight failed: " + e.kind)
            return 1
        # Local pilot guard only, not OpenAI's subscription quota. One request per invocation.
        c["cloud_limits"] = dict(rpm=3, rpd=3, tpm=30000, tpd=30000,
                                 estimated_tokens_per_call=10000, budget_fraction=1)
        print("Live Codex pilot: one request; subscription usage may decrease.")
        if not c["cloud_model"]:
            print("Model: CLI default (not a frozen experiment model).")
    config = out / ("config-" + str(time.time_ns()) + ".json")
    config.write_text(json.dumps(c, indent=2), encoding="utf-8")
    capture = io.StringIO()
    try:
        with contextlib.redirect_stdout(capture):
            rc = service_main(["--config", str(config), "--architecture", architecture,
                               "--count", "1", "--timeout", "60", "--out", str(out)])
    except CallError as e:
        print("Pilot failed: " + e.kind)
        return 1
    output = capture.getvalue()
    print(output, end="")
    print("Pilot config: " + str(config))
    if rc or not output.strip():
        return 1
    try:
        row = json.loads(output.strip().splitlines()[-1])
    except ValueError:
        return 1
    return 1 if row.get("error") or "response" not in row else 0


if __name__ == "__main__":
    raise SystemExit(main())
