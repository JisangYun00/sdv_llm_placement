#!/usr/bin/env bash
# Start the experiment on the Jetson. Arguments go to `python3 -m experiment`.
# Usage: bringup/experiment.sh plan|run|batch|mock [--config configs/experiment.json] ...
#   mock  runs anywhere (no model, GPU or network) to check the pipeline
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

case "${1:-}" in
  plan|run|batch|mock) ;;
  -h|--help|"") sed -n '2,4p' bringup/experiment.sh; exit 0 ;;
  *) echo "unknown command: $1 (see --help)" >&2; exit 2 ;;
esac

# The Claude CLI installs to ~/.local/bin, which non-interactive SSH shells leave off PATH.
export PATH="$HOME/.local/bin:$PATH"
python=python3
[ -x .venv/bin/python ] && python=.venv/bin/python
"$python" -c 'import sys; sys.exit(sys.version_info < (3, 8))' \
  || { echo "Python 3.8+ required" >&2; exit 2; }
"$python" -c 'import jsonschema' 2>/dev/null \
  || { echo "jsonschema missing: run bringup/setup.sh first" >&2; exit 2; }

# exec: Ctrl-C and kill reach Python directly.
exec "$python" -m experiment "$@"  # continues in experiment/__main__.py
