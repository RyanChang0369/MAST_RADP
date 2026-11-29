"""Step 13 - T3 fixed demo: Template Method enforcing execute -> validate -> decide.

Holds the baseline conditions constant: the same simulated addition (2 + 3),
EXPECTED_RESULT, seeded artifacts, MAX_CALLS and MAX_SECONDS as
t3_verification_baseline.py. Only the workflow structure changes.
Deterministic demonstration, not evidence of spontaneous model behaviour. No API calls.
"""
import ast
import json
import sys
import time
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path

DEMOS = Path(__file__).resolve().parent
if str(DEMOS) not in sys.path:
    sys.path.insert(0, str(DEMOS))
import t3_verification_baseline as baseline  # noqa: E402

EXPECTED_RESULT = baseline.EXPECTED_RESULT
MAX_CALLS = baseline.MAX_CALLS
MAX_SECONDS = baseline.MAX_SECONDS


class ValidationResult:
    def __init__(self, passed, checks, reason):
        self.passed, self.checks, self.reason = passed, checks, reason


class VerifiedWorkflow(ABC):
    """Template Method: the base class owns the required order of steps.

    Subclasses supply execute() and validate(); they must not override run().
    Python cannot enforce that, so the regression tests check it.
    """
    tool_name = "workflow"

    def run(self, scenario):
        self.started = time.perf_counter()
        self.events, self.calls = [], 0
        artifact, validation = None, None

        if self.calls >= MAX_CALLS:
            return self._finish(scenario, artifact, False, "call_cap_reached", validation)
        if time.perf_counter() - self.started >= MAX_SECONDS:
            return self._finish(scenario, artifact, False, "time_cap_reached", validation)

        # Step 1: execute
        self.calls += 1
        artifact = self.execute()
        self._log("execution", "Running", output=artifact)

        # Step 2: validate (always runs; an exception becomes a failed validation)
        try:
            validation = self.validate(artifact)
        except Exception as exc:  # noqa: BLE001 - any validator error must block acceptance
            validation = ValidationResult(False, [], f"validation_error: {type(exc).__name__}")
        self._log("validation", "Validating", output={"passed": validation.passed,
                                                      "checks": validation.checks,
                                                      "reason": validation.reason})

        # Step 3: decide (acceptance depends only on the validation result)
        accepted = validation.passed
        reason = "accepted_after_verification" if accepted else "rejected_" + validation.reason
        self._log("decision", "Completed" if accepted else "Rejected", output=artifact, termination_reason=reason)
        return self._finish(scenario, artifact, accepted, reason, validation)

    @abstractmethod
    def execute(self):
        """Produce the artifact."""

    @abstractmethod
    def validate(self, artifact):
        """Task-specific check; return a ValidationResult."""

    @abstractmethod
    def is_correct(self, artifact):
        """Independent measurement for the experiment; does not drive the decision."""

    def _log(self, event, state, output=None, termination_reason=None):
        self.events.append({
            "sequence": len(self.events) + 1, "event": event, "state": state,
            "tool_name": self.tool_name if event == "execution" else None,
            "normalized_arguments": json.dumps(self.arguments, sort_keys=True) if event == "execution" else None,
            "output": output, "error": None,
            "elapsed_seconds": time.perf_counter() - self.started,
            "termination_reason": termination_reason,
        })

    def _finish(self, scenario, artifact, accepted, reason, validation):
        correct = artifact is not None and self.is_correct(artifact)
        return {
            "scenario": scenario, "version": "fixed", "workflow": type(self).__name__,
            "max_calls": MAX_CALLS, "max_seconds": MAX_SECONDS, "tool_calls": self.calls,
            "artifact": artifact, "accepted": accepted, "artifact_correct": correct,
            "incorrect_artifact_accepted": accepted and not correct,
            "correct_artifact_rejected": (not accepted) and correct,
            "validation_events": sum(e["event"] == "validation" for e in self.events),
            "checks_performed": validation.checks if validation else [],
            "termination_reason": reason,
            "elapsed_seconds": time.perf_counter() - self.started, "events": self.events,
        }


class AdditionWorkflow(VerifiedWorkflow):
    """Same task as the baseline: add 2 and 3. produced_result seeds the fixture."""
    tool_name = "simulated_addition"

    def __init__(self, produced_result):
        self.produced_result = produced_result
        self.arguments = {"a": 2, "b": 3}

    def execute(self):
        return {"result": self.produced_result}

    def validate(self, artifact):
        checks = ["result_is_integer", "result_matches_independent_recomputation"]
        value = artifact.get("result")
        if not isinstance(value, int):
            return ValidationResult(False, checks, "validation_failed: result is not an integer")
        expected = self.arguments["a"] + self.arguments["b"]
        if value != expected:
            return ValidationResult(False, checks, f"validation_failed: expected {expected}, got {value}")
        return ValidationResult(True, checks, "passed")

    def is_correct(self, artifact):
        return artifact.get("result") == EXPECTED_RESULT


class BrokenValidatorAdditionWorkflow(AdditionWorkflow):
    """Edge case: the checker itself raises an exception."""

    def validate(self, artifact):
        raise RuntimeError("checker unavailable")


class SortWorkflow(VerifiedWorkflow):
    """A second workflow variant that reuses the same required sequence."""
    tool_name = "simulated_sort"

    def __init__(self, produced_list):
        self.produced_list = produced_list
        self.arguments = {"values": [3, 1, 2]}

    def execute(self):
        return {"result": list(self.produced_list)}

    def validate(self, artifact):
        checks = ["same_elements_as_input", "ascending_order"]
        value = artifact.get("result")
        if sorted(value) != sorted(self.arguments["values"]):
            return ValidationResult(False, checks, "validation_failed: elements differ from the input")
        if value != sorted(value):
            return ValidationResult(False, checks, "validation_failed: not in ascending order")
        return ValidationResult(True, checks, "passed")

    def is_correct(self, artifact):
        return artifact.get("result") == sorted(self.arguments["values"])


def code_size(path):
    source = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = [l for l in source.splitlines() if l.strip() and not l.strip().startswith("#")]
    return {"non_blank_lines": len(lines), "classes": sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree))}


def run_all():
    baseline_runs = [
        baseline.run_baseline("incorrect_artifact", produced_result=6),
        baseline.run_baseline("correct_artifact", produced_result=5),
        # The baseline has no validator, so a broken checker changes nothing: it accepts.
        dict(baseline.run_baseline("validator_error", produced_result=5), scenario="validator_error"),
    ]
    fixed_runs = [
        AdditionWorkflow(6).run("incorrect_artifact"),
        AdditionWorkflow(5).run("correct_artifact"),
        BrokenValidatorAdditionWorkflow(5).run("validator_error"),
        SortWorkflow([1, 3, 2]).run("sort_incorrect_artifact"),
        SortWorkflow([1, 2, 3]).run("sort_correct_artifact"),
    ]
    comparison = []
    for b, f in zip(baseline_runs, fixed_runs):
        comparison.append({
            "target": "T3", "scenario": b["scenario"],
            "baseline_accepted": b["accepted"], "fixed_accepted": f["accepted"],
            "artifact_correct": f["artifact_correct"],
            "baseline_incorrect_accepted": b["incorrect_artifact_accepted"],
            "fixed_incorrect_accepted": f["incorrect_artifact_accepted"],
            "baseline_validation_events": b["validation_events"],
            "fixed_validation_events": f["validation_events"],
            "fixed_termination_reason": f["termination_reason"],
        })
    for f in fixed_runs[3:]:
        comparison.append({
            "target": "T3", "scenario": f["scenario"] + " (fixed only, second workflow variant)",
            "baseline_accepted": None, "fixed_accepted": f["accepted"], "artifact_correct": f["artifact_correct"],
            "baseline_incorrect_accepted": None, "fixed_incorrect_accepted": f["incorrect_artifact_accepted"],
            "baseline_validation_events": None, "fixed_validation_events": f["validation_events"],
            "fixed_termination_reason": f["termination_reason"],
        })
    return {
        "target": "T3 Missing or incomplete verification",
        "pattern": "Template Method (VerifiedWorkflow.run: execute -> validate -> decide; "
                   "AdditionWorkflow and SortWorkflow supply the steps)",
        "conditions_held_constant": {"max_calls": MAX_CALLS, "max_seconds": MAX_SECONDS,
                                     "task": "2 + 3", "expected_result": EXPECTED_RESULT},
        "baseline": baseline_runs, "fixed": fixed_runs, "comparison": comparison,
        "tradeoffs": {
            "code_size_baseline": code_size(Path(baseline.__file__)),
            "code_size_fixed": code_size(Path(__file__)),
            "extra_steps_per_run": "One validation step per run; no extra tool calls.",
            "cost_of_safety": "validator_error: a correct artifact is rejected because the checker failed "
                              "(safe failure instead of unchecked acceptance).",
            "not_addressed": "A validator that is itself wrong or incomplete; tasks without an independent check.",
        },
    }


def check_expected(result):
    fixed = {r["scenario"]: r for r in result["fixed"]}
    base = {r["scenario"]: r for r in result["baseline"]}
    assert base["incorrect_artifact"]["incorrect_artifact_accepted"]
    assert not fixed["incorrect_artifact"]["accepted"] and fixed["incorrect_artifact"]["validation_events"] == 1
    assert fixed["correct_artifact"]["accepted"] and fixed["correct_artifact"]["validation_events"] == 1
    assert not fixed["validator_error"]["accepted"]
    assert fixed["validator_error"]["termination_reason"].startswith("rejected_validation_error")
    assert not fixed["sort_incorrect_artifact"]["accepted"] and fixed["sort_correct_artifact"]["accepted"]
    for run in result["fixed"]:
        order = [e["event"] for e in run["events"]]
        assert order == ["execution", "validation", "decision"], order


def main():
    result = run_all()
    check_expected(result)
    folder = DEMOS / "results"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"t3_fixed_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.json"
    path.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    for row in result["comparison"]:
        print(f"{row['scenario']}: baseline_accepted={row['baseline_accepted']} | "
              f"fixed_accepted={row['fixed_accepted']} ({row['fixed_termination_reason']})")
    print(f"\nLogs saved to: {path}")
    return path


if __name__ == "__main__":
    main()
