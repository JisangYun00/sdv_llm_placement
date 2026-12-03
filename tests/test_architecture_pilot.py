import unittest
from argparse import Namespace
from experiment.architecture_pilot import conditions, cloud_max, limits, config_for

class ArchitecturePilotTests(unittest.TestCase):
    def test_matrix(self):
        rows = conditions()
        self.assertEqual(len(rows), 11)
        self.assertEqual(len(set(rows)), 11)
        self.assertEqual(cloud_max(rows), 7)
        self.assertEqual(rows[-1], ('selective','high',True))
    def test_one_load(self):
        self.assertEqual(len(conditions(('low',), False)), 5)
    def test_budget(self):
        self.assertEqual(limits()['rpd'], 20)
        self.assertEqual(limits()['tpd'], 400000)
    def test_config_is_diagnostic(self):
        args=Namespace(model=None,timeout=45,local_budget_ms=5000,daily_calls=20,daily_tokens=400000,reserve_tokens=20000)
        base={'pilot_confirmed':True}
        c=config_for(base,args,False)
        self.assertFalse(c['pilot_confirmed'])
        self.assertTrue(base['pilot_confirmed'])
        self.assertEqual(c['background_rate']['low'],0)
        self.assertEqual(len(c['architectures']),5)
        self.assertFalse(config_for(base,args,True)['codex_cli_confirmed'])
