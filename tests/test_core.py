import json
import unittest

from core import metrics
from core.command import validate
from core.plan import runs
from core.prompt import messages
from dataset import validate_dataset as ref
from experiment.config import load, verify_dataset

BY_ID = {s["id"]: s for s in ref.scenarios}
EXECUTE = {
    "response_type": "execute",
    "commands": [],
    "query_values": {},
    "clarification_topic": None,
    "reason_code": None,
}


class DatasetTests(unittest.TestCase):
    def test_dataset_is_the_frozen_v1(self):
        verify_dataset()

    def test_reference_evaluator_self_test(self):
        ref.main()


class PromptTests(unittest.TestCase):
    def test_answer_never_reaches_a_model(self):
        for s in ref.scenarios:
            for stage in ("direct", "fusion"):
                user = json.loads(messages(s, stage, evidence={})[1]["content"])
                self.assertEqual(set(user["scenario"]), {"request", "initial_state", "context"})

    def test_system_prefix_is_identical_for_every_request(self):
        self.assertEqual(len({messages(s, "direct")[0]["content"] for s in ref.scenarios}), 1)


class CommandTests(unittest.TestCase):
    def test_valid_command_returns_new_state(self):
        s = BY_ID["AI21"]  # "평소 좋아하는 온도로 맞춰줘": 27 -> 23
        state = validate(s, {**EXECUTE, "commands": [{"function": "HVAC_TEMP", "value": 23}]})
        self.assertEqual(state["HVAC_TEMP"], 23)
        self.assertEqual(s["initial_state"]["HVAC_TEMP"], 27)

    def test_one_invalid_command_rejects_all(self):
        s = BY_ID["AI01"]
        bad = {
            **EXECUTE,
            "commands": [
                {"function": "HVAC_POWER", "value": True},
                {"function": "DRIVER_HEAT", "value": 10},
            ],
        }
        with self.assertRaises(ValueError):
            validate(s, bad)
        self.assertFalse(s["initial_state"]["HVAC_POWER"])

    def test_commands_outside_execute_are_malformed(self):
        with self.assertRaises(ValueError):
            validate(
                BY_ID["AI01"],
                {
                    **EXECUTE,
                    "response_type": "no_change",
                    "commands": [{"function": "HVAC_POWER", "value": True}],
                },
            )


class PlanTests(unittest.TestCase):
    def setUp(self):
        self.c = load("configs/experiment.json")

    def test_required_matrix_is_four_architectures_by_two_loads(self):
        selected, planned = runs(self.c, ref.scenarios)
        self.assertEqual(len(planned), 8)
        self.assertEqual(len(selected), 60)
        self.assertEqual(len({c["category"] for c in ref.scenarios if c["id"] in selected}), 16)

    def test_baseline_sends_no_requests_and_others_share_one_order(self):
        _, planned = runs({**self.c, "repeats": 2}, ref.scenarios)
        for repeat in (1, 2):
            block = [r for r in planned if r["repeat"] == repeat]
            self.assertTrue(
                all(not r["scenario_ids"] for r in block if r["architecture"] == "baseline")
            )
            self.assertEqual(
                len({tuple(r["scenario_ids"]) for r in block if r["architecture"] != "baseline"}), 1
            )

    def test_same_seed_same_plan(self):
        self.assertEqual(runs(self.c, ref.scenarios), runs(self.c, ref.scenarios))


class MetricsTests(unittest.TestCase):
    def test_skipped_and_missing_cycles_are_deadline_misses(self):
        cycles = [
            {
                "skipped": False,
                "deadline_miss": False,
                "response_ms": 2,
                "execution_ms": 1,
                "jitter_ms": 1,
            },
            {"skipped": True, "deadline_miss": True},
        ]
        out = metrics.vehicle(cycles, scheduled=4)
        self.assertEqual(out["deadline_miss_pct"], 75)
        self.assertEqual(out["response_p99_ms"], 2)

    def test_baseline_delta_matches_load_and_repeat(self):
        rows = [
            {
                "architecture": a,
                "load": "low",
                "repeat": 1,
                "response_p99_ms": p,
                "deadline_miss_pct": 0,
            }
            for a, p in (("baseline", 2.0), ("local", 5.0))
        ]
        metrics.add_baseline_deltas(rows)
        self.assertEqual(rows[1]["response_p99_ms_vs_baseline"], 3.0)

    def test_tegrastats_line(self):
        r = metrics.parse_tegra(
            "RAM 1200/8000MB GR3D_FREQ 90%@[612] cpu@45.2C VDD_IN 9500mW/9400mW"
        )
        self.assertEqual((r["gpu_pct"], r["ram_used_mb"], r["board_power_mw"]), (90, 1200, 9500))
        self.assertEqual(r["temperatures_c"]["cpu"], 45.2)

    def test_tegrastats_line_from_the_agx_orin(self):
        # Recorded on the project Jetson 2026-12-02: no power rails, -256C for sensors that are off.
        raw = (
            "RAM 2295/62782MB (lfb 14757x4MB) SWAP 0/31391MB (cached 0MB) CPU [5%@729,0%@729] "
            "EMC_FREQ 0% GR3D_FREQ 0% CV0@-256C CPU@46.562C Tboard@36C GPU@-256C tj@46.562C"
        )
        r = metrics.parse_tegra(raw)
        self.assertEqual((r["gpu_pct"], r["ram_used_mb"]), (0, 2295))
        self.assertNotIn("board_power_mw", r)
        self.assertEqual(set(r["temperatures_c"]), {"CPU", "Tboard", "tj"})


if __name__ == "__main__":
    unittest.main()
