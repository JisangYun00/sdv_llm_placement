#!/usr/bin/env bash
# Prepare a virtualenv without touching JetPack, CUDA or system Python packages, then run the checks.
# Usage: bringup/setup.sh
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' \
  || { echo "Python 3.8+ required, found $(python3 --version)" >&2; exit 2; }
# --system-site-packages keeps the JetPack-provided packages visible inside the venv.
[ -f .venv/pyvenv.cfg ] || python3 -m venv --system-site-packages .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
.venv/bin/python -m unittest discover -s tests -v
