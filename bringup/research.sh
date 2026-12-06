#!/usr/bin/env bash
# Default is mock; live is explicitly selected. No system/network changes.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
exec .venv/bin/python -m experiment.research "$@"
