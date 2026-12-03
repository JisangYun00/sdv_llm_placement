"""Display the latest Codex pilot call metadata without invoking a model."""
import json
from pathlib import Path


def main():
    root = Path("results/codex_pilot/pilot")
    paths = sorted(root.glob("*.jsonl"), key=lambda p: p.stat().st_mtime_ns, reverse=True)
    if not paths:
        print("No Codex pilot call log found.")
        return 1
    for path in paths:
        for line in reversed(path.read_text(encoding="utf-8").splitlines()):
            row = json.loads(line)
            if row.get("cloud_provider") == "codex_cli":
                print(json.dumps({"log": str(path), **{k: row.get(k) for k in
                    ("scenario", "error", "usage", "codex_diagnostics", "cli_version")}}, indent=2))
                return 0
    print("No Codex call found.")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
