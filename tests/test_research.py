import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from experiment import research as r
from analysis import research_report as a


class ResearchTests(unittest.TestCase):
    def setUp(self):
        self.scenarios=[{'id':'AI%02d'%i} for i in range(1,97)]
        self.fixed={'smoke':['AI%02d'%i for i in range(1,13)],
                    'core':['AI%02d'%i for i in range(1,61)]}

    def test_fixed_selection(self):
        self.assertEqual(r.select_ids('smoke',self.scenarios,self.fixed,1),self.fixed['smoke'])
        self.assertEqual(r.select_ids('core',self.scenarios,self.fixed,2),self.fixed['core'])
        self.assertEqual(len(r.select_ids('full',self.scenarios,self.fixed,3)),96)
        self.assertEqual(r.select_ids('offline',self.scenarios,self.fixed,1),list(r.OFFLINE_IDS))

    def test_actual_frozen_lists(self):
        from dataset import validate_dataset as ref
        fixed={k:ref.load(name)['scenario_ids'] for k,name in
               [('smoke','smoke_test_12.json'),('core','core_scenarios_60.json')]}
        for kind,n in [('smoke',12),('core',60)]:
            ids=r.select_ids(kind,ref.scenarios,fixed,20261201)
            self.assertEqual(ids,fixed[kind]);self.assertEqual(len(ids),n)
        self.assertEqual(len(r.select_ids('full',ref.scenarios,fixed,20261201)),96)

    def test_invalid_fixed_rejected(self):
        with self.assertRaises(ValueError):r.select_ids('smoke',self.scenarios,{'smoke':['AI01']*12},1)

    def test_matrix_and_call_count(self):
        ids=self.fixed['core']; rows=r.build_conditions(ids,3,20261201)
        self.assertEqual(len(rows),30)
        self.assertEqual(sum(len(x['scenario_ids']) for x in rows),1440)
        self.assertEqual(r.max_cloud(rows),1080)
        for rep in (1,2,3):
            block=[x for x in rows if x['repeat']==rep and x['architecture']!='baseline']
            self.assertTrue(all(x['scenario_ids']==block[0]['scenario_ids'] for x in block))
        self.assertEqual(rows,r.build_conditions(ids,3,20261201))

    def test_offline_check(self):
        def fake(args):return {'ok':args[2]=='route' and args[3]=='show','text':''}
        with patch.object(r,'command',side_effect=fake),patch.dict('os.environ',{},clear=True):
            self.assertTrue(r.offline_evidence()['offline_verified'])
        with patch.object(r,'command',return_value={'ok':True,'text':'default via router'}):
            self.assertFalse(r.offline_evidence()['offline_verified'])

    def test_fingerprint(self):
        p={'config':{'x':1},'runs':[]};p['fingerprint']=r.fingerprint(p)
        self.assertEqual(p['fingerprint'],r.fingerprint(p))
        p['config']['x']=2;self.assertNotEqual(p['fingerprint'],r.fingerprint(p))

    def test_missing_usage_is_not_zero(self):
        req=[{'scenario':'AI01','latency_ms':5,'deadline_ms':10,'semantic_correct':False,
              'on_time_correct':False,'cloud_called':True,'error':'transport_or_timeout'}]
        call=[{'scenario':'AI01','provider':'cloud','stage':'direct','error':'transport_or_timeout'}]
        x=a.ai_metrics(req,call,'cloud')
        self.assertEqual(x['correct_pct'],0);self.assertEqual(x['cloud_usage_missing'],1)
        self.assertIsNone(x['cloud_tokens_reported']);self.assertEqual(x['network_or_timeout_count'],1)
        self.assertEqual(x['failure_latency_mean_ms'],5)

    def test_observable_json_and_availability(self):
        q=[{'scenario':'AI01','latency_ms':5,'deadline_ms':10,'semantic_correct':True,
            'on_time_correct':True,'response':{},'cloud_called':False}]
        calls=[{'scenario':'AI01','provider':'local','stage':'direct','raw_content':'{}'},
               {'scenario':'AI01','provider':'local','stage':'direct','error':'invalid_json'},
               {'scenario':'AI01','provider':'local','stage':'direct','error':'transport_or_timeout'}]
        x=a.ai_metrics(q,calls,'local')
        self.assertEqual(x['json_observed_calls'],2);self.assertEqual(x['json_valid_pct'],50)
        self.assertEqual(x['availability_pct'],100)

    def test_compare_rejects_mock(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);on=root/'on';off=root/'off';on.mkdir();off.mkdir()
            r.save(on/'plan.json',{'network':'online','mock':True})
            r.save(off/'plan.json',{'network':'offline','mock':True})
            with self.assertRaises(ValueError):a.compare_offline(off,on)

    def test_baseline_not_accuracy_zero(self):
        x=a.ai_metrics([],[],'baseline'); self.assertIsNone(x['correct_pct']);self.assertIsNone(x['latency_mean_ms'])

    def test_known_warning_consent(self):
        from service import codex_cli
        c={'codex_research_allow_known_warning':True,'codex_cli_version':'codex-cli 0.173.0','pilot_confirmed':True}
        self.assertTrue(codex_cli._allow_known_warning(c))
        self.assertFalse(codex_cli._allow_known_warning(dict(c,codex_cli_version='codex-cli other')))
        self.assertFalse(codex_cli._allow_known_warning(dict(c,codex_research_allow_known_warning=False)))
        self.assertFalse(codex_cli._allow_known_warning({'pilot_confirmed':True,'codex_pilot_allow_nonfatal':True}))

    def test_aggregate_sd_and_na(self):
        x=a.aggregate([{'architecture':'local','load':'low','repeat':1,'correct_pct':80,'mock':False},
                       {'architecture':'local','load':'low','repeat':2,'correct_pct':100,'mock':False}])[0]
        self.assertEqual(x['correct_pct'],90);self.assertEqual(x['correct_pct_n'],2)
        self.assertAlmostEqual(x['correct_pct_sd'],14.1421356)
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'a.txt';a.table(p,'Title',[{'architecture':'baseline'}],[('architecture','Arch'),('x','X')],'meta')
            self.assertIn('NA',p.read_text())

    def test_report_no_completed_conditions(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);r.save(root/'plan.json',{'runs':[],'mock':True,'dataset':'smoke','network':'online','config':{},'environment':{},'selected':[]})
            self.assertEqual(a.report(root,quiet=True),[])
            self.assertIn('MOCK', (root/'report/01_ai_accuracy.txt').read_text())
            self.assertTrue((root/'report/condition_metrics.csv').exists())

if __name__=='__main__': unittest.main()
