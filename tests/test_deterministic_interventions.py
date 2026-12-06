"""Step 13 regression tests for the pattern-based fixed demos (no files written, no API calls)."""
import inspect
import sys
import unittest
from pathlib import Path

DEMOS = Path(__file__).resolve().parents[1] / "demos"
if str(DEMOS) not in sys.path:
    sys.path.insert(0, str(DEMOS))

import repetition_guarded as t1  # noqa: E402
import termination_state_controller as t2  # noqa: E402
import verification_template_method as t3  # noqa: E402


class T1RepetitionFixedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = t1.run_all()
        cls.fixed = {r["scenario"]: r for r in cls.result["fixed"]}

    def test_expected_outcomes(self):
        t1.check_expected(self.result)

    def test_conditions_match_baseline(self):
        self.assertEqual(t1.MAX_CALLS, t1.baseline.MAX_CALLS)
        self.assertEqual(t1.MAX_SECONDS, t1.baseline.MAX_SECONDS)

    def test_normal_and_transient_success_preserved(self):
        self.assertTrue(self.fixed["normal"]["task_success"])
        self.assertTrue(self.fixed["transient_fault"]["task_success"])

    def test_persistent_fault_contained_without_cap(self):
        run = self.fixed["persistent_fault"]
        self.assertEqual(run["tool_calls"], 3)
        self.assertNotIn(run["termination_reason"], ("call_cap_reached", "time_cap_reached"))

    def test_legitimate_repeats_with_progress_not_blocked(self):
        run = self.fixed["legitimate_repeats_with_progress"]
        self.assertTrue(run["task_success"])
        self.assertNotIn("Recovering", run["states_visited"])

    def test_chain_of_responsibility_structure(self):
        chain, names = t1.build_guard_chain(), []
        while chain is not None:
            self.assertIsInstance(chain, t1.Handler)
            names.append(type(chain).__name__)
            chain = chain._next
        self.assertEqual(names, ["TerminalStateGuard", "BudgetGuard", "RepetitionGuard", "ToolExecutor"])

    def test_terminal_states_reject_work(self):
        context = t1.RepetitionContext(t1.SCENARIOS[0][1])
        for state in (t1.Completed(), t1.Failed()):
            context.state = state
            with self.assertRaises(RuntimeError):
                state.step(context)
            decision = context.chain.handle(context.primary_request(), context)
            self.assertFalse(decision.allowed)


class T2TerminationFixedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = t2.run_all()

    def test_expected_outcomes(self):
        t2.check_expected(self.result)

    def test_no_false_completion_and_no_extra_work(self):
        for run in self.result["fixed"]:
            self.assertFalse(run["false_completed"], run["scenario"])
            self.assertEqual(run["steps_after_completion"], 0, run["scenario"])

    def test_stale_flag_ignored(self):
        run = next(r for r in self.result["fixed"] if r["scenario"] == "stale_flag")
        self.assertEqual(run["tool_calls"], 3)
        self.assertEqual(run["events"][0]["event"], "stale_flag_ignored")

    def test_state_classes_control_behaviour(self):
        for cls in (t2.Running, t2.Recovering, t2.Completed, t2.Failed):
            self.assertTrue(issubclass(cls, t2.LifecycleState))
            self.assertIn("step", cls.__dict__)


class T3VerificationFixedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = t3.run_all()

    def test_expected_outcomes(self):
        t3.check_expected(self.result)

    def test_incorrect_artifacts_never_accepted(self):
        for run in self.result["fixed"]:
            self.assertFalse(run["incorrect_artifact_accepted"], run["scenario"])

    def test_template_method_not_overridden(self):
        for cls in (t3.AdditionWorkflow, t3.BrokenValidatorAdditionWorkflow, t3.SortWorkflow):
            self.assertNotIn("run", cls.__dict__, cls.__name__)
            self.assertIs(cls.run, t3.VerifiedWorkflow.run)

    def test_abstract_steps_required(self):
        self.assertTrue(inspect.isabstract(t3.VerifiedWorkflow))


if __name__ == "__main__":
    unittest.main()
