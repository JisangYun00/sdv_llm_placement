"""Additional numeric reports; reads recorded runs only, never calls a model."""
from __future__ import annotations
import collections
import statistics
from pathlib import Path
from analysis.research_report import load, rows, table, write_csv, mean, pct, pctl, aggregate


def detail(root, runs=None, requests=None):
    root=Path(root); plan=load(root/'plan.json'); dest=root/'report'; dest.mkdir(exist_ok=True)
    if runs is None:
        runs=load(dest/'summary.json')['runs']
    qs=[]; active=[]; routes=[]
    selected_file=root/'selected_scenarios.json'
    selected={s['id']:s for s in load(selected_file)} if selected_file.exists() else {}
    for cond in plan['runs']:
        f=root/cond['id']
        if not (f/'complete.json').exists(): continue
        run=load(f/'run.json')
        if run['plan_digest']!=plan['fingerprint'] or run['mock']!=plan['mock']:
            raise ValueError('mixed run: '+str(f))
        req=rows(f/'requests.jsonl'); calls=rows(f/'calls.jsonl')
        if [r['scenario'] for r in req]!=cond['scenario_ids']: raise ValueError('incomplete records')
        common={k:cond[k] for k in ('architecture','load','repeat')}
        for r in req:
            q=dict(r,**common); q['correct']=int(r.get('semantic_correct') is True); q['ontime']=int(r.get('on_time_correct') is True)
            q['cloud']=int(bool(r.get('cloud_called')))
            q['decision']=r.get('routing_decision') or ('legacy_cloud_attempt' if q['cloud'] else 'legacy_no_cloud_attempt')
            q['reason']=r.get('routing_reason') or r.get('fallback_reason') or 'not_recorded'
            q['expected']=selected.get(r['scenario'],{}).get('expected')
            q['candidate_calls']=[{k:c.get(k) for k in ('provider','stage','raw_content','error','detail')} for c in calls if c.get('scenario')==r['scenario']]
            qs.append(q)
            if cond['architecture']=='selective': routes.append(q)
        active.append(dict(common,**active_metrics(f,calls)))
    meta=('%s | %s | %s | completed %d/%d | %s'%('MOCK - NOT RESEARCH DATA' if plan['mock'] else 'LIVE',plan['dataset'],plan['network'],len(active),len(plan['runs']),root.name))
    cats=[]; grouped=collections.defaultdict(list)
    for q in qs: grouped[q['architecture'],q['load'],q['repeat'],q['command_type']].append(q)
    for (a,l,r,k),g in sorted(grouped.items()):
        n=len(g); lat=[x['latency_ms'] for x in g]
        cats.append(dict(architecture=a,load=l,repeat=r,category=k,n=n,correct=sum(x['correct'] for x in g),accuracy=pct(sum(x['correct'] for x in g),n),ontime=pct(sum(x['ontime'] for x in g),n),mean_ms=mean(lat),p95_ms=pctl(lat,.95),max_ms=max(lat),cloud_pct=pct(sum(x['cloud'] for x in g),n),error_pct=pct(sum(bool(x.get('error')) for x in g),n)))
    combined=[]; grouped=collections.defaultdict(list)
    for c in cats: grouped[c['architecture'],c['load'],c['category']].append(c)
    for (a,l,k),g in sorted(grouped.items()):
        d=dict(architecture=a,load=l,category=k,repeats=len(g),n=sum(x['n'] for x in g),correct=sum(x['correct'] for x in g))
        for key in ('accuracy','ontime','mean_ms','p95_ms','max_ms','cloud_pct','error_pct'):
            v=[x[key] for x in g];d[key]=mean(v);d[key+'_sd']=statistics.stdev(v) if len(v)>1 else None
        combined.append(d)
    common=[('architecture','Arch'),('load','Load'),('category','Type'),('repeats','Rep'),('n','N')]
    table(dest/'20_category_accuracy.txt','Category accuracy (%); mean of repeats; N total',combined,common+[('correct','OK'),('accuracy','Acc%'),('accuracy_sd','SD'),('ontime','OnTime%'),('cloud_pct','Cloud%'),('error_pct','Error%')],meta)
    table(dest/'21_category_latency.txt','Category latency (ms); all requests; mean of repeat percentiles',combined,common+[('mean_ms','Mean'),('mean_ms_sd','SD'),('p95_ms','P95'),('max_ms','MaxAvg')],meta)
    cols=[('architecture','Arch'),('load','Load'),('repeat','Rep'),('scenario','ID')]
    table(dest/'22_selective_routing.txt','Selective routing; legacy reasons not recorded are unknown',routes,cols[1:]+[('decision','Decision'),('reason','Reason'),('correct','OK'),('latency_ms','ms')],meta)
    table(dest/'23_question_results.txt','Question results; 1=correct, 0=incorrect',qs,cols+[('command_type','Type'),('correct','OK'),('ontime','OnTime'),('latency_ms','ms'),('cloud','Cloud'),('error','Error')],meta)
    # Long-form repeat metrics, one line per metric and condition, with actual replicate IDs.
    keys=['correct_pct','success_pct','latency_mean_ms','latency_p95_ms','response_p99_ms','deadline_miss_pct','cpu_busy_pct_mean','gpu_pct_mean','ram_used_mb_mean','cloud_call_pct','cloud_tokens_reported']
    rep=[]; groups=collections.defaultdict(list)
    for r in runs: groups[r['architecture'],r['load']].append(r)
    for (a,l),g in sorted(groups.items()):
        for k in keys:
            d=dict(architecture=a,load=l,metric=k); vs=[]
            for r in g:
                v=r.get(k);d['r'+str(r['repeat'])]=v
                if type(v) in (int,float):vs.append(v)
            d.update(mean=mean(vs),sd=statistics.stdev(vs) if len(vs)>1 else None,n=len(vs));rep.append(d)
    table(dest/'24_repeat_metrics.txt','Repeat values and sample SD; see metric names for units',rep,[('architecture','Arch'),('load','Load'),('metric','Metric')]+[('r'+str(i),'R'+str(i)) for i in sorted({r['repeat'] for r in runs})]+[('mean','Mean'),('sd','SD'),('n','N')],meta)
    table(dest/'25_active_resources.txt','LLM-active samples only; mean of repeats; CPU interval fully within call; no samples=NA',aggregate(active),[('architecture','Arch'),('load','Load'),('repeats','Rep'),('cpu','CPU%'),('gpu','GPU%'),('ram','RAM MB'),('vehicle_p99','Veh99 ms'),('cpu_n','CPU N'),('gpu_n','GPU N')],meta)
    write_csv(dest/'category_repeat_detail.csv',cats);write_csv(dest/'category_detail.csv',combined);write_csv(dest/'question_detail.csv',qs);write_csv(dest/'repeat_detail.csv',rep);write_csv(dest/'active_resources.csv',active)
    # Full question and stored response including error detail, no inferred ground truth.
    import json
    (dest/'26_question_evidence.txt').write_text(meta+'\n\n'+'\n\n'.join(json.dumps({k:q.get(k) for k in ('architecture','load','repeat','scenario','request','expected_response_type','expected','response','candidate_calls','semantic_correct','on_time_correct','error','detail','decision','reason')},ensure_ascii=False) for q in qs),encoding='utf-8')
    from analysis.selective_audit import audit
    audit(root, meta)
    return combined


def active_metrics(folder,calls):
    from core import metrics
    spans=sorted((c['start_ns'],c['end_ns']) for c in calls if 'start_ns' in c and 'end_ns' in c and c['end_ns']>c['start_ns'])
    merged=[]
    for a,b in spans:
        if merged and a<=merged[-1][1]: merged[-1]=(merged[-1][0],max(b,merged[-1][1]))
        else: merged.append((a,b))
    def inside(a,b): return any(x<=a<=b<=y for x,y in merged)
    cpu=[]; gpu=[]; ram=[]; veh=[]; prev=None
    for r in rows(folder/'resources.jsonl'):
        if 'ts_ns' not in r: continue
        now=metrics.cpu_counters(r['cpu']); t=r['ts_ns']
        if prev and inside(prev[0],t):
            dt=db=0
            for k,(n,b) in now.items():
                if k in prev[1]:
                    x=n-prev[1][k][0];y=b-prev[1][k][1]
                    if x>0 and 0<=y<=x:dt+=x;db+=y
            if dt:cpu.append(100*db/dt)
        prev=(t,now)
    for r in rows(folder/'tegrastats.jsonl'):
        t=r.get('ts_ns');
        if t is not None and inside(t,t):
            d=metrics.parse_tegra(r['raw'])
            if 'gpu_pct' in d:gpu.append(d['gpu_pct'])
            if 'ram_used_mb' in d:ram.append(d['ram_used_mb'])
    for r in rows(folder/'periodic.jsonl'):
        t=r.get('release_ns')
        if t is not None and inside(t,t) and not r.get('skipped') and 'response_ms' in r:veh.append(r['response_ms'])
    return dict(cpu=mean(cpu),gpu=mean(gpu),ram=mean(ram),vehicle_p99=pctl(veh,.99),cpu_n=len(cpu),gpu_n=len(gpu),vehicle_n=len(veh))


if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('results',type=Path);a=p.parse_args();detail(a.results);print('Additional reports saved: '+str(a.results/'report'))
