"""Read-only numeric reports; screenshot-ready text, CSV and JSON, never charts."""
from __future__ import annotations

import argparse
import collections
import csv
import json
import math
import statistics
from pathlib import Path


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def rows(path):
    return [json.loads(s) for s in path.read_text(encoding='utf-8').splitlines() if s.strip()] if path.exists() else []


def mean(values):
    values = [v for v in values if v is not None]
    return statistics.mean(values) if values else None


def pct(n,d):
    return 100*n/d if d else None


def pctl(vals,p):
    return sorted(vals)[max(0,math.ceil(len(vals)*p)-1)] if vals else None


def dump(path,obj):
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2),encoding='utf-8')


def write_csv(path, records):
    fields=list(dict.fromkeys(k for r in records for k in r))
    with path.open('w',newline='',encoding='utf-8-sig') as f:
        if not fields: return
        w=csv.DictWriter(f,fieldnames=fields); w.writeheader()
        w.writerows({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(dict,list)) else v for k,v in r.items()} for r in records)


def ai_metrics(reqs,calls,arch):
    n=len(reqs)
    lat=[r['latency_ms'] for r in reqs]
    valid=[r for r in reqs if 'response' in r and 'error' not in r]
    correct=sum(r.get('semantic_correct') is True for r in reqs)
    ontime=sum(r.get('on_time_correct') is True for r in reqs)
    clouds=[c for c in calls if c.get('provider')=='cloud']
    locals_=[c for c in calls if c.get('provider')=='local']
    usage=[c.get('usage') or {} for c in clouds]
    def tokens(key):
        vals=[u.get(key) for u in usage]
        return sum(v for v in vals if type(v) is int) if any(type(v) is int for v in vals) else (0 if not clouds else None)
    grouped=collections.defaultdict(list)
    for c in calls: grouped[c.get('scenario')].append(c)
    paired=matched=fused=overlaps=0
    for r in reqs:
        group=grouped[r['scenario']]
        a=next((c for c in group if c.get('provider')=='local' and c.get('stage')=='direct'),None)
        b=next((c for c in group if c.get('provider')=='cloud' and c.get('stage')=='direct'),None)
        if arch=='parallel' and a and b:
            overlaps+=int(max(a['start_ns'],b['start_ns'])<min(a['end_ns'],b['end_ns']))
            if not a.get('error') and not b.get('error'):
                # Existing manager uses canonical shape and a separate local fusion stage.
                # Compare the actual provider outputs; malformed outputs are not an agreement sample.
                try:
                    from core.command import shape
                    def canon(c):
                        obj=shape(json.loads(c['raw_content']))
                        return json.dumps({**obj,'commands':sorted(obj['commands'],key=lambda x:x['function'])},sort_keys=True)
                    equal=canon(a)==canon(b)
                    paired+=1; matched+=int(equal)
                except (ValueError,KeyError,TypeError):
                    pass
                except Exception as e:
                    if type(e).__name__!='ValidationError': raise
            fused+=int(any(c.get('stage')=='fusion' for c in group))
    # Report returned valid plans, not pure JSON parse rate (validator also checks policy).
    errors=dict(collections.Counter(r.get('error') for r in reqs if r.get('error')))
    fallback=dict(collections.Counter(r.get('fallback_reason') for r in reqs if r.get('fallback_reason')))
    timeout=sum(r['latency_ms']>r['deadline_ms'] or r.get('error') in ('timeout','late_reply','queue_expired') for r in reqs)
    # Transport-or-timeout is ambiguous, so preserve a separate count rather than guess.
    observable_json=[]
    for call in calls:
        if 'raw_content' in call:
            try: observable_json.append(isinstance(json.loads(call['raw_content']),dict))
            except (ValueError,TypeError): observable_json.append(False)
        elif call.get('error')=='invalid_json': observable_json.append(False)
    total=tokens('total_tokens')
    missing=sum(type(u.get('total_tokens')) is not int for u in usage)
    return dict(requests=n,correct_pct=pct(correct,n),success_pct=pct(ontime,n),
        valid_response_pct=pct(len(valid),n),json_valid_pct=pct(sum(observable_json),len(observable_json)),json_observed_calls=len(observable_json),availability_pct=pct(sum(r['latency_ms']<=r['deadline_ms'] for r in valid),n),error_pct=pct(sum(errors.values()),n),
        timeout_pct=pct(timeout,n),latency_mean_ms=mean(lat),latency_median_ms=statistics.median(lat) if lat else None,
        latency_p95_ms=pctl(lat,.95),latency_max_ms=max(lat) if lat else None,
        failure_latency_mean_ms=mean([r['latency_ms'] for r in reqs if r.get('error')]),
        local_calls=len(locals_),cloud_attempts=len(clouds),cloud_call_pct=pct(sum(bool(r.get('cloud_called')) for r in reqs),n),
        local_completion_pct=pct(sum(r.get('on_time_correct') is True and not r.get('cloud_called') for r in reqs),n),
        fallback_pct=pct(sum(fallback.values()),n),fallback_reasons=fallback,errors=errors,
        network_or_timeout_count=errors.get('transport_or_timeout',0),parallel_pairs=paired,
        parallel_agreement_pct=pct(matched,paired) if arch=='parallel' else None,
        parallel_fusion_pct=pct(fused,n) if arch=='parallel' else None,
        parallel_overlap_pct=pct(overlaps,n) if arch=='parallel' else None,
        cloud_input_tokens=tokens('input_tokens'),cloud_output_tokens=tokens('output_tokens'),
        cloud_cached_tokens=tokens('cached_input_tokens'),cloud_tokens_reported=total,
        cloud_usage_missing=missing,cloud_tokens_per_correct=(total/correct if total is not None and correct and not missing else None),
        code_mode_warnings=sum(bool((c.get('codex_diagnostics') or {}).get('pilot_warning_accepted')) for c in clouds))


def resource_metrics(samples,tegra,window,request_count):
    from core import metrics
    result=metrics.resources(samples,[r['raw'] for r in tegra])
    per_core=collections.defaultdict(list); totals=[]; prev={}
    mem=[]
    for row in samples:
        now=metrics.cpu_counters(row['cpu']); dt=db=0
        for core,(t,b) in now.items():
            if core in prev and t>prev[core][0]:
                x=t-prev[core][0]; y=b-prev[core][1]
                if 0<=y<=x:
                    per_core[core].append(100*y/x);dt+=x;db+=y
        if dt: totals.append(100*db/dt)
        prev=now
        kv={}
        for line in row.get('mem','').splitlines():
            p=line.replace(':','').split()
            if len(p)>=2 and p[0] in ('MemTotal','MemAvailable'):
                try: kv[p[0]]=int(p[1])/1024
                except ValueError: pass
        if len(kv)==2: mem.append(kv['MemTotal']-kv['MemAvailable'])
    parsed=[(r['ts_ns'],metrics.parse_tegra(r['raw'])) for r in tegra]
    result['cpu_busy_pct_max']=max(totals) if totals else None
    result['core_cpu_pct_mean']={k:mean(v) for k,v in sorted(per_core.items())}
    result['core_cpu_pct_max']={k:max(v) for k,v in sorted(per_core.items())}
    result['ram_proc_used_mib_mean']=mean(mem)
    result['ram_proc_used_mib_max']=max(mem) if mem else None
    for k in ('gpu_pct','emc_pct','ram_used_mb','board_power_mw'):
        vals=[r[k] for _,r in parsed if k in r]
        result[k+'_max']=max(vals) if vals else None
    power=[(t,r['board_power_mw']/1000) for t,r in parsed if 'board_power_mw' in r]
    dur=(window['end_ns']-window['start_ns'])/1e9
    coverage=(power[-1][0]-power[0][0])/1e9/dur if len(power)>1 and dur>0 else None
    # Integrate only if the available sensor spans most of the measurement window.
    # This is board-level sampled energy, not LLM-only energy.
    gaps=[(b[0]-a[0])/1e9 for a,b in zip(power,power[1:])]
    energy=sum(g*(a[1]+b[1])/2 for g,a,b in zip(gaps,power,power[1:])) if coverage is not None and coverage>=.90 and max(gaps,default=0)<=2 else None
    result.update(power_coverage_pct=coverage*100 if coverage is not None else None,
                  sampled_board_energy_j=energy,
                  sampled_board_energy_j_per_request=energy/request_count if energy is not None and request_count else None,
                  resource_samples=len(samples),tegrastats_samples=len(tegra))
    return result


def analyze_condition(folder,plan):
    from core import metrics
    run=load(folder/'run.json'); c=run['config']; condition=run['condition']
    if run['plan_digest']!=plan['fingerprint'] or run['mock']!=plan['mock']:
        raise ValueError('mixed run: '+str(folder))
    req=rows(folder/'requests.jsonl'); calls=rows(folder/'calls.jsonl'); cyc=rows(folder/'periodic.jsonl')
    window=load(folder/'measurement.json'); dur=(window['end_ns']-window['start_ns'])/1e9
    if len(req)!=len(condition['scenario_ids']) or [r['scenario'] for r in req]!=condition['scenario_ids']:
        raise ValueError('incomplete or reordered request records: '+str(folder))
    res={k:condition[k] for k in ('id','architecture','load','repeat')}
    res.update(mock=plan['mock'],network=plan['network'],duration_s=dur)
    res.update(ai_metrics(req,calls,condition['architecture']))
    res.update(metrics.vehicle(cyc,math.ceil(dur*1000/c['period_ms'])))
    res['response_mean_ms']=mean([r['response_ms'] for r in cyc if not r['skipped']])
    res['local_window_p99_ms']=metrics.local_window_p99(cyc,calls)
    res.update(metrics.background([r for p in folder.glob('background_*.jsonl') for r in rows(p)],dur))
    res.update(resource_metrics(rows(folder/'resources.jsonl'),rows(folder/'tegrastats.jsonl'),window,len(req)))
    for r in req:
        r.update({k:res[k] for k in ('architecture','load','repeat','mock','network')})
    return res,req


def aggregate(runs):
    groups=collections.defaultdict(list)
    for r in runs: groups[(r['architecture'],r['load'])].append(r)
    out=[]
    order=('baseline','local','cloud','selective','parallel')
    for a,l in sorted(groups,key=lambda x:(order.index(x[0]),x[1]!='low')):
        g=groups[a,l]; d=dict(architecture=a,load=l,repeats=len(g))
        keys=list(dict.fromkeys(k for r in g for k,v in r.items() if k not in ('repeat','mock') and type(v) in (int,float)))
        for k in keys:
            v=[r[k] for r in g if type(r.get(k)) in (int,float)]
            d[k]=mean(v); d[k+'_sd']=statistics.stdev(v) if len(v)>1 else None
            d[k+'_n']=len(v)
        out.append(d)
    return out


def table(path,title,records,columns,meta):
    def fmt(v):
        if v is None:return 'NA'
        if type(v) is float:return ('%.3f'%v).rstrip('0').rstrip('.')
        return str(v)
    headings=[h for _,h in columns]
    data=[[fmt(r.get(k)) for k,_ in columns] for r in records]
    widths=[max(len(h),*(len(r[i]) for r in data)) if data else len(h) for i,h in enumerate(headings)]
    lines=[title,meta,'', ' '.join(h.ljust(w) for h,w in zip(headings,widths)), ' '.join('-'*w for w in widths)]
    lines+=[' '.join(s.ljust(w) for s,w in zip(row,widths)) for row in data]
    lines+=['','NA = not measured / not applicable; mean over completed repeats.']
    path.write_text('\n'.join(lines)+'\n',encoding='utf-8')


def report(root,quiet=False):
    root=Path(root); plan=load(root/'plan.json'); runs=[]; requests=[]
    for condition in plan['runs']:
        folder=root/condition['id']
        if (folder/'complete.json').exists():
            r,req=analyze_condition(folder,plan);runs.append(r);requests.extend(req)
    base={(r['load'],r['repeat']):r for r in runs if r['architecture']=='baseline'}
    for r in runs:
        matched=base.get((r['load'],r['repeat']),{})
        b=matched.get('response_p99_ms');v=r.get('response_p99_ms')
        bm=matched.get('deadline_miss_pct');vm=r.get('deadline_miss_pct')
        r['deadline_miss_delta_pp']=vm-bm if vm is not None and bm is not None else None
        r['p99_delta_ms']=v-b if v is not None and b is not None else None
        r['p99_delta_pct']=100*(v-b)/b if v is not None and b else None
    agg=aggregate(runs); dest=root/'report';dest.mkdir(exist_ok=True)
    mode='MOCK - NOT RESEARCH DATA' if plan['mock'] else 'LIVE'
    meta='%s | %s | %s | completed %d/%d | ID %s'%(mode,plan['dataset'],plan['network'],len(runs),len(plan['runs']),root.name)
    common=[('architecture','Arch'),('load','Load'),('repeats','Rep')]
    sections=[
      ('01_ai_accuracy.txt','AI accuracy (%)', [('requests','N'),('correct_pct','Correct'),('success_pct','OnTime'),('valid_response_pct','Valid'),('error_pct','Error'),('timeout_pct','Timeout')]),
      ('02_ai_latency.txt','AI latency (ms)', [('latency_mean_ms','Mean'),('latency_median_ms','Median'),('latency_p95_ms','P95'),('latency_max_ms','Max'),('failure_latency_mean_ms','FailMean')]),
      ('03_vehicle.txt','Vehicle timing (ms); miss (%)',[('response_mean_ms','Mean'),('response_p99_ms','P99'),('jitter_p99_ms','Jitter99'),('deadline_miss_pct','Miss%'),('p99_delta_pct','Delta%')]),
      ('04_vehicle_detail.txt','Vehicle details (ms); background jobs/s',[('execution_p99_ms','Exec99'),('response_max_ms','Max'),('local_window_p99_ms','Local99'),('background_jobs_per_s','Jobs/s'),('background_latency_p95_ms','Bg95')]),
      ('05_resources.txt','CPU/GPU utilization (%) and RAM (MB)',[('cpu_busy_pct_mean','CPUavg'),('cpu_busy_pct_max','CPUmax'),('gpu_pct_mean','GPUavg'),('gpu_pct_max','GPUmax'),('ram_used_mb_mean','RAMavg'),('ram_used_mb_max','RAMmax')]),
      ('06_cloud.txt','Cloud dependency (%) and reported usage',[('cloud_call_pct','Cloud%'),('local_completion_pct','LocalOK%'),('fallback_pct','Fallback%'),('parallel_agreement_pct','Agree%'),('parallel_fusion_pct','Fusion%')]),
      ('07_tokens.txt','Token counts (per completed run mean)',[('cloud_attempts','Calls'),('cloud_input_tokens','Input'),('cloud_output_tokens','Output'),('cloud_tokens_reported','Total'),('cloud_usage_missing','Missing')]),
      ('08_power.txt','Power (mW), sampled board energy (J)',[('board_power_mw_mean','PowerAvg'),('board_power_mw_max','PowerMax'),('sampled_board_energy_j','Energy'),('sampled_board_energy_j_per_request','J/Req'),('power_coverage_pct','Cover%')]),
      ('09_offline.txt','Network mode: '+plan['network']+' (availability, accuracy %, errors)',[('availability_pct','Available'),('success_pct','OnTime'),('error_pct','Error'),('failure_latency_mean_ms','FailMs'),('network_or_timeout_count','Net/TO')]),
    ]
    for name,title,cols in sections:table(dest/name,title,agg,common+cols,meta)
    grouped=collections.defaultdict(list)
    for r in requests:grouped[r['architecture'],r['load'],r['command_type']].append(r)
    cats=[dict(architecture=a,load=l,category=k,n=len(g),correct_pct=pct(sum(r['semantic_correct'] for r in g),len(g)),
               success_pct=pct(sum(r['on_time_correct'] for r in g),len(g))) for (a,l,k),g in sorted(grouped.items())]
    table(dest/'10_categories.txt','Question type accuracy (%)',cats,[('architecture','Arch'),('load','Load'),('category','Type'),('n','N'),('correct_pct','Correct'),('success_pct','OnTime')],meta)
    err_rows=[]
    for r in runs:
        for field,kind in (('errors','error'),('fallback_reasons','fallback')):
            for name,n in r[field].items():err_rows.append(dict(architecture=r['architecture'],load=r['load'],repeat=r['repeat'],kind=kind,reason=name,count=n))
    table(dest/'12_errors.txt','Error and fallback counts',err_rows,[('architecture','Arch'),('load','Load'),('repeat','Rep'),('kind','Kind'),('reason','Reason'),('count','N')],meta)
    core_rows=[dict(architecture=r['architecture'],load=r['load'],repeat=r['repeat'],core=k,mean=v,peak=r['core_cpu_pct_max'].get(k)) for r in runs for k,v in r['core_cpu_pct_mean'].items()]
    table(dest/'13_cpu_cores.txt','Per-core CPU utilization (%)',core_rows,[('architecture','Arch'),('load','Load'),('repeat','Rep'),('core','CPU'),('mean','Mean'),('peak','Max')],meta)
    table(dest/'14_cloud_detail.txt','Cloud details (%) and tokens',[*agg],common+[('parallel_overlap_pct','Overlap%'),('cloud_cached_tokens','Cached'),('cloud_tokens_per_correct','Tok/Correct'),('code_mode_warnings','Warnings')],meta)
    table(dest/'15_resources_detail.txt','Resource details; EMC (%), RAM (MiB)',agg,common+[('emc_pct_mean','EMCavg'),('emc_pct_max','EMCmax'),('ram_proc_used_mib_mean','RAMavg'),('ram_proc_used_mib_max','RAMmax'),('resource_samples','CPU N'),('tegrastats_samples','Tegra N')],meta)
    temp_rows=[dict(architecture=r['architecture'],load=r['load'],repeat=r['repeat'],sensor=k,max_c=v) for r in runs for k,v in r.get('temperature_max_c',{}).items()]
    table(dest/'16_temperature.txt','Maximum sensor temperature (C)',temp_rows,[('architecture','Arch'),('load','Load'),('repeat','Rep'),('sensor','Sensor'),('max_c','Max C')],meta)
    table(dest/'17_validation.txt','JSON validity among observable provider replies; availability (%)',agg,common+[('json_observed_calls','JSON N'),('json_valid_pct','JSON OK%'),('availability_pct','Avail%'),('p99_delta_ms','P99 Delta ms'),('deadline_miss_delta_pp','Miss Delta pp')],meta)
    (dest/'11_settings.txt').write_text(meta+'\n\n'+json.dumps({'environment':plan['environment'],'config':plan['config'],'selected':plan['selected']},ensure_ascii=False,indent=2),encoding='utf-8')
    dump(dest/'summary.json',{'meta':meta,'runs':runs,'conditions':agg,'categories':cats})
    write_csv(dest/'run_metrics.csv',runs);write_csv(dest/'condition_metrics.csv',agg);write_csv(dest/'request_metrics.csv',requests);write_csv(dest/'category_metrics.csv',cats)
    if not quiet:print(meta+'\nReports: '+str(dest))
    return agg


def compare_offline(offline_root,online_root):
    offline_root,online_root=Path(offline_root),Path(online_root)
    offline,online=load(offline_root/'plan.json'),load(online_root/'plan.json')
    if offline['network']!='offline' or online['network']!='online' or offline['mock'] or online['mock']:
        raise ValueError('comparison requires live offline and online runs')
    if offline['dataset']!='offline' or online['dataset']!='offline':
        raise ValueError('use the same offline five-question dataset for both runs')
    for key in ('config','selected','runs','code_digest','dataset_digest','report_digest'):
        if offline[key]!=online[key]: raise ValueError('comparison settings differ: '+key)
    for key in ('machine','board','ollama_version','local_model','power_mode'):
        if offline['environment'].get(key)!=online['environment'].get(key):
            raise ValueError('comparison hardware/model differs: '+key)
    off_rows=report(offline_root,quiet=True);on_rows=report(online_root,quiet=True)
    if sum(r['repeats'] for r in off_rows)!=len(offline['runs']) or sum(r['repeats'] for r in on_rows)!=len(online['runs']):
        raise ValueError('comparison requires all planned conditions to complete')
    on={(r['architecture'],r['load']):r for r in on_rows}
    comparisons=[]
    for o in off_rows:
        a,l=o['architecture'],o['load'];n=on[a,l]
        x,y=n.get('success_pct'),o.get('success_pct')
        av,bv=n.get('availability_pct'),o.get('availability_pct')
        comparisons.append(dict(architecture=a,load=l,online_accuracy=x,offline_accuracy=y,
            accuracy_retention_pct=(100*y/x if x and y is not None else None),
            online_availability=av,offline_availability=bv,
            offline_failure_latency_ms=o.get('failure_latency_mean_ms'),
            online_vehicle_p99_ms=n.get('response_p99_ms'),offline_vehicle_p99_ms=o.get('response_p99_ms'),
            online_vehicle_miss_pct=n.get('deadline_miss_pct'),offline_vehicle_miss_pct=o.get('deadline_miss_pct')))
    dest=offline_root/'report';meta='LIVE | same five scenarios and settings | online '+online_root.name+' | offline '+offline_root.name
    common=[('architecture','Arch'),('load','Load')]
    table(dest/'18_online_offline.txt','Online vs offline accuracy and availability (%)',comparisons,common+[('online_accuracy','On OK'),('offline_accuracy','Off OK'),('accuracy_retention_pct','Retain%'),('online_availability','On Avail'),('offline_availability','Off Avail')],meta)
    table(dest/'19_offline_vehicle.txt','Offline failure and vehicle timing (ms); miss (%)',comparisons,common+[('offline_failure_latency_ms','FailMean'),('online_vehicle_p99_ms','On P99'),('offline_vehicle_p99_ms','Off P99'),('online_vehicle_miss_pct','On Miss%'),('offline_vehicle_miss_pct','Off Miss%')],meta)
    write_csv(dest/'online_offline_metrics.csv',comparisons)
    dump(dest/'online_offline_metrics.json',comparisons)
    print('Comparison saved: '+str(dest))
    return comparisons


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('results',type=Path)
    p.add_argument('--compare-online',type=Path)
    args=p.parse_args()
    if args.compare_online: compare_offline(args.results,args.compare_online)
    else: report(args.results)


if __name__=='__main__': main()
