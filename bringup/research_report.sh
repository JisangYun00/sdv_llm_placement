#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
if [ "$#" -eq 0 ]; then
  echo 'Usage: bash bringup/research_report.sh results/research/<run-id>' >&2
  exit 2
fi
exec .venv/bin/python -m analysis.research_report "$@"
