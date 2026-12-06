#!/usr/bin/env bash
# Run one request only; use the project virtualenv.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [ ! -x .venv/bin/python ]; then
    echo 'Run bash bringup/setup.sh first.' >&2
    exit 1
fi
exec .venv/bin/python -m service.pilot "$@"
