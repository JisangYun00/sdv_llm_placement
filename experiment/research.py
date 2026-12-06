"""Fixed-dataset research runs; no sudo, network changes, plotting or archive creation."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import platform
import random
import re
import shutil
import subprocess
import time
from pathlib import Path
from urllib.request import ProxyHandler, build_opener, Request

ARCHS = ('baseline', 'local', 'cloud', 'selective', 'parallel')
LOADS = ('low', 'high')
OFFLINE_IDS = ('AI01', 'AI14', 'AI43', 'AI67', 'AI31')
LEDGER = Path('results/codex_pilot/cloud_ledger.jsonl')


def save(path, data):
    path = Path(path)
    tmp = path.with_name(path.name + '.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    tmp.replace(path)


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def select_ids(kind, scenarios, fixed, seed, count=60):
    available = {s['id'] for s in scenarios}
    if kind == 'full':
        ids = sorted(available)
    elif kind == 'offline':
        ids = list(OFFLINE_IDS)
    elif kind == 'random':
        from core.plan import sample
        ids = sample(scenarios, count, seed)
    else:
        ids = list(fixed[kind])
    if not ids or len(ids) != len(set(ids)) or not set(ids) <= available:
        raise ValueError('invalid or duplicate scenario IDs')
    expected = {'smoke':12, 'core':60, 'full':96, 'offline':5, 'random':count}[kind]
    if len(ids) != expected:
        raise ValueError('dataset size mismatch')
    return ids


def build_conditions(ids, repeats, seed, archs=ARCHS, loads=LOADS):
    rows = []
    for rep in range(1, repeats + 1):
        order = list(ids)
        random.Random(seed + rep).shuffle(order)
        block = [dict(id='%s-%s-r%02d' % (a, l, rep), architecture=a, load=l,
                      repeat=rep, scenario_ids=[] if a == 'baseline' else order.copy())
                 for a in archs for l in loads]
        random.Random(seed + 10000 + rep).shuffle(block)
        rows.extend(block)
    return rows


def max_cloud(rows):
    return sum(len(r['scenario_ids']) for r in rows if r['architecture'] in ('cloud','selective','parallel'))


def command(args, timeout=5):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout, check=False)
        return dict(ok=r.returncode == 0, text=r.stdout.strip()[:12000])
    except (OSError, subprocess.TimeoutExpired):
        return dict(ok=False, text='')


def offline_evidence():
    """Conservative route/proxy check, not a proof against all custom tunnels."""
    v4 = command(['ip','-4','route','show','table','all','default'])
    v6 = command(['ip','-6','route','show','table','all','default'])
    # Check all routing tables, including VPNs with split-default routes.
    routes = [command(['ip', family, 'route','get', dest]) for family,dest in
              (('-4','1.1.1.1'),('-4','8.8.8.8'),('-6','2606:4700:4700::1111'))]
    proxies = sorted(k for k,v in os.environ.items() if v and k.lower() in
                     ('http_proxy','https_proxy','all_proxy'))
    return dict(default_v4=v4, default_v6=v6, public_routes=routes, proxy_names=proxies,
                offline_verified=bool(v4['ok'] and v6['ok'] and not v4['text'] and not v6['text']
                                      and not any(r['ok'] for r in routes) and not proxies))


def local_api(path, body=None):
    req = Request('http://127.0.0.1:11434' + path,
                  data=None if body is None else json.dumps(body).encode(),
                  headers={'Content-Type':'application/json'})
    with build_opener(ProxyHandler({})).open(req, timeout=120 if body is not None else 5) as r:
        return json.load(r)


def environment(c, mock):
    if mock:
        return {'mock': True}
    info = dict(platform=platform.platform(), machine=platform.machine(), cpu_count=os.cpu_count(),
                python=platform.python_version(),
                jetpack=command(['dpkg-query','-W','nvidia-jetpack']),
                power_mode=command(['nvpmodel','-q']),
                tegrastats_available=bool(shutil.which('tegrastats')))
    for key,path in (('l4t','/etc/nv_tegra_release'),('ram','/proc/meminfo'),
                     ('board','/proc/device-tree/model')):
        try:
            info[key] = Path(path).read_text(errors='replace').splitlines()[0].strip('\x00')
        except (OSError,IndexError):
            info[key] = None
    info['ollama_version'] = local_api('/api/version')['version']
    candidates = local_api('/api/tags')['models']
    model = next((m for m in candidates if m.get('name') == c['local_model'] or m.get('model') == c['local_model']),None)
    if not model or not model.get('digest'):
        raise RuntimeError('requested local model not installed: '+c['local_model'])
    info['local_model'] = {k:model.get(k) for k in ('name','model','digest','size','details')}
    return info


def residency(c, want_local):
    """Unload only our model; refuse to disturb other users' loaded models."""
    models = local_api('/api/ps')['models']
    target = c['local_model']
    others = [m for m in models if target not in (m.get('name'),m.get('model'))]
    if others:
        raise RuntimeError('another Ollama model is loaded; not modifying it')
    if not want_local and models:
        local_api('/api/generate', {'model':target,'keep_alive':0,'stream':False})
        if local_api('/api/ps')['models']:
            raise RuntimeError('local model did not unload; baseline not isolated')
    return local_api('/api/ps')['models']


def run_condition(c, plan, condition, folder, quota, scenarios, mock):
    from experiment import runner
    from service.backends import Models
    from core.plan import uses_local
    from vehicle import tasks
    folder.mkdir()
    arch = condition['architecture']
    save(folder/'run.json', dict(condition=condition, config=c, mock=mock,
         plan_digest=plan['fingerprint'], network=plan['network']))
    if not mock:
        if plan['network']=='offline':
            evidence=offline_evidence(); save(folder/'network_before.json',evidence)
            if not evidence['offline_verified']: raise RuntimeError('offline route check failed')
        save(folder/'residency_before.json', residency(c, uses_local(arch)))
        if uses_local(arch):
            # Warm-up is excluded from the measured window and separately logged.
            warm = Models(c, quota, folder/'warmup_calls.jsonl')
            warm.call('local', scenarios['AI01'], 'direct', time.monotonic_ns()+int(120e9))
            loaded = local_api('/api/ps')['models']
            if len(loaded)!=1 or loaded[0].get('digest')!=c['model_digest'] or not loaded[0].get('size_vram',0):
                raise RuntimeError('local model digest/GPU placement check failed')
            save(folder/'ollama_before.json', loaded)
    models = Models(c, quota, folder/'calls.jsonl', mock=mock)
    start = time.monotonic_ns()+int((0.3 if mock else 2)*1e9)
    end = start+int(c['questions']*c['interval_s']*1e9)
    procs = runner._start_background(c, condition['load'], start, end, folder, mock)
    try:
        for i,sid in enumerate(condition['scenario_ids']):
            arrival = start+int(i*c['interval_s']*1e9)
            tasks.sleep_until(arrival)
            row = runner.request(models, scenarios[sid], arch, arrival, c)
            row.update(request_id='%s-%03d'%(condition['id'],i), request=scenarios[sid]['request'],
                       expected_response_type=scenarios[sid]['expected']['response_type'])
            with (folder/'requests.jsonl').open('a',encoding='utf-8') as f:
                f.write(json.dumps(row,ensure_ascii=False)+'\n')
            print('%s %d/%d %s correct=%s ms=%.1f %s' % (condition['id'],i+1,c['questions'],sid,
                  row.get('on_time_correct'),row['latency_ms'],row.get('error','')),flush=True)
            if row.get('quota_stop') or row.get('error') in ('codex_chatgpt_login_required','ambiguous_codex_auth'):
                raise RuntimeError('quota/auth failure; incomplete condition retained')
        tasks.sleep_until(end)
    finally:
        # On interruption, do not wait out the whole remaining experimental window.
        for p in procs:
            p.join(timeout=3)
        for p in procs:
            if p.is_alive():
                p.terminate(); p.join(timeout=3)
        save(folder/'measurement.json',dict(start_ns=start,end_ns=end,exitcodes=[p.exitcode for p in procs]))
    if any(p.exitcode!=0 for p in procs):
        raise RuntimeError('background/monitor process failed')
    if not (folder/'periodic.jsonl').exists() or not (folder/'periodic.jsonl').stat().st_size:
        raise RuntimeError('missing vehicle samples')
    if not mock:
        after=local_api('/api/ps')['models']; save(folder/'ollama_after.json',after)
        if not uses_local(arch) and after: raise RuntimeError('unexpected model residency during nonlocal condition')
        if uses_local(arch) and (len(after)!=1 or after[0].get('digest')!=c['model_digest']):
            raise RuntimeError('local model residency changed')
    if not mock and plan['network']=='offline':
        evidence=offline_evidence(); save(folder/'network_after.json',evidence)
        if not evidence['offline_verified']:
            raise RuntimeError('offline route check changed during condition')
    save(folder/'complete.json',{'complete':True})


def fingerprint(plan):
    return hashlib.sha256(json.dumps({k:v for k,v in plan.items() if k!='fingerprint'},
                           sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def make_config(args, base):
    c = dict(base)
    c.update(architectures=list(ARCHS), loads=list(LOADS), seed=args.seed, repeats=args.repeats,
             pilot_confirmed=bool(args.live and args.dataset in ('core','full','random') and args.confirm_settings), cloud_provider='codex_cli', codex_cli_confirmed=args.live,
             codex_pilot_allow_nonfatal=False, codex_research_allow_known_warning=args.allow_code_mode_warning,
             cloud_model=args.model, ollama_url='http://127.0.0.1:11434', local_model='qwen3:4b', local_threads=4, num_ctx=8192,
             max_tokens=512, ollama_think=False, parallel_policy=getattr(args,'parallel_policy','local_judge'), selective_policy=getattr(args,'selective_policy','legacy'), routing_trace=True,
             interval_s=args.interval, deadline_ms={'simple':args.deadline*1000,'complex':args.deadline*1000},
             selective_local_budget_ms=args.local_budget_ms, warmup_s=0,
             period_ms=20, vehicle_deadline_ms=20, vehicle_iterations=args.vehicle_iterations,
             background_rate={'low':0,'high':args.high_rate}, background_iterations=args.background_iterations,
             background_workers=args.workers, monitor_interval_s=0.2,
             cloud_limits=dict(rpm=10,rpd=args.daily_calls,tpm=200000,tpd=args.daily_tokens,
                               estimated_tokens_per_call=args.reserve_tokens,budget_fraction=1))
    if not args.live:
        c.update(interval_s=0.12,deadline_ms={'simple':100,'complex':100},selective_local_budget_ms=50,
                 period_ms=5,vehicle_deadline_ms=5,vehicle_iterations=20,
                 background_iterations=20,background_workers=1,monitor_interval_s=0.05)
    return c


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dataset',choices=('smoke','core','full','offline','random'),default='smoke')
    p.add_argument('--count',type=int,default=60)
    p.add_argument('--network',choices=('online','offline'),default='online')
    p.add_argument('--live',action='store_true')
    p.add_argument('--model',help='exact Codex model ID; required for live core/full/random')
    p.add_argument('--allow-code-mode-warning',action='store_true',help='explicitly permit only the known 0.173.0 host warning under existing safeguards')
    p.add_argument('--interval',type=float,default=None)
    p.add_argument('--deadline',type=float,default=None)
    p.add_argument('--selective-policy',choices=('legacy','validated','risk_aware'),default='risk_aware')
    p.add_argument('--parallel-policy',choices=('local_judge','strict_agreement','validated_cloud_priority'),default='validated_cloud_priority')
    p.add_argument('--local-budget-ms',type=int,default=5000)
    p.add_argument('--repeats',type=int,choices=(1,3,5),default=1)
    p.add_argument('--seed',type=int,default=20261201)
    p.add_argument('--vehicle-iterations',type=int,default=1000)
    p.add_argument('--high-rate',type=float,default=100)
    p.add_argument('--background-iterations',type=int,default=1000)
    p.add_argument('--workers',type=int,default=1)
    p.add_argument('--daily-calls',type=int,default=500)
    p.add_argument('--daily-tokens',type=int,default=10000000)
    p.add_argument('--reserve-tokens',type=int,default=20000)
    p.add_argument('--out',type=Path,default=None)
    p.add_argument('--resume',action='store_true',help='resume saved plan from --out; preserve incomplete folders')
    p.add_argument('--plan-only',action='store_true',help='save plan without model inference')
    p.add_argument('--confirm-settings',action='store_true',help='required for live core/full/random')
    args=p.parse_args(argv)
    if args.resume:
        if args.out is None: p.error('--resume requires --out')
        resume_out=args.out
        saved=load(resume_out/'plan.json')
        args=argparse.Namespace(**saved['invocation'])
        args.out=resume_out; args.resume=True; args.plan_only=False
    if args.interval is None: args.interval=30 if args.dataset=='smoke' else 15
    if args.deadline is None: args.deadline=25 if args.dataset=='smoke' else 14
    from dataset import validate_dataset as ref
    from experiment.config import verify_dataset, code_digest
    from service import codex_cli
    from service.quota import Quota
    from analysis.research_report import report
    verify_dataset()
    if args.resume and args.out is None: p.error('--resume requires --out')
    if args.network=='offline' and args.dataset!='offline': p.error('use --dataset offline for offline comparisons')
    if args.live and args.dataset=='offline' and not args.model:
        p.error('paired online/offline comparison requires the same explicit --model')
    if args.live and args.dataset in ('core','full','random') and not (args.model and args.confirm_settings):
        p.error('live main experiment requires --model and --confirm-settings after smoke/calibration')
    if not (0<args.local_budget_ms<args.deadline*1000<args.interval*1000 and args.high_rate>0
            and min(args.vehicle_iterations,args.background_iterations,args.workers,args.daily_calls,args.daily_tokens,args.reserve_tokens)>0
            and args.reserve_tokens<=min(args.daily_tokens,200000)):
        p.error('invalid deadlines, load or budget')
    c=make_config(args,load('configs/experiment.json'))
    fixed={k:ref.load(n)['scenario_ids'] for k,n in [('smoke','smoke_test_12.json'),('core','core_scenarios_60.json')]}
    ids=select_ids(args.dataset,ref.scenarios,fixed,args.seed,args.count)
    c['questions']=len(ids)
    rows=build_conditions(ids,args.repeats,args.seed)
    mock=not args.live
    out=args.out or Path('results/research')/('%s-%s-%s-%s'%(args.dataset,args.network,'mock' if mock else 'live',time.time_ns()))
    if args.live:
        if platform.system()!='Linux' or not shutil.which('tegrastats'):
            p.error('live runs require the Jetson with tegrastats')
        if args.network=='offline' and not offline_evidence()['offline_verified']:
            p.error('disconnect external network manually, keep loopback; route/proxy check failed')
        if args.network=='online' and offline_evidence()['offline_verified']:
            p.error('no external route; use offline mode if intentional')
        c['codex_cli_version']=codex_cli.version(c)
        codex_cli.check(c)
        if args.allow_code_mode_warning and c['codex_cli_version']!='codex-cli 0.173.0':
            p.error('known warning policy is restricted to Codex 0.173.0')
    env=environment(c,mock)
    if not mock:
        c.update(ollama_version=env['ollama_version'],model_digest=env['local_model']['digest'],local_gpu_mode='gpu_any')
    plan=dict(config=c, dataset=args.dataset, network=args.network, mock=mock,
              selected=ids, runs=rows, code_digest=code_digest(),
              report_digest=hashlib.sha256(Path('analysis/research_report.py').read_bytes()).hexdigest(),
              dataset_digest=hashlib.sha256(json.dumps(ref.scenarios,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
              environment=env, invocation={k:(str(v) if isinstance(v,Path) else v) for k,v in vars(args).items()}, note='Daemon stays active; no sudo or network changes; model-only residency control.')
    plan['fingerprint']=fingerprint(plan)
    if args.resume:
        old=load(out/'plan.json')
        # Environment snapshot can change; require same model, software, board and config.
        for k in ('config','dataset','network','mock','selected','runs','code_digest','dataset_digest','report_digest'):
            if old[k]!=plan[k]: raise SystemExit('resume mismatch: '+k)
        for k in ('machine','board','ollama_version','local_model','power_mode'):
            if old['environment'].get(k)!=env.get(k): raise SystemExit('resume environment mismatch: '+k)
        if old['fingerprint']!=fingerprint(old): raise SystemExit('saved plan integrity check failed')
        plan=old
    else:
        out.mkdir(parents=True,exist_ok=False); save(out/'plan.json',plan)
        save(out/'selected_scenarios.json',[s for s in ref.scenarios if s['id'] in set(ids)])
    print('Results: '+str(out),flush=True)
    print('Conditions=%d; questions=%d; maximum cloud attempts=%d; mock=%s'%(len(rows),len(ids),max_cloud(rows),mock),flush=True)
    if args.plan_only:
        report(out); print('Plan only; no model inference sent.'); return 0
    # Linux lock shared across all new live runs, and per-folder lock for resume.
    # No global lock on Windows mock; the actual Jetson is Linux.
    lockpath=Path('results/.research-live.lock') if not mock else out/'.lock'
    lockpath.parent.mkdir(parents=True,exist_ok=True)
    lock=lockpath.open('a+')
    try:
        if platform.system()=='Linux':
            import fcntl
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        ledger=out/'mock_ledger.jsonl' if mock else LEDGER
        ledger.parent.mkdir(parents=True,exist_ok=True)
        quota=Quota(c['cloud_limits'],ledger)
        scenarios={s['id']:s for s in ref.scenarios}
        for condition in rows:
            folder=out/condition['id']
            if (folder/'complete.json').exists(): continue
            if folder.exists():
                if not args.resume: raise RuntimeError('incomplete directory exists')
                folder.rename(out/('incomplete-'+folder.name+'-'+str(time.time_ns())))
            if not mock and max_cloud([condition]):
                quota.check_run(len(condition['scenario_ids']),c['interval_s'])
            if not mock and args.network=='offline':
                evidence=offline_evidence()
                if not evidence['offline_verified']: raise RuntimeError('offline route check failed')
                save(out/'network_before.json',evidence)
            run_condition(c,plan,condition,folder,quota,scenarios,mock)
            report(out,quiet=True)
        report(out)
        from analysis.research_detail import detail
        detail(out)
    except (RuntimeError, OSError, ValueError) as exc:
        print('Stopped: '+str(exc)+'; completed results retained in '+str(out)); return 1
    except KeyboardInterrupt:
        print('Interrupted; completed results retained; resume with --resume --out '+str(out)); return 130
    finally:
        lock.close()
    print('Completed '+str(out),flush=True)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
