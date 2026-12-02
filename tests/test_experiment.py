import tempfile
import unittest
from pathlib import Path

from analysis.__main__ import by_condition, summarize
from experiment.__main__ import mock
from experiment.config import live_check, load


class LiveCheckTests(unittest.TestCase):
    def test_template_config_refuses_a_real_run_and_names_the_gaps(self):
        with self.assertRaises(RuntimeError) as cm:
            live_check(load("configs/experiment.json"))
        self.assertIn("local_model", str(cm.exception))
        self.assertIn("cloud_limits.rpm", str(cm.exception))

    def test_only_settings_a_planned_architecture_reads_are_required(self):
        c = {**load("configs/experiment.json"), "architectures": ["baseline"]}
        with self.assertRaises(RuntimeError) as cm:
            live_check(c)
        self.assertNotIn("local_model", str(cm.exception))
        self.assertNotIn("cloud_model", str(cm.exception))
        self.assertIn("vehicle_iterations", str(cm.exception))


class MockPipelineTests(unittest.TestCase):
    """Whole pipeline with oracle answers: plan -> vehicle processes -> requests -> logs -> analysis."""

    @classmethod
    def setUpClass(cls):
        cls.td = tempfile.TemporaryDirectory()
        out = Path(cls.td.name) / "mock"
        mock({**load("configs/experiment.json"), "questions": 16}, out)
        cls.rows = summarize(out)

    @classmethod
    def tearDownClass(cls):
        cls.td.cleanup()

    def test_every_condition_completes(self):
        self.assertEqual(len(self.rows), 10)  # 5 architectures x 2 loads in mock

    def test_baseline_sends_no_requests(self):
        for r in self.rows:
            self.assertEqual(r["requests"], 0 if r["architecture"] == "baseline" else 16)

    def test_oracle_answers_score_as_successes(self):
        self.assertTrue(all(r["success_pct"] == 100 for r in self.rows if r["requests"]))

    def test_cloud_use_matches_the_architecture(self):
        calls = {r["architecture"]: r["cloud_call_pct"] for r in self.rows if r["requests"]}
        self.assertEqual((calls["local"], calls["cloud"], calls["selective"]), (0, 100, 0))

    def test_vehicle_metrics_compare_to_baseline(self):
        self.assertTrue(all(r["response_p99_ms_vs_baseline"] is not None for r in self.rows))
        self.assertTrue(all(r["scheduled_cycles"] > 0 for r in self.rows))

    def test_background_runs_only_under_high_load(self):
        jobs = {r["load"]: r["background_jobs_per_s"] for r in self.rows}
        self.assertEqual(jobs["low"], 0)
        self.assertGreater(jobs["high"], 0)

    def test_condition_table_has_one_row_per_condition(self):
        self.assertEqual(len(by_condition(self.rows)), 10)


if __name__ == "__main__":
    unittest.main()
