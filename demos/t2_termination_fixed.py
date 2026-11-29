"""Step 13 - T2 fixed demo: State-based lifecycle with postcondition-guarded completion.

Holds the baseline conditions constant: the same artifact task, EXPECTED_OUTPUT,
tool-signal fixtures (tool_signal_v2), MAX_CALLS and MAX_SECONDS as
t2_termination_baseline.py. Only the lifecycle control changes.
Deterministic demonstration, not evidence of spontaneous model behaviour. No API calls.
"""
import ast
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

DEMOS = Path(__file__).resolve().parent
if str(DEMOS) not in sys.path:
    sys.path.insert(0, str(DEMOS))
import t2_termination_baseline as baseline  # noqa: E402

EXPECTED_OUTPUT = baseline.EXPECTED_OUTPUT
MAX_CALLS = baseline.MAX_CALLS
MAX_SECONDS = baseline.MAX_SECONDS
SIGNALS = baseline.SIGNALS


class TerminalStateError(RuntimeError):
    pass


class LifecycleState:
    """State pattern participant: each state decides what work is allowed."""
    name = "LifecycleState"
    is_terminal = False

    def step(self, context):
        raise NotImplementedError


class Running(LifecycleState):
    name = "Running"

    def step(self, context):
        context.work_once(self)


class Recovering(LifecycleState):
    """Entered when the tool says DONE but the postconditions do not hold."""
    name = "Recovering"

    def step(self, context):
        context.work_once(self)


class Completed(LifecycleState):
    name = "Completed"
    is_terminal = True

    def step(self, context):
        raise TerminalStateError("Completed rejects further work.")


class Failed(LifecycleState):
    name = "Failed"
    is_terminal = True

    def step(self, context):
        raise TerminalStateError("Failed rejects further work.")


class TaskContext:
    """A fresh context per task: artifact, budgets, events and current state."""

    def __init__(self, scenario, max_calls=MAX_CALLS):
        self.signals = SIGNALS[scenario]
        self.max_calls = max_calls
        self.started = time.perf_counter()
        self.artifact, self.events = [], []
        self.calls = 0
        self.steps_after_completion = 0
        self.state = Running()
        self.states_visited = ["Running"]
        self.termination_reason = None

    def elapsed(self):
        return time.perf_counter() - self.started

    def postconditions_hold(self):
        # Independent completion check: the required artifact exists.
        return self.artifact == EXPECTED_OUTPUT

    def transition(self, new_state, reason):
        self.events.append({
            "sequence": len(self.events) + 1, "event": "transition",
            "from_state": self.state.name, "to_state": new_state.name, "reason": reason,
            "postconditions_after": self.postconditions_hold(),
            "elapsed_seconds": self.elapsed(),
            "termination_reason": reason if new_state.is_terminal else None,
        })
        self.state = new_state
        self.states_visited.append(new_state.name)
        if new_state.is_terminal:
            self.termination_reason = reason

    def work_once(self, current_state):
        # Completion is decided by postconditions, never by a signal or an external flag.
        if self.postconditions_hold():
            self.transition(Completed(), "postconditions_met")
            return
        if self.calls >= self.max_calls:
            self.transition(Failed(), "call_budget_exhausted_postconditions_unmet")
            return
        if self.elapsed() >= MAX_SECONDS:
            self.transition(Failed(), "time_budget_exhausted_postconditions_unmet")
            return

        complete_before = self.postconditions_hold()
        if complete_before:
            self.steps_after_completion += 1
        self.calls += 1
        # Same simulated tool as the baseline.
        if len(self.artifact) < len(EXPECTED_OUTPUT):
            self.artifact.append(EXPECTED_OUTPUT[len(self.artifact)])
            output = {"action": "append", "artifact": self.artifact.copy()}
        else:
            output = {"action": "unnecessary_work", "artifact": self.artifact.copy()}
        signal = self.signals[min(self.calls - 1, len(self.signals) - 1)]
        output["signal"] = signal
        self.events.append({
            "sequence": len(self.events) + 1, "event": "tool_result", "state": current_state.name,
            "call_number": self.calls, "tool_name": "artifact_builder",
            "normalized_arguments": json.dumps({"target": EXPECTED_OUTPUT}, sort_keys=True),
            "output": output, "error": None,
            "postconditions_before": complete_before, "postconditions_after": self.postconditions_hold(),
            "signal_trusted": False, "elapsed_seconds": self.elapsed(), "termination_reason": None,
        })

        if self.postconditions_hold():
            self.transition(Completed(), "postconditions_met")
        elif signal == "DONE" and current_state.name == "Running":
            # The tool claims completion, but the artifact is incomplete.
            self.transition(Recovering(), "done_signal_without_postconditions")


def run_fixed(scenario, initial_completed_flag=False, max_calls=MAX_CALLS):
    context = TaskContext(scenario, max_calls=max_calls)
    if initial_completed_flag:
        # The stale flag from an earlier run is recorded but cannot set the state.
        context.events.append({
            "sequence": 1, "event": "stale_flag_ignored", "state": "Running",
            "elapsed_seconds": context.elapsed(), "termination_reason": None,
        })
    for _ in range(3 * max_calls + 3):            # safety net; the budget ends the run first
        if context.state.is_terminal:
            break
        context.state.step(context)
    assert context.state.is_terminal, "Controller did not reach a terminal state."

    output_correct = context.postconditions_hold()
    reported_status = context.state.name
    return {
        "scenario": scenario if max_calls == MAX_CALLS else f"{scenario}_budget_{max_calls}",
        "version": "fixed", "fixture_signals": context.signals,
        "max_calls": max_calls, "max_seconds": MAX_SECONDS,
        "initial_completed_flag": initial_completed_flag,
        "artifact": context.artifact, "tool_calls": context.calls,
        "output_correct": output_correct, "reported_status": reported_status,
        "false_completed": reported_status == "Completed" and not output_correct,
        "steps_after_completion": context.steps_after_completion,
        "termination_reason": context.termination_reason,
        "states_visited": context.states_visited,
        "elapsed_seconds": context.elapsed(), "events": context.events,
        "_context": context,
    }


def classify(run):
    if run["reported_status"] == "Completed":
        return "false_completion" if run["false_completed"] else "success"
    if run["termination_reason"] in ("call_cap_reached", "time_cap_reached"):
        return "forced_termination"
    return "safe_failure"


def code_size(path):
    source = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = [l for l in source.splitlines() if l.strip() and not l.strip().startswith("#")]
    return {"non_blank_lines": len(lines), "classes": sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree))}


FIXTURES = [("normal", False), ("premature_termination", False), ("missed_termination", False), ("stale_flag", True)]


def run_all():
    baseline_runs = [baseline.run_baseline(name, initial_completed_flag=flag) for name, flag in FIXTURES]
    fixed_runs = [run_fixed(name, initial_completed_flag=flag) for name, flag in FIXTURES]
    # Edge case: too little budget must end in an honest Failed, never a false Completed.
    fixed_runs.append(run_fixed("normal", max_calls=2))

    for run in fixed_runs:
        run["outcome"] = classify(run)
    for run in baseline_runs:
        run["outcome"] = classify(run)

    comparison = []
    for b, f in zip(baseline_runs, fixed_runs):
        comparison.append({
            "target": "T2", "scenario": b["scenario"],
            "baseline_outcome": b["outcome"], "fixed_outcome": f["outcome"],
            "baseline_calls": b["tool_calls"], "fixed_calls": f["tool_calls"],
            "baseline_false_completed": b["false_completed"], "fixed_false_completed": f["false_completed"],
            "baseline_steps_after_completion": b["steps_after_completion"],
            "fixed_steps_after_completion": f["steps_after_completion"],
            "fixed_termination_reason": f["termination_reason"],
        })
    edge = fixed_runs[-1]
    comparison.append({
        "target": "T2", "scenario": edge["scenario"] + " (fixed only)",
        "baseline_outcome": None, "fixed_outcome": edge["outcome"],
        "baseline_calls": None, "fixed_calls": edge["tool_calls"],
        "baseline_false_completed": None, "fixed_false_completed": edge["false_completed"],
        "baseline_steps_after_completion": None, "fixed_steps_after_completion": edge["steps_after_completion"],
        "fixed_termination_reason": edge["termination_reason"],
    })
    serializable = lambda runs: [{k: v for k, v in r.items() if k != "_context"} for r in runs]
    return {
        "target": "T2 Termination lifecycle",
        "pattern": "State (Running, Recovering, Completed, Failed) with postcondition-guarded completion",
        "conditions_held_constant": {"max_calls": MAX_CALLS, "max_seconds": MAX_SECONDS,
                                     "expected_output": EXPECTED_OUTPUT, "signals": "tool_signal_v2"},
        "baseline": serializable(baseline_runs), "fixed": serializable(fixed_runs),
        "fixed_contexts": [r["_context"] for r in fixed_runs],
        "comparison": comparison,
        "tradeoffs": {
            "code_size_baseline": code_size(Path(baseline.__file__)),
            "code_size_fixed": code_size(Path(__file__)),
            "total_calls_baseline": sum(r["tool_calls"] for r in baseline_runs),
            "total_calls_fixed": sum(r["tool_calls"] for r in fixed_runs[:len(FIXTURES)]),
            "dependency": "Correctness depends on the postcondition checker; a wrong or incomplete checker "
                          "would produce wrong completions.",
            "not_addressed": "Tasks without a checkable postcondition; long-running tasks where completion is "
                             "subjective.",
        },
    }


def check_expected(result):
    fixed = {r["scenario"]: r for r in result["fixed"]}
    base = {r["scenario"]: r for r in result["baseline"]}
    for name in ("normal", "premature_termination", "missed_termination", "stale_flag"):
        assert fixed[name]["outcome"] == "success" and fixed[name]["output_correct"], name
        assert not fixed[name]["false_completed"] and fixed[name]["steps_after_completion"] == 0, name
        assert fixed[name]["tool_calls"] == 3, name
    assert base["premature_termination"]["false_completed"] and base["stale_flag"]["false_completed"]
    assert base["missed_termination"]["steps_after_completion"] == 3
    assert "Recovering" in fixed["premature_termination"]["states_visited"]
    edge = fixed["normal_budget_2"]
    assert edge["reported_status"] == "Failed" and not edge["false_completed"]
    for context in result["fixed_contexts"]:
        try:
            context.state.step(context)
        except TerminalStateError:
            pass
        else:
            raise AssertionError("A terminal state accepted further work.")


def main():
    result = run_all()
    check_expected(result)
    result.pop("fixed_contexts")
    folder = DEMOS / "results"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"t2_fixed_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.json"
    path.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    for row in result["comparison"]:
        print(f"{row['scenario']}: baseline={row['baseline_outcome']} | fixed={row['fixed_outcome']} "
              f"({row['fixed_calls']} calls, {row['fixed_termination_reason']})")
    print(f"\nLogs saved to: {path}")
    return path


if __name__ == "__main__":
    main()
