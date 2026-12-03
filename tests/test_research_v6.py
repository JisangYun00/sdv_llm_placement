import unittest
import time
import tempfile
from pathlib import Path
from unittest.mock import patch
from service.manager import handle,new_route
from service.backends import oracle
from dataset import validate_dataset as ref
from analysis.research_detail import detail,active_metrics
from analysis.research_report import dump

S=next(s for s in ref.scenarios if s['id']=='AI01')
GOOD=oracle(S)
BAD={**GOOD,'commands':[{'function':'HVAC_POWER','value':True},{'function':'HVAC_POWER','value':True}]}
OTHER={**GOOD,'response_type':'clarify','commands':[],'clarification_topic':'desired_action'}
class Fake:
    def __init__(self,a,b):self.a=a;self.b=b;self.calls=[]
    def call(self,p,*args):self.calls.append(p);return self.a if p=='local' else self.b
class V6Tests(unittest.TestCase):
    def run_route(self,a,b,arch,**config):
        m=Fake(a,b);r=new_route();c=dict(selective_local_budget_ms=5000,parallel_policy='validated_cloud_priority',selective_policy='validated',routing_trace=True,**config)
        result=handle(m,S,arch,time.monotonic_ns()+int(14e9),c,r);return result,r,m.calls
    def test_selective_policy_fallback(self):
        a,r,c=self.run_route(BAD,GOOD,'selective');self.assertEqual(a,GOOD);self.assertEqual(c,['local','cloud']);self.assertTrue(r['cloud_called']);self.assertEqual(r['routing_reason'],'local_policy_invalid')
    def test_selective_valid_not_oracle(self):
        a,r,c=self.run_route(OTHER,GOOD,'selective');self.assertEqual(a,OTHER);self.assertEqual(c,['local']);self.assertEqual(r['routing_decision'],'local')
    def test_parallel_valid_cloud(self):
        a,r,c=self.run_route(OTHER,GOOD,'parallel');self.assertEqual(a,GOOD);self.assertEqual(r['routing_reason'],'both_valid_disagree_cloud_priority')
    def test_parallel_local_invalid(self):
        a,r,c=self.run_route(BAD,GOOD,'parallel');self.assertEqual(a,GOOD);self.assertEqual(r['routing_reason'],'local_policy_invalid')
    def test_empty_active(self):
        with tempfile.TemporaryDirectory() as t:self.assertIsNone(active_metrics(Path(t),[])['cpu'])
    def test_empty_detail(self):
        with tempfile.TemporaryDirectory() as t:
            p=Path(t);dump(p/'plan.json',dict(runs=[],mock=True,dataset='smoke',network='online'));detail(p,[]);self.assertTrue((p/'report/20_category_accuracy.txt').exists());self.assertTrue((p/'report/24_repeat_metrics.txt').exists())
