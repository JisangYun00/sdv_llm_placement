"""Post-run routing audit only; never imported by the online manager."""
import collections
import json
from analysis.research_report import rows, load, table, write_csv, pct


def candidate_correct(scenario, calls):
    from core.command import shape, validate
    from dataset import validate_dataset as ref
    import jsonschema
    local = [c for c in calls if c.get('provider') == 'local' and c.get('stage') == 'direct']
    if len(local) != 1 or scenario is None:
        return None
    c = local[0]
    if c.get('error'):
        return False
    if 'raw_content' not in c:
        return None
    try:
        response = shape(json.loads(c['raw_content']))
        validate(scenario, response)
        return bool(ref.evaluate(scenario, response, 0, 1)['semantic_correct'])
    except (ValueError, KeyError, TypeError, jsonschema.ValidationError):
        return False


def audit(root, meta):
    plan=load(root/'plan.json'); dest=root/'report'; dest.mkdir(exist_ok=True)
    selected=root/'selected_scenarios.json'
    scenarios={s['id']:s for s in load(selected)} if selected.exists() else {}
    records=[]; groups=collections.defaultdict(list)
    for cond in plan['runs']:
        if cond['architecture']!='selective': continue
        folder=root/cond['id']
        if not (folder/'complete.json').exists(): continue
        calls=collections.defaultdict(list)
        for call in rows(folder/'calls.jsonl'): calls[call.get('scenario')].append(call)
        for r in rows(folder/'requests.jsonl'):
            sid=r['scenario']; local=candidate_correct(scenarios.get(sid),calls[sid]); cloud=bool(r.get('cloud_called')); final=bool(r.get('semantic_correct'))
            d=dict(load=cond['load'],repeat=cond['repeat'],scenario=sid,category=r.get('command_type'),local_ok=None if local is None else int(local),cloud=int(cloud),final_ok=int(final),ontime=int(bool(r.get('on_time_correct'))),reason=r.get('routing_reason') or r.get('fallback_reason') or 'not_recorded')
            records.append(d);groups[cond['load'],cond['repeat']].append(d)
    summary=[]
    for (l,rep),g in sorted(groups.items()):
        known=[d for d in g if d['local_ok'] is not None];wrong=[d for d in known if not d['local_ok']];right=[d for d in known if d['local_ok']]; escalated=[d for d in wrong if d['cloud']]
        summary.append(dict(load=l,repeat=rep,n=len(g),known=len(known),local_wrong=len(wrong),caught=sum(d['cloud'] for d in wrong),missed=sum(not d['cloud'] for d in wrong),unneeded=sum(d['cloud'] for d in right),rescued=sum(d['final_ok'] for d in escalated),rescued_ontime=sum(d['ontime'] for d in escalated),regressed=sum(d['cloud'] and not d['final_ok'] for d in right),recall=pct(sum(d['cloud'] for d in wrong),len(wrong)),cloud_pct=pct(sum(d['cloud'] for d in g),len(g))))
    table(dest/'27_selective_audit.txt','Post-run candidate scoring only; semantic local OK ignores latency; unknown=NA',records,[(k,k) for k in ('load','repeat','scenario','category','local_ok','cloud','final_ok','ontime','reason')],meta)
    table(dest/'28_selective_effectiveness.txt','Per-repeat routing audit; unneeded=correct local escalated; rescued=wrong local corrected',summary,[(k,k) for k in ('load','repeat','n','known','local_wrong','caught','missed','unneeded','rescued','rescued_ontime','regressed','recall','cloud_pct')],meta)
    write_csv(dest/'selective_audit.csv',records);write_csv(dest/'selective_effectiveness.csv',summary)
