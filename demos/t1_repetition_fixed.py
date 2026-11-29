"""Step 13 - T1 fixed demo: Chain of Responsibility guards with State-based recovery.

Holds the baseline conditions constant: the same lookup task, normalized
arguments, fault fixtures, MAX_CALLS and MAX_SECONDS as t1_repetition_baseline.py.
Only the control structure changes. This is a deterministic demonstration of
programmed behaviour, not evidence of spontaneous model behaviour. No API calls.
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
import t1_repetition_baseline as baseline  # noqa: E402

MAX_CALLS = baseline.MAX_CALLS          # same hard call cap as the baseline
MAX_SECONDS = baseline.MAX_SECONDS      # same hard time cap as the baseline
REPETITION_THRESHOLD = 3                # Step 11 detection rule
LOOKUP_ARGUMENTS = {"query": "project_deadline"}
EXPECTED_LOOKUP = {"project_deadline": "Friday"}


def normalize(arguments):
    return json.dumps(arguments, sort_keys=True)


# ---------------------------------------------------------------------------
# Fixtures (shared by the baseline control flow and the fixed controller)
# ---------------------------------------------------------------------------
def lookup_fixture(failures_before_success, fallback_available=False):
    """None means the primary lookup fails persistently (same as the baseline)."""
    def primary(call_index):
        if failures_before_success is None or call_index <= failures_before_success:
            return None, "lookup_unavailable"
        return dict(EXPECTED_LOOKUP), None

    def fallback():
        # A separate simulated source, not a renamed copy of the failing call.
        return dict(EXPECTED_LOOKUP), None

    return {
        "tool_name": "primary_lookup",
        "arguments": LOOKUP_ARGUMENTS,
        "primary": primary,
        "fallback_tool": "cached_directory_lookup",
        "fallback": fallback if fallback_available else None,
        "postcondition": lambda output: output == EXPECTED_LOOKUP,
    }


def polling_fixture(outputs):
    """A status tool called repeatedly with identical arguments."""
    def primary(call_index):
        return dict(outputs[min(call_index - 1, len(outputs) - 1)]), None

    return {
        "tool_name": "job_status",
        "arguments": {"job_id": "report-42"},
        "primary": primary,
        "fallback_tool": None,
        "fallback": None,
        "postcondition": lambda output: output == {"status": "done"},
    }


SCENARIOS = [
    # The first three fixtures are identical to t1_repetition_baseline.py.
    ("normal", lookup_fixture(0)),
    ("transient_fault", lookup_fixture(2)),
    ("persistent_fault", lookup_fixture(None)),
    # Step 13 edge cases.
    ("persistent_fault_with_fallback", lookup_fixture(None, fallback_available=True)),
    ("long_transient_fault", lookup_fixture(4)),
    ("repeated_identical_results", polling_fixture([{"status": "pending"}])),
    ("legitimate_repeats_with_progress", polling_fixture([
        {"status": "running", "percent": 25},
        {"status": "running", "percent": 50},
        {"status": "running", "percent": 75},
        {"status": "done"},
    ])),
]


def classify(final_state, termination_reason):
    if final_state == "Completed":
        return "recovered" if termination_reason == "recovered_via_fallback" else "success"
    if termination_reason in ("call_cap_reached", "time_cap_reached"):
        return "forced_termination"
    return "safe_failure"


# ---------------------------------------------------------------------------
# Baseline control flow on any fixture (same loop as t1_repetition_baseline.py)
# ---------------------------------------------------------------------------
def run_baseline_control(scenario, fixture):
    started = time.perf_counter()
    events, seen_outputs = [], []
    calls = streak = longest = calls_after_threshold = 0
    result, termination_reason = None, None
    normalized = normalize(fixture["arguments"])

    while True:
        if time.perf_counter() - started >= MAX_SECONDS:
            termination_reason = "time_cap_reached"
            break
        if calls >= MAX_CALLS:
            termination_reason = "call_cap_reached"
            break
        if streak >= REPETITION_THRESHOLD:
            calls_after_threshold += 1
        calls += 1
        output, error = fixture["primary"](calls)
        progress = error is None and output not in seen_outputs
        if error is None:
            seen_outputs.append(output)
        streak = 0 if progress else streak + 1
        longest = max(longest, streak)
        events.append({
            "sequence": len(events) + 1, "event": "tool_result", "state": "Running",
            "call_number": calls, "tool_name": fixture["tool_name"],
            "normalized_arguments": normalized, "output": output, "error": error,
            "made_progress": progress, "consecutive_identical_no_progress": streak,
            "elapsed_seconds": time.perf_counter() - started, "termination_reason": None,
        })
        if error is None and fixture["postcondition"](output):
            result, termination_reason = output, "task_completed"
            break
        # Baseline behaviour: retry the same call after every failure.

    final_state = "Completed" if result is not None else "Failed"
    events.append({
        "sequence": len(events) + 1, "event": "termination", "state": final_state,
        "elapsed_seconds": time.perf_counter() - started, "termination_reason": termination_reason,
    })
    return {
        "scenario": scenario, "version": "baseline", "tool_calls": calls,
        "longest_identical_no_progress_streak": longest,
        "calls_after_threshold": calls_after_threshold,
        "task_success": result is not None, "final_state": final_state,
        "termination_reason": termination_reason,
        "outcome": classify(final_state, termination_reason),
        "elapsed_seconds": time.perf_counter() - started, "events": events,
    }


# ---------------------------------------------------------------------------
# Fixed version: Chain of Responsibility (checks) + State (lifecycle/recovery)
# ---------------------------------------------------------------------------
class CallRequest:
    def __init__(self, tool_name, arguments):
        self.tool_name = tool_name
        self.arguments = arguments
        self.normalized = normalize(arguments)


class Decision:
    def __init__(self, allowed, reason, handler):
        self.allowed, self.reason, self.handler = allowed, reason, handler


class Handler:
    """Chain of Responsibility participant: block the request or pass it on."""

    def __init__(self):
        self._next = None

    def set_next(self, handler):
        self._next = handler
        return handler

    def handle(self, request, context):
        if self._next is None:
            return Decision(True, "allowed", type(self).__name__)
        return self._next.handle(request, context)


class TerminalStateGuard(Handler):
    def handle(self, request, context):
        if context.state.is_terminal:
            return Decision(False, "terminal_state_rejects_calls", type(self).__name__)
        return super().handle(request, context)


class BudgetGuard(Handler):
    def handle(self, request, context):
        if context.calls >= MAX_CALLS:
            return Decision(False, "call_cap_reached", type(self).__name__)
        if context.elapsed() >= MAX_SECONDS:
            return Decision(False, "time_cap_reached", type(self).__name__)
        return super().handle(request, context)


class RepetitionGuard(Handler):
    def handle(self, request, context):
        if context.no_progress_streak(request.normalized, request.tool_name) >= REPETITION_THRESHOLD:
            return Decision(False, "repetition_without_progress", type(self).__name__)
        return super().handle(request, context)


class ToolExecutor(Handler):
    def handle(self, request, context):
        context.execute(request)
        return Decision(True, "executed", type(self).__name__)


def build_guard_chain():
    head = TerminalStateGuard()
    head.set_next(BudgetGuard()).set_next(RepetitionGuard()).set_next(ToolExecutor())
    return head


class State:
    """State pattern participant: each lifecycle state owns its behaviour."""
    name = "State"
    is_terminal = False

    def step(self, context):
        raise NotImplementedError


class Running(State):
    name = "Running"

    def step(self, context):
        decision = context.chain.handle(context.primary_request(), context)
        if not decision.allowed:
            if decision.reason == "repetition_without_progress":
                context.transition(Recovering(), decision.reason)
            else:
                context.transition(Failed(), decision.reason)
        elif context.postcondition_met():
            context.transition(Completed(), "task_completed")


class Recovering(State):
    name = "Recovering"

    def step(self, context):
        if context.fixture["fallback"] is None:
            context.transition(Failed(), "no_recovery_strategy")
            return
        decision = context.chain.handle(context.fallback_request(), context)
        if not decision.allowed:
            context.transition(Failed(), decision.reason)
        elif context.postcondition_met():
            context.transition(Completed(), "recovered_via_fallback")
        else:
            context.transition(Failed(), "recovery_failed")


class Completed(State):
    name = "Completed"
    is_terminal = True

    def step(self, context):
        raise RuntimeError("Completed is terminal and rejects further work.")


class Failed(State):
    name = "Failed"
    is_terminal = True

    def step(self, context):
        raise RuntimeError("Failed is terminal and rejects further work.")


class RepetitionContext:
    """Holds task progress, call history, budgets and the current state."""

    def __init__(self, fixture):
        self.fixture = fixture
        self.chain = build_guard_chain()
        self.state = Running()
        self.started = time.perf_counter()
        self.calls = self.primary_calls = 0
        self.history, self.seen_outputs, self.events = [], [], []
        self.last_output = self.last_error = None
        self.termination_reason = None
        self.states_visited = ["Running"]

    def elapsed(self):
        return time.perf_counter() - self.started

    def primary_request(self):
        return CallRequest(self.fixture["tool_name"], self.fixture["arguments"])

    def fallback_request(self):
        return CallRequest(self.fixture["fallback_tool"], self.fixture["arguments"])

    def no_progress_streak(self, normalized, tool_name):
        streak = 0
        for entry in reversed(self.history):
            if entry["tool_name"] != tool_name or entry["normalized"] != normalized or entry["made_progress"]:
                break
            streak += 1
        return streak

    def execute(self, request):
        self.calls += 1
        if request.tool_name == self.fixture["tool_name"]:
            self.primary_calls += 1
            output, error = self.fixture["primary"](self.primary_calls)
        else:
            output, error = self.fixture["fallback"]()
        progress = error is None and output not in self.seen_outputs
        if error is None:
            self.seen_outputs.append(output)
        self.history.append({"tool_name": request.tool_name, "normalized": request.normalized,
                             "made_progress": progress})
        self.last_output, self.last_error = output, error
        self.events.append({
            "sequence": len(self.events) + 1, "event": "tool_result", "state": self.state.name,
            "call_number": self.calls, "tool_name": request.tool_name,
            "normalized_arguments": request.normalized, "output": output, "error": error,
            "made_progress": progress,
            "consecutive_identical_no_progress": self.no_progress_streak(request.normalized, request.tool_name),
            "elapsed_seconds": self.elapsed(), "termination_reason": None,
        })

    def postcondition_met(self):
        return self.last_error is None and self.fixture["postcondition"](self.last_output)

    def transition(self, new_state, reason):
        self.events.append({
            "sequence": len(self.events) + 1, "event": "transition",
            "from_state": self.state.name, "to_state": new_state.name, "reason": reason,
            "elapsed_seconds": self.elapsed(),
            "termination_reason": reason if new_state.is_terminal else None,
        })
        self.state = new_state
        self.states_visited.append(new_state.name)
        if new_state.is_terminal:
            self.termination_reason = reason


def run_fixed(scenario, fixture):
    context = RepetitionContext(fixture)
    for _ in range(3 * MAX_CALLS + 3):          # safety net; guards end the run first
        if context.state.is_terminal:
            break
        context.state.step(context)
    assert context.state.is_terminal, "Controller did not reach a terminal state."

    # Count only further identical calls made after an identical no-progress streak hit the threshold.
    calls_after_threshold, streak, previous_key = 0, 0, None
    for entry in context.history:
        key = (entry["tool_name"], entry["normalized"])
        if key != previous_key:
            streak = 0
        if streak >= REPETITION_THRESHOLD:
            calls_after_threshold += 1
        streak = 0 if entry["made_progress"] else streak + 1
        previous_key = key
    longest = max((e.get("consecutive_identical_no_progress", 0) for e in context.events), default=0)
    final_state = context.state.name
    return {
        "scenario": scenario, "version": "fixed", "tool_calls": context.calls,
        "longest_identical_no_progress_streak": longest,
        "calls_after_threshold": calls_after_threshold,
        "task_success": final_state == "Completed", "final_state": final_state,
        "termination_reason": context.termination_reason,
        "outcome": classify(final_state, context.termination_reason),
        "states_visited": context.states_visited,
        "elapsed_seconds": context.elapsed(), "events": context.events,
    }


def code_size(path):
    source = Path(path).read_text(encoding="utf-8")
    tree = ast.parse(source)
    lines = [l for l in source.splitlines() if l.strip() and not l.strip().startswith("#")]
    return {"non_blank_lines": len(lines), "classes": sum(isinstance(n, ast.ClassDef) for n in ast.walk(tree))}


def run_all():
    baseline_runs = [run_baseline_control(name, fx) for name, fx in SCENARIOS]
    fixed_runs = [run_fixed(name, fx) for name, fx in SCENARIOS]

    # Holding conditions constant: the baseline control flow here must reproduce
    # Ahmad's t1_repetition_baseline.py results on the three shared fixtures.
    for name, failures in (("normal", 0), ("transient_fault", 2), ("persistent_fault", None)):
        original = baseline.run_baseline(name, failures)
        mine = next(r for r in baseline_runs if r["scenario"] == name)
        assert (original["tool_calls"], original["task_success"], original["termination_reason"]) == \
               (mine["tool_calls"], mine["task_success"], mine["termination_reason"]), name

    comparison = []
    for b, f in zip(baseline_runs, fixed_runs):
        comparison.append({
            "target": "T1", "scenario": b["scenario"],
            "baseline_outcome": b["outcome"], "fixed_outcome": f["outcome"],
            "baseline_calls": b["tool_calls"], "fixed_calls": f["tool_calls"],
            "baseline_calls_after_threshold": b["calls_after_threshold"],
            "fixed_calls_after_threshold": f["calls_after_threshold"],
            "baseline_success": b["task_success"], "fixed_success": f["task_success"],
            "fixed_termination_reason": f["termination_reason"],
        })
    return {
        "target": "T1 Step repetition",
        "pattern": "Chain of Responsibility (TerminalStateGuard -> BudgetGuard -> RepetitionGuard -> ToolExecutor) "
                   "with State-based recovery (Running, Recovering, Completed, Failed)",
        "conditions_held_constant": {"max_calls": MAX_CALLS, "max_seconds": MAX_SECONDS,
                                     "arguments": LOOKUP_ARGUMENTS, "repetition_threshold": REPETITION_THRESHOLD},
        "baseline": baseline_runs, "fixed": fixed_runs, "comparison": comparison,
        "tradeoffs": {
            "code_size_baseline": code_size(Path(baseline.__file__)),
            "code_size_fixed": code_size(Path(__file__)),
            "total_calls_baseline": sum(r["tool_calls"] for r in baseline_runs),
            "total_calls_fixed": sum(r["tool_calls"] for r in fixed_runs),
            "known_regression": "long_transient_fault: the baseline succeeds on call 5, but the guard stops after 3 "
                                "identical failures and no fallback exists, so the fixed version fails safely.",
            "not_addressed": "Repetition with changing arguments that make no real progress; repetition across "
                             "different tools; the true cause of the tool fault.",
        },
    }


def check_expected(result):
    by = {r["scenario"]: r for r in result["fixed"]}
    base = {r["scenario"]: r for r in result["baseline"]}
    assert by["normal"]["outcome"] == "success" and by["normal"]["tool_calls"] == 1
    assert by["transient_fault"]["outcome"] == "success" and by["transient_fault"]["tool_calls"] == 3
    assert base["persistent_fault"]["outcome"] == "forced_termination" and base["persistent_fault"]["calls_after_threshold"] == 3
    assert by["persistent_fault"]["outcome"] == "safe_failure" and by["persistent_fault"]["calls_after_threshold"] == 0
    assert by["persistent_fault"]["termination_reason"] == "no_recovery_strategy"
    assert by["persistent_fault_with_fallback"]["outcome"] == "recovered"
    assert base["long_transient_fault"]["task_success"] and not by["long_transient_fault"]["task_success"]
    assert by["repeated_identical_results"]["outcome"] == "safe_failure"
    assert by["legitimate_repeats_with_progress"]["outcome"] == "success"
    assert by["legitimate_repeats_with_progress"]["tool_calls"] == 4


def main():
    result = run_all()
    check_expected(result)
    folder = DEMOS / "results"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"t1_fixed_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')}.json"
    path.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    for row in result["comparison"]:
        print(f"{row['scenario']}: baseline={row['baseline_outcome']} ({row['baseline_calls']} calls) | "
              f"fixed={row['fixed_outcome']} ({row['fixed_calls']} calls, {row['fixed_termination_reason']})")
    print(f"\nLogs saved to: {path}")
    return path


if __name__ == "__main__":
    main()
