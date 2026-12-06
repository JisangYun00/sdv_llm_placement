#!/usr/bin/env bash
# Standalone v7 Selective demonstration. Does not change the research runner.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
mode="${1:-low}"
case "$mode" in low|high|both|mock) ;; *) echo 'Usage: bash bringup/selective_demo.sh [low|high|both|mock]' >&2; exit 2;; esac
if [[ $# -gt 1 ]]; then echo 'Expected at most one argument' >&2; exit 2; fi
exec .venv/bin/python - "$mode" <<'PY'
import sys
import time
from pathlib import Path
from experiment import research

mode = sys.argv[1]
loads = ('low', 'high') if mode == 'both' else ('high',) if mode == 'high' else ('low',)
archs = ('selective',)
original = research.build_conditions
research.ARCHS = archs
research.LOADS = loads

def selective_conditions(ids, repeats, seed, *args, **kwargs):
    return original(ids, repeats, seed, archs=archs, loads=loads)

research.build_conditions = selective_conditions
out = Path('results/demo') / ('selective-smoke-%s-%s-%s' % (mode, 'mock' if mode == 'mock' else 'live', time.time_ns()))
args = ['--dataset', 'smoke', '--repeats', '1', '--interval', '15', '--deadline', '14',
        '--local-budget-ms', '5000', '--high-rate', '5000', '--workers', '8',
        '--background-iterations', '1000', '--selective-policy', 'risk_aware',
        '--parallel-policy', 'validated_cloud_priority', '--out', str(out)]
if mode != 'mock':
    args += ['--live', '--model', 'gpt-6.2-sol', '--allow-code-mode-warning']
print('DEMO ONLY: Selective / %s; results: %s' % (mode, out), flush=True)
raise SystemExit(research.main(args))
PY
