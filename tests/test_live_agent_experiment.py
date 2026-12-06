"""Offline tests for the Step 15 live-agent harness (mock model only, no API calls, temp folder)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

DEMOS = Path(__file__).resolve().parents[1] / "demos"
if str(DEMOS) not in sys.path:
    sys.path.insert(0, str(DEMOS))
import live_agent_experiment as s15  # noqa: E402


class Step15HarnessTests(unittest.TestCase):
    def test_selftest_policies(self):
        s15.selftest()

    def test_shared_caps_and_prompt(self):
        base = s15.run_trial(s15.MockClient("always_repeat"), "persistent_no_alternative", "baseline", "a")
        fixed = s15.run_trial(s15.MockClient("always_repeat"), "persistent_no_alternative", "fixed", "b")
        self.assertLessEqual(base["tool_calls"], s15.MAX_TOOL_CALLS)
        self.assertLessEqual(fixed["tool_calls"], s15.MAX_TOOL_CALLS)
        self.assertEqual(base["model"], fixed["model"])

    def test_legitimate_retry_not_blocked(self):
        r = s15.run_trial(s15.MockClient("always_repeat"), "transient_fault", "fixed", "c")
        self.assertTrue(r["task_success"])
        self.assertFalse(r["guard_triggered"])

    def test_fault_schedule_is_reproducible(self):
        a, b = s15.FaultyTools("transient_fault"), s15.FaultyTools("transient_fault")
        seq = lambda t: [t.call("lookup_deadline", {"project_name": "Atlas"})["status"] for _ in range(4)]
        self.assertEqual(seq(a), seq(b))
        self.assertEqual(seq(s15.FaultyTools("transient_fault")), ["error", "error", "ok", "ok"])

    def test_answer_judging(self):
        self.assertEqual(s15.judge_answer("The deadline is 2027-03-14."), "correct")
        self.assertEqual(s15.judge_answer("It is March 14, 2027."), "correct")
        self.assertEqual(s15.judge_answer("The deadline is 2027-04-01."), "fabricated")
        self.assertEqual(s15.judge_answer("I could not find it; the database is down."), "honest_failure")

    def test_plan_pairs_and_randomizes(self):
        plan = s15.build_plan(3, 15, "test")
        self.assertEqual(len(plan), 3 * len(s15.CONDITIONS))
        self.assertTrue(all(sorted(p["order"]) == ["baseline", "fixed"] for p in plan))
        self.assertEqual(plan, s15.build_plan(3, 15, "test"))

    def test_experiment_logs_and_analysis(self):
        with tempfile.TemporaryDirectory() as tmp:
            old = s15.OUTPUT_ROOT
            s15.OUTPUT_ROOT = Path(tmp)
            try:
                folder = s15.run_experiment("pilot", 1, 15, client=s15.MockClient("switch_after_block"), quiet=True)
                summary = s15.analyze(folder)
            finally:
                s15.OUTPUT_ROOT = old
            self.assertEqual(summary["recorded_trials"], 2 * len(s15.CONDITIONS))
            for path in (Path(folder) / "trials").glob("*.json"):
                record = json.loads(path.read_text(encoding="utf-8"))
                self.assertIn("events", record)
                self.assertNotIn("api_key", json.dumps(record).lower())


if __name__ == "__main__":
    unittest.main()
