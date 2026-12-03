"""Display recent Codex pilot metadata; never invoke a model."""
import argparse
import json
from pathlib import Path


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--limit", type=int, default=5)
    args = p.parse_args()
    if args.limit < 1:
        p.error("limit must be positive")
    return show_recent(args.limit)


def show_recent(limit):
    root = Path("results/codex_pilot/pilot")
    paths = sorted(root.glob("*.jsonl"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    count = 0
    for path in paths:
        for line in reversed(path.read_text(encoding="utf-8").splitlines()):
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("cloud_provider") == "codex_cli":
                print(json.dumps({"log": str(path), **{k: row.get(k) for k in
                    ("scenario", "error", "usage", "codex_diagnostics", "cli_version")}}, indent=2))
                count += 1
                if count >= limit:
                    return 0
    if not count:
        print("No Codex call found.")
    return 0 if count else 1


if __name__ == "__main__":
    raise SystemExit(main())
