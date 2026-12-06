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
from service.quota import Quota


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("mode", choices=("local", "codex"))
    p.add_argument("--model", help="explicit model for the Codex pilot (otherwise CLI default)")
    p.add_argument("--daily-tokens", type=int, default=400000, help="local rolling 24h token budget, not provider quota")
    p.add_argument("--daily-calls", type=int, default=20, help="local rolling 24h call cap")
    p.add_argument("--reserve-tokens", type=int, default=20000, help="conservative estimate per call")
    p.add_argument("--strict", action="store_true", help="reject all CLI error items, even completed pilot turns")
    args = p.parse_args()
    if min(args.daily_tokens, args.daily_calls, args.reserve_tokens) <= 0 or args.reserve_tokens > args.daily_tokens:
        p.error("positive budgets required; reserve must not exceed daily tokens")
    c = json.loads(Path("configs/experiment.json").read_text(encoding="utf-8"))
    c.update(local_model="qwen3:4b", local_threads=4, num_ctx=8192,
             max_tokens=512, ollama_think=False, pilot_confirmed=False)
    out = Path("results") / (args.mode + "_pilot")
    out.mkdir(parents=True, exist_ok=True)
    architecture = "local"
    if args.mode == "codex":
        architecture = "cloud"
        c.update(cloud_provider="codex_cli", codex_cli_confirmed=True,
                 cloud_model=args.model or os.environ.get("SDV_CODEX_MODEL") or None,
                 codex_pilot_allow_nonfatal=not args.strict)
        try:
            c["codex_cli_version"] = codex_cli.version(c)
            codex_cli.check(c)
        except CallError as e:
            print("Codex preflight failed: " + e.kind)
            return 1
        # Local pilot guard only, not OpenAI's subscription quota. One request per invocation.
        c["cloud_limits"] = dict(rpm=10, rpd=args.daily_calls,
                                 tpm=max(200000, args.reserve_tokens), tpd=args.daily_tokens,
                                 estimated_tokens_per_call=args.reserve_tokens, budget_fraction=1)
        try:
            used = Quota(c["cloud_limits"], out / "cloud_ledger.jsonl").usage()
        except CallError as e:
            print("Pilot ledger error: " + e.kind)
            return 1
        print("Local budget (not provider quota): calls %d/%d, tokens %d/%d, next reserve %d" %
              (used["rpd"], args.daily_calls, used["tpd"], args.daily_tokens, args.reserve_tokens))
        if used["rpd"] >= args.daily_calls or used["tpd"] + args.reserve_tokens > args.daily_tokens:
            print("Local pilot budget exhausted; no model request sent. Keep ledger; review limits or wait for expiry.")
            return 1
        if not args.strict:
            print("Diagnostic pilot: completed responses with nonfatal CLI items may be validated; not main experiment data.")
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
    if args.mode == "codex":
        from service.codex_diagnostic import show_recent
        show_recent(1)
    if rc or not output.strip():
        return 1
    try:
        row = json.loads(output.strip().splitlines()[-1])
    except ValueError:
        return 1
    return 1 if row.get("error") or "response" not in row else 0


if __name__ == "__main__":
    raise SystemExit(main())
