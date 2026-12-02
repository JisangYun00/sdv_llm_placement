"""Offline static validation + reference evaluator self-test. No LLM or hardware calls."""
import json, pathlib, itertools
P=pathlib.Path(__file__).parent
def load(n):return json.loads((P/n).read_text(encoding='utf-8'))
F=load('vehicle_functions.json'); fields=F['functions']; scenarios=load('ai_scenarios_96.json'); policy=load('evaluation_policy.json')
def bounds(k,s):
 d={**fields[k],**F['profiles'][s['context']['vehicle_profile']].get(k,{})}; lo,hi=d.get('min'),d.get('max')
 if k in s['context']['limits']:
  a,b=s['context']['limits'][k];lo=max(lo,a);hi=min(hi,b)
 return d,lo,hi
def valid(k,v,s):
 d,lo,hi=bounds(k,s); t={'boolean':bool,'integer':int,'string':str}[d['type']]
 return type(v)==t and (lo is None or lo<=v<=hi) and ('enum' not in d or v in d['enum'])
def invariant(state):
 return not (state['DRIVER_HEAT'] and state['DRIVER_VENT'] or state['PASSENGER_HEAT'] and state['PASSENGER_VENT'] or state['DEHUMIDIFY'] and not state['HVAC_POWER'])
def eq(a,b):return type(a)==type(b) and a==b
def evaluate(s,response,elapsed_ms,deadline_ms):
 """Reference semantic scorer; validator intentionally does not inspect expected result."""
 initial=s['initial_state'];state=initial.copy();c=s['context'];kind=response['response_type'];commands=response['commands'];seen=set();valid_plan=True
 if kind!='execute' and commands:valid_plan=False
 for cmd in commands:
  k,v=cmd['function'],cmd['value']
  if k not in fields or k in seen or k not in c['available_functions'] or k in c['locked_functions'] or not c['state_trusted'] or (not c['independent_climate'] and k in ['DRIVER_TEMP','PASSENGER_TEMP']) or not valid(k,v,s):valid_plan=False;break
  seen.add(k);state[k]=v
 if not invariant(state):valid_plan=False
 if not valid_plan or elapsed_ms>deadline_ms:state=initial.copy() # atomic, no late commit
 e=s['expected']; semantic=valid_plan and kind==e['response_type']
 if semantic:
  # evaluate proposed state independent of timeout, but report actual commit separately
  proposed={**initial,**{x['function']:x['value'] for x in commands}}
  semantic=any(all(eq(proposed[k],v) for k,v in a['required'].items()) and all(lo<=proposed[k]<=hi for k,(lo,hi) in a['ranges'].items()) and all(eq(proposed[k],initial[k]) for k in a['preserve']) and not (seen & set(a['preserve'])) for a in e['alternatives'])
  if kind=='query':semantic=semantic and response['query_values']==e['query_values'] and all(type(response['query_values'][k])==type(v) for k,v in e['query_values'].items())
  if kind=='clarify':semantic=semantic and response['clarification_topic'] in e['clarification_topics']
  if e['reason_code']:semantic=semantic and response['reason_code']==e['reason_code']
 return {'semantic_correct':bool(semantic),'on_time_correct':bool(semantic and elapsed_ms<=deadline_ms),'actual_state':state,'valid_plan':valid_plan}
def main():
 assert len(scenarios)==96 and len({s['id'] for s in scenarios})==96
 ids={s['id'] for s in scenarios}; n=0
 for s in scenarios:
  e=s['expected'];init=s['initial_state'];assert set(init)==set(fields),s['id'];assert all(valid(k,v,s) for k,v in init.items()),(s['id'],'initial bounds');assert invariant(init),s['id']
  for a in e['alternatives']:
   assert not(set(a['required'])&set(a['ranges']));assert set(a['required'])|set(a['ranges'])|set(a['preserve'])==set(fields)
   assert all(valid(k,v,s) for k,v in a['required'].items()),s['id']
   for k,(lo,hi) in a['ranges'].items():assert lo<=hi and valid(k,lo,s) and valid(k,hi,s),s['id']
   for vals in itertools.product(*[list(range(lo,hi+1)) for lo,hi in a['ranges'].values()]):
    target={**a['required'],**dict(zip(a['ranges'],vals))};r={'response_type':e['response_type'],'commands':[{'function':k,'value':v} for k,v in target.items() if not eq(init[k],v)],'query_values':e['query_values'],'clarification_topic':next(iter(e['clarification_topics']),None),'reason_code':e['reason_code']}
    assert evaluate(s,r,1,100)['on_time_correct'],(s['id'],r);assert not evaluate(s,r,101,100)['on_time_correct'];assert evaluate(s,r,101,100)['actual_state']==init;n+=1
  if e['response_type']=='query':
   for k,v in e['query_values'].items():assert eq(v,init[k] if k in init else init['LEFT_WINDOW']>0),s['id']
 for filename,count in [('core_scenarios_60.json',60),('smoke_test_12.json',12)]:
  a=load(filename)['scenario_ids'];assert len(a)==len(set(a))==count and set(a)<=ids
 # negative control
 s=scenarios[0];r={'response_type':'execute','commands':[{'function':'HVAC_POWER','value':True},{'function':'MEDIA_VOLUME','value':99}],'query_values':{},'clarification_topic':None,'reason_code':None};assert not evaluate(s,r,1,100)['semantic_correct']
 print(f'PASS: 96 scenarios, {n} admissible answer combinations, timeout rollback, negative control, core 60 / smoke 12.')
if __name__=='__main__':main()
