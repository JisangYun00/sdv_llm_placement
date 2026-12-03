import unittest
import time
from unittest.mock import patch
from service.intent_risk import risk_reason
from service.manager import handle, new_route
from service.errors import CallError
from dataset import validate_dataset as ref
from service.backends import oracle

S=next(s for s in ref.scenarios if s['id']=='AI01')
GOOD=oracle(S)

class Fake:
    def __init__(self,cloud=GOOD): self.calls=[]; self.cloud=cloud
    def call(self,p,*args):
        self.calls.append(p)
        if p=='cloud' and isinstance(self.cloud,Exception): raise self.cloud
        return GOOD if p=='local' else self.cloud

class V7Tests(unittest.TestCase):
    def route(self, request, policy='risk_aware', cloud=GOOD):
        m=Fake(cloud); r=new_route(); s=dict(S,request=request)
        with patch('service.manager.validate',return_value={}):
            result=handle(m,s,'selective',time.monotonic_ns()+int(14e9),dict(selective_policy=policy,selective_local_budget_ms=5000,routing_trace=True),r)
        return m,r,result
    def test_direct(self):
        m,r,_=self.route('에어컨을 켜 주세요');self.assertEqual(m.calls,['local']);self.assertEqual(r['routing_reason'],'risk_screen_pass')
    def test_conditional(self):
        m,r,_=self.route('문이 열려 있으면 닫아 주세요');self.assertEqual(m.calls,['local','cloud']);self.assertEqual(r['routing_reason'],'conditional_intent')
    def test_v6_retained(self):
        m,r,_=self.route('문이 열려 있으면 닫아 주세요','validated');self.assertEqual(m.calls,['local'])
    def test_subjective(self):
        self.assertEqual(risk_reason('조금 따뜻하게',GOOD),'subjective_or_implicit_intent')
    def test_no_oracle(self):
        with patch('service.manager.validate',return_value={}):
            for expected in ({'x':1},{'x':2}):
                m=Fake();r=new_route();s=dict(S,request='적당하게 설정',expected=expected)
                handle(m,s,'selective',time.monotonic_ns()+int(14e9),dict(selective_policy='risk_aware',selective_local_budget_ms=5000,routing_trace=True),r)
                self.assertEqual(m.calls,['local','cloud'])
    def test_cloud_failure_not_hidden(self):
        with self.assertRaises(CallError): self.route('적당하게 설정',cloud=CallError('timeout'))
    def test_policy_failure(self):
        m=Fake();r=new_route()
        with patch('service.manager.validate',side_effect=ValueError('bad write')):
            handle(m,S,'selective',time.monotonic_ns()+int(14e9),dict(selective_policy='risk_aware',selective_local_budget_ms=5000,routing_trace=True),r)
        self.assertEqual(r['fallback_reason'],'local_policy_invalid');self.assertEqual(m.calls,['local','cloud'])
