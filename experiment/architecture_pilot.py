"""Diagnostic five-architecture pilot; never freezes the research configuration."""
import argparse
import json
import math
import os
import time
from pathlib import Path

ARCHS = ('baseline', 'local', 'cloud', 'selective', 'parallel')


def conditions(loads=('low', 'high'), fallback=True):
    rows = [(a, load, False) for load in loads for a in ARCHS]
    if fallback:
        rows.append(('selective', loads[-1], True))
    return rows


def limits(daily_calls=20, daily_tokens=400000, reserve=20000):
    return dict(rpm=10, rpd=daily_calls, tpm=200000, tpd=daily_tokens,
                estimated_tokens_per_call=reserve, budget_fraction=1)


def cloud_max(rows):
    return sum(a in ('cloud', 'selective', 'parallel') for a, _, _ in rows)


def read_rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()] if path.exists() else []


def save(path, obj):
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding='utf-8')


def config_for(base, args, mock):
    c = dict(base)
    c.update(architectures=list(ARCHS), pilot_confirmed=False,
             codex_pilot_allow_nonfatal=True, cloud_provider='codex_cli',
             codex_cli_confirmed=not mock, cloud_model=args.model or os.environ.get('SDV_CODEX_MODEL') or None,
             local_model='qwen3:4b', local_threads=4, num_ctx=8192,
             max_tokens=512, ollama_think=False, parallel_policy='local_judge',
             period_ms=20, vehicle_deadline_ms=20, vehicle_iterations=1000,
             background_rate={'low': 0, 'high': 100}, background_iterations=1000,
             background_workers=1, monitor_interval_s=0.2,
             deadline_ms={'simple': args.timeout * 1000, 'complex': args.timeout * 1000},
             selective_local_budget_ms=args.local_budget_ms,
             cloud_limits=limits(args.daily_calls, args.daily_tokens, args.reserve_tokens))
    if mock:
        c.update(period_ms=5, vehicle_deadline_ms=5, vehicle_iterations=20,
                 background_iterations=20, monitor_interval_s=0.05,
                 deadline_ms={'simple': 1000, 'complex': 1000}, selective_local_budget_ms=500)
    return c


def run_condition(c, spec, scenario, out, quota, mock, timeout):
    from core import metrics
    from experiment import runner
    from service.backends import Models
    from service.errors import CallError
    from vehicle import tasks
    arch, load, forced = spec
    out.mkdir()
    c = dict(c)
    if forced:
        c['selective_local_budget_ms'] = 1
    save(out / 'config.json', c)
    models = Models(c, quota, out / 'calls.jsonl', mock=mock)
    if forced and mock:
        # Deterministic transport failure only in mock; never fabricate a live response.
        real_call = models.call
        def fail_local(provider, *args, **kwargs):
            if provider == 'local':
                raise CallError('timeout', 'injected mock failure')
            return real_call(provider, *args, **kwargs)
        models.call = fail_local
    start = time.monotonic_ns() + int((0.2 if mock else 1.0) * 1e9)
    duration = 1.2 if mock else timeout + 2
    end = start + int(duration * 1e9)
    procs = runner._start_background(c, load, start, end, out, mock)
    row = None
    try:
        tasks.sleep_until(start)
        if arch != 'baseline':
            row = runner.request(models, scenario, arch, start, c)
            save(out / 'request.json', row)
        tasks.sleep_until(end)
    finally:
        for p in procs:
            p.join(timeout=max(0, (end-time.monotonic_ns())/1e9)+5)
        for p in procs:
            if p.is_alive():
                p.terminate()
                p.join(timeout=5)
    calls = read_rows(out / 'calls.jsonl')
    cycles = read_rows(out / 'periodic.jsonl')
    jobs = [j for path in out.glob('background_*.jsonl') for j in read_rows(path)]
    res = metrics.vehicle(cycles, math.ceil(duration * 1000 / c['period_ms']))
    res.update(metrics.background(jobs, duration))
    local = [x for x in calls if x['provider']=='local']
    cloud = [x for x in calls if x['provider']=='cloud']
    overlap = any(max(a['start_ns'], b['start_ns']) < min(a['end_ns'], b['end_ns']) for a in local for b in cloud)
    process_ok = bool(cycles) and all(p.exitcode == 0 for p in procs)
    if load == 'high':
        process_ok = process_ok and bool(jobs)
    route_ok = (not row or (not row.get('error') and row.get('semantic_correct') is True and row.get('on_time_correct') is True))
    if forced:
        route_ok = route_ok and bool(row and row.get('fallback_reason') and cloud)
    if arch == 'parallel':
        route_ok = route_ok and bool(local and cloud and (mock or overlap))
    if arch == 'cloud':
        route_ok = route_ok and bool(cloud and not local)
    if arch == 'local':
        route_ok = route_ok and bool(local and not cloud)
    if arch == 'selective' and not forced:
        route_ok = route_ok and bool(local)
    if arch == 'baseline':
        route_ok = route_ok and not calls
    samples = read_rows(out / 'resources.jsonl')
    tegra = [x['raw'] for x in read_rows(out / 'tegrastats.jsonl')]
    resource_metrics = metrics.resources(samples, tegra)
    result = dict(architecture=arch, load=load, forced_fallback=forced, mock=mock,
                  passed=bool(process_ok and route_ok), process_ok=process_ok,
                  exitcodes=[p.exitcode for p in procs], request=row,
                  local_calls=len(local), cloud_attempt_logs=len(cloud), parallel_overlap=overlap,
                  cloud_tokens_reported=sum((x.get('usage') or {}).get('total_tokens') or 0 for x in cloud),
                  cloud_usage_missing=sum((x.get('usage') or {}).get('total_tokens') is None for x in cloud),
                  codex_diagnostics=[x.get('codex_diagnostics') for x in cloud], vehicle=res,
                  resource_samples=len(samples), tegrastats_samples=len(tegra), resources=resource_metrics)
    save(out / 'summary.json', result)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--live', action='store_true', help='explicitly request real models; subscription usage may decrease')
    p.add_argument('--model')
    p.add_argument('--timeout', type=int, default=45)
    p.add_argument('--local-budget-ms', type=int, default=5000)
    p.add_argument('--daily-calls', type=int, default=20)
    p.add_argument('--daily-tokens', type=int, default=400000)
    p.add_argument('--reserve-tokens', type=int, default=20000)
    p.add_argument('--load', choices=('low','high','both'), default='both')
    p.add_argument('--no-fallback-probe', action='store_true')
    p.add_argument('--architecture', choices=ARCHS, help='retest only one architecture')
    p.add_argument('--fallback-only', action='store_true', help='only the separate short local-deadline probe')
    args = p.parse_args(argv)
    if not (0 < args.local_budget_ms < args.timeout*1000 and 0 < args.reserve_tokens <= min(args.daily_tokens,200000) and args.daily_calls > 0):
        p.error('invalid deadline or budget')
    from dataset import validate_dataset as ref
    from experiment.config import verify_dataset
    from service import codex_cli
    from service.quota import Quota
    from service.errors import CallError
    verify_dataset()
    mock = not args.live
    c = config_for(json.loads(Path('configs/experiment.json').read_text(encoding='utf-8')), args, mock)
    rows = conditions(('low','high') if args.load=='both' else (args.load,), not args.no_fallback_probe)
    if args.architecture:
        rows = [r for r in rows if r[0] == args.architecture]
    if args.fallback_only:
        rows = [r for r in rows if r[2]]
    if not rows:
        p.error('no selected conditions')
    ledger = Path('results/codex_pilot/cloud_ledger.jsonl')
    out = Path('results/architecture_pilot') / str(time.time_ns())
    out.mkdir(parents=True)
    quota = Quota(c['cloud_limits'], out/'mock_ledger.jsonl' if mock else ledger)
    if args.live and cloud_max(rows):
        ledger.parent.mkdir(parents=True, exist_ok=True)
        try:
            c['codex_cli_version'] = codex_cli.version(c)
            codex_cli.check(c)
            used = quota.usage()
            n = cloud_max(rows)
            print('Local rolling budget: %d/%d calls, %d/%d tokens; at most %d new cloud requests.' % (used['rpd'],args.daily_calls,used['tpd'],args.daily_tokens,n), flush=True)
            if used['rpd']+n > args.daily_calls or used['tpd']+n*args.reserve_tokens > args.daily_tokens:
                raise CallError('quota_guard','insufficient local pilot budget for worst case')
            if used['rpm']+1 > c['cloud_limits']['rpm'] or used['tpm']+args.reserve_tokens > c['cloud_limits']['tpm']:
                raise CallError('quota_guard','rolling minute budget currently insufficient')
        except CallError as e:
            print('Preflight: '+e.kind+' '+str(e)); return 1
    save(out/'suite.json',dict(config=c, mock=mock, diagnostic_only=True, conditions=rows,
         note='No service restart; resident Ollama may affect baseline. Forced fallback is a separate diagnostic.'))
    scenario = next(s for s in ref.scenarios if s['id']=='AI01')
    reports=[]
    for i, spec in enumerate(rows):
        arch,load,forced=spec
        name='%02d-%s-%s%s'%(i+1,arch,load,'-forced' if forced else '')
        print('Running '+name, flush=True)
        result=run_condition(c,spec,scenario,out/name,quota,mock,args.timeout)
        reports.append(result)
        save(out/'summary.json',reports)
        print(json.dumps(dict(condition=name, passed=result['passed'], request=result['request'], vehicle=result['vehicle'], local_calls=result['local_calls'], cloud_attempt_logs=result['cloud_attempt_logs'], parallel_overlap=result['parallel_overlap'], codex_diagnostics=result['codex_diagnostics']),ensure_ascii=False), flush=True)
        if result['request'] and (result['request'].get('quota_stop') or result['request'].get('error') in ('codex_chatgpt_login_required','ambiguous_codex_auth')):
            print('Stopped on quota/auth failure; existing logs preserved.'); break
    print('Results: '+str(out), flush=True)
    print('\nCondition summary (diagnostic only):')
    for r in reports:
        q = r['request'] or {}
        print('%-10s %-4s %-7s %s L=%d C=%d fallback=%s latency_ms=%s vehicle_p99_ms=%s' % (r['architecture'], r['load'], 'forced' if r['forced_fallback'] else '', 'PASS' if r['passed'] else 'FAIL', r['local_calls'], r['cloud_attempt_logs'], q.get('fallback_reason'), q.get('latency_ms'), r['vehicle']['response_p99_ms']))
    normal_selective = [r for r in reports if r['architecture']=='selective' and not r['forced_fallback']]
    local_kept = any(r['passed'] and r['cloud_attempt_logs']==0 for r in normal_selective)
    if normal_selective and not local_kept:
        print('Selective local-only branch not verified; review local deadline and rerun selective.')
    print('Passed %d/%d planned conditions'%(sum(r['passed'] for r in reports),len(rows)))
    return 0 if len(reports)==len(rows) and all(r['passed'] for r in reports) and (not normal_selective or local_kept) else 1


if __name__ == '__main__':
    raise SystemExit(main())
