#!/usr/bin/env bash
set -euo pipefail
cd "$HOME/sdv_llm_placement"
exec .venv/bin/python - "$@" <<'PY'
import hashlib
import json
import sys
import time
from pathlib import Path
from experiment import config, research

out = Path('results/research/core-online-live-1796326403011868165')
plan = config.load(out / 'plan.json')
if research.fingerprint(plan) != plan['fingerprint']:
    raise SystemExit('STOP: original plan integrity failure')
if plan['mock'] or plan['dataset'] != 'core':
    raise SystemExit('STOP: unexpected plan')
actual = config.code_digest()
root = config.ROOT
files = sorted(p for pkg in config.CODE_PACKAGES for p in (root / pkg).rglob('*.py'))
manifest = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
key = 'service/backends.py'
b = (root / key).read_bytes()
changes = [
    (b'import socket\n', b''),
    (b'        except (socket.timeout, TimeoutError) as error:\n            # Python 3.8 socket.timeout is distinct from built-in TimeoutError.\n            row["error"] = "transport_or_timeout"\n            row["exception_type"] = type(error).__name__\n            raise CallError("transport_or_timeout", str(error)) from error\n', b''),
    (b'except (socket.timeout, TimeoutError, urllib.error.URLError) as error:', b'except (TimeoutError, urllib.error.URLError) as error:'),
]
for new, old in changes:
    if b.count(new) != 1:
        raise SystemExit('STOP: unexpected v8 backend bytes')
    b = b.replace(new, old, 1)
manifest[key] = hashlib.sha256(b).hexdigest()
if config.digest(manifest) != plan['code_digest']:
    raise SystemExit('STOP: changes beyond verified v8 timeout patch; original files untouched')
if actual == plan['code_digest']:
    raise SystemExit('STOP: v8 not installed')
# Preserve original plan and per-run fingerprints, required by both report readers.
# Only substitute the compatibility digest after reconstructing and verifying v7.
original_digest = config.code_digest
original_run = research.run_condition
completed = []
for cond in plan['runs']:
    folder = out / cond['id']
    if not (folder / 'complete.json').exists():
        continue
    run = config.load(folder / 'run.json')
    if (config.load(folder / 'complete.json').get('complete') is not True
        or run['plan_digest'] != plan['fingerprint'] or run['condition'] != cond
        or run['config'] != plan['config'] or run['mock'] != plan['mock']):
        raise SystemExit('STOP: invalid completed condition '+cond['id'])
    if cond['architecture'] != 'baseline':
        rows = [json.loads(line) for line in (folder / 'requests.jsonl').read_text().splitlines()]
        if [r['scenario'] for r in rows] != cond['scenario_ids']:
            raise SystemExit('STOP: incomplete request records '+cond['id'])
    completed.append(cond['id'])
print('Verified v7 -> v8 timeout-only change', flush=True)
print('Already complete: '+', '.join(completed), flush=True)
print('Actual v8 digest: '+actual, flush=True)
if sys.argv[1:] == ['--check']:
    raise SystemExit(0)
if sys.argv[1:]:
    raise SystemExit('Usage: bash resume_v8.sh [--check]')
if set(completed) != {'baseline-low-r01', 'cloud-high-r01'}:
    # Subsequent resumes are allowed only for conditions with verified provenance.
    for name in set(completed) - {'baseline-low-r01', 'cloud-high-r01'}:
        p = out / name / 'code_provenance.json'
        if not p.exists() or config.load(p).get('actual_code_digest') != actual:
            raise SystemExit('STOP: unverified completed condition '+name)

def compatible_digest():
    if original_digest() != actual:
        raise SystemExit('STOP: code changed after validation')
    return plan['code_digest']

def tracked_run(c, p, condition, folder, quota, scenarios, mock):
    if original_digest() != actual:
        raise RuntimeError('code changed before condition')
    # Called inside the existing global research lock, after all normal preflight checks.
    event = {'time_ns': time.time_ns(), 'condition': condition['id'],
             'actual_code_digest': actual, 'original_code_digest': plan['code_digest'],
             'original_plan_fingerprint': plan['fingerprint'], 'patch': 'v8 timeout only'}
    with (out / 'v8_resume_history.jsonl').open('a', encoding='utf-8') as f:
        f.write(json.dumps(event, sort_keys=True)+'\n')
    try:
        return original_run(c, p, condition, folder, quota, scenarios, mock)
    finally:
        if folder.exists():
            (folder / 'code_provenance.json').write_text(json.dumps(event, indent=2), encoding='utf-8')

config.code_digest = compatible_digest
research.run_condition = tracked_run
raise SystemExit(research.main(['--resume', '--out', str(out)]))
PY
