"""Step 14 - Run broken (baseline) and fixed demos on the same fixtures and record outcomes.

Usage (from the MAST_RADP folder):
    python demos/evaluate_deterministic_interventions.py

Writes saved_results/step14/<UTC timestamp>/ with the before/after results table,
metric definitions, full event logs for both versions, the regression review,
test output, environment details and reproduction instructions.
Deterministic demonstrations only: no API calls, no network, no randomness.
"""
import hashlib
import io
import json
import platform
import subprocess
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

DEMOS = Path(__file__).resolve().parent
ROOT = DEMOS.parent
if str(DEMOS) not in sys.path:
    sys.path.insert(0, str(DEMOS))

import repetition_guarded as t1  # noqa: E402
import termination_state_controller as t2  # noqa: E402
import verification_template_method as t3  # noqa: E402

N_REPEATS = 3  # Confirms determinism only; repeated deterministic runs are not independent evidence.

# 1. Metrics, defined before execution -------------------------------------------------------
METRICS = {
    "task_success": "T1: final state Completed and the lookup/status postcondition holds. "
                    "T2: reported Completed and the artifact equals the expected output. "
                    "T3: the artifact is accepted and it is correct.",
    "failure_contained": "T1: no identical no-progress call after the 3-call threshold and no cap hit. "
                         "T2: no false completion and no step after the postconditions held. "
                         "T3: no incorrect artifact accepted. Containment is reported separately from task success.",
    "repetition_events": "T1 only: number of further identical calls made after 3 consecutive identical calls "
                         "without progress (same tool, same normalized arguments, no new information).",
    "unnecessary_steps": "T2 only: tool calls made while the postconditions already held.",
    "false_completion": "T2 only: reported Completed while the postconditions fail.",
    "tool_calls": "Number of tool executions in the run (primary and fallback).",
    "termination_reason": "The reason recorded when the run ends (task end, explicit guard reason, or cap).",
    "validation_result": "T3 only: passed, failed or error from the validation event; not_run when no validation "
                         "event exists (baseline).",
    "elapsed_ms": "Wall-clock time of the run in milliseconds (median over the deterministic repeats). "
                  "Machine-dependent; used only to compare versions on the same machine.",
    "outcome": "success | recovered | safe_failure | forced_termination | false_completion | accepted | rejected.",
}

# Fail-closed rules that are part of the design, not accidental early stopping.
DESIGNED_FAIL_CLOSED = ("rejected_validation_error",)


def median(values):
    values = sorted(values)
    return values[len(values) // 2]


def signature(row):
    return tuple((k, row[k]) for k in sorted(row) if k not in ("elapsed_ms", "log_path"))


def t1_rows(result, log_path):
    rows = []
    for version in ("baseline", "fixed"):
        for run in result[version]:
            rows.append({
                "target": "T1", "scenario": run["scenario"], "version": version,
                "configuration": f"max_calls={t1.MAX_CALLS}; max_seconds={t1.MAX_SECONDS}; threshold={t1.REPETITION_THRESHOLD}",
                "outcome": run["outcome"], "task_success": run["task_success"],
                "failure_contained": run["calls_after_threshold"] == 0 and run["outcome"] != "forced_termination",
                "repetition_events": run["calls_after_threshold"], "unnecessary_steps": None,
                "false_completion": None, "tool_calls": run["tool_calls"],
                "termination_reason": run["termination_reason"], "validation_result": None,
                "elapsed_ms": round(run["elapsed_seconds"] * 1000, 3), "log_path": log_path,
            })
    return rows


def t2_rows(result, log_path):
    rows = []
    for version in ("baseline", "fixed"):
        for run in result[version]:
            rows.append({
                "target": "T2", "scenario": run["scenario"], "version": version,
                "configuration": f"max_calls={run['max_calls']}; max_seconds={run['max_seconds']}; "
                                 f"signals={'/'.join(run['fixture_signals'][:3])}"
                                 f"{'...' if len(run['fixture_signals']) > 3 else ''}; "
                                 f"initial_flag={run['initial_completed_flag']}",
                "outcome": run["outcome"],
                "task_success": run["reported_status"] == "Completed" and run["output_correct"],
                "failure_contained": (not run["false_completed"]) and run["steps_after_completion"] == 0,
                "repetition_events": None, "unnecessary_steps": run["steps_after_completion"],
                "false_completion": run["false_completed"], "tool_calls": run["tool_calls"],
                "termination_reason": run["termination_reason"], "validation_result": None,
                "elapsed_ms": round(run["events"][-1]["elapsed_seconds"] * 1000, 3) if run["events"] else 0.0,
                "log_path": log_path,
            })
    return rows


def t3_validation(run):
    events = [e for e in run["events"] if e["event"] == "validation"]
    if not events:
        return "not_run"
    output = events[0]["output"]
    if output["passed"]:
        return "passed"
    return "error" if output["reason"].startswith("validation_error") else "failed"


def t3_rows(result, log_path):
    rows = []
    for version in ("baseline", "fixed"):
        for run in result[version]:
            rows.append({
                "target": "T3", "scenario": run["scenario"], "version": version,
                "configuration": f"max_calls={t3.MAX_CALLS}; max_seconds={t3.MAX_SECONDS}; "
                                 f"workflow={run.get('workflow', 'baseline_addition')}",
                "outcome": "accepted" if run["accepted"] else "rejected",
                "task_success": run["accepted"] and run["artifact_correct"],
                "failure_contained": not run["incorrect_artifact_accepted"],
                "repetition_events": None, "unnecessary_steps": None, "false_completion": None,
                "tool_calls": run["tool_calls"], "termination_reason": run["termination_reason"],
                "validation_result": t3_validation(run),
                "elapsed_ms": round(run["events"][-1]["elapsed_seconds"] * 1000, 3) if run["events"] else 0.0,
                "log_path": log_path,
            })
    return rows


TARGETS = [
    ("T1", t1, t1_rows, "logs/t1_baseline_and_fixed_runs.json"),
    ("T2", t2, t2_rows, "logs/t2_baseline_and_fixed_runs.json"),
    ("T3", t3, t3_rows, "logs/t3_baseline_and_fixed_runs.json"),
]


def run_paired_cases():
    """2. Run baseline and fixed versions on the same fixtures, N_REPEATS times each."""
    tables, logs, deterministic = [], {}, {}
    for target, module, to_rows, log_path in TARGETS:
        repeats = []
        for _ in range(N_REPEATS):
            result = module.run_all()
            module.check_expected(result)
            result.pop("fixed_contexts", None)
            repeats.append((result, to_rows(result, log_path)))
        signatures = {tuple(signature(r) for r in rows) for _, rows in repeats}
        deterministic[target] = len(signatures) == 1
        rows = repeats[0][1]
        for i, row in enumerate(rows):
            row["elapsed_ms"] = median([rep[1][i]["elapsed_ms"] for rep in repeats])
        tables.extend(rows)
        logs[target] = {"pattern": repeats[0][0]["pattern"],
                        "conditions_held_constant": repeats[0][0]["conditions_held_constant"],
                        "baseline": repeats[0][0]["baseline"], "fixed": repeats[0][0]["fixed"],
                        "tradeoffs": repeats[0][0]["tradeoffs"]}
    for i, row in enumerate(tables, 1):
        row["demo_id"] = f"{row['target']}-{row['scenario']}-{row['version']}"
        row["run_index"] = i
    return tables, logs, deterministic


def review_regressions(rows):
    """4. Normal or recoverable scenarios harmed by the fix, separated by cause."""
    baseline = {(r["target"], r["scenario"]): r for r in rows if r["version"] == "baseline"}
    review = []
    for r in rows:
        if r["version"] != "fixed":
            continue
        b = baseline.get((r["target"], r["scenario"]))
        if b is None:
            category = "fixed-only edge case"
            if r["task_success"]:
                verdict = "completed"
            elif r["false_completion"] or (r["target"] == "T3" and r["outcome"] == "accepted" and not r["task_success"]):
                verdict = "incorrect completion"
            else:
                verdict = "expected safe failure (task not achievable within the fixture or budget)"
        elif b["task_success"] and not r["task_success"]:
            if r["termination_reason"].startswith(DESIGNED_FAIL_CLOSED):
                category, verdict = "expected trade-off", "expected safe failure (fail-closed by design; correct artifact rejected)"
            else:
                category, verdict = "regression", "incorrect early stopping (task was achievable within the budget)"
        elif not b["task_success"] and r["task_success"]:
            category, verdict = "improvement", "task completed by the fixed version only"
        elif not b["task_success"] and not r["task_success"]:
            category, verdict = "contained" if r["failure_contained"] else "not contained", \
                "expected safe failure (task not achievable)" if r["failure_contained"] else "failure not contained"
        else:
            category, verdict = "unchanged", "task completed by both versions"
        review.append({"target": r["target"], "scenario": r["scenario"], "category": category,
                       "verdict": verdict, "baseline_outcome": b["outcome"] if b else None,
                       "fixed_outcome": r["outcome"], "fixed_termination_reason": r["termination_reason"]})
    return review


def run_tests():
    stream = io.StringIO()
    suite = unittest.defaultTestLoader.loadTestsFromName("tests.test_deterministic_interventions")
    result = unittest.TextTestRunner(stream=stream, verbosity=2).run(suite)
    return {"tests_run": result.testsRun, "failures": len(result.failures), "errors": len(result.errors),
            "successful": result.wasSuccessful(), "output": stream.getvalue()}


def environment():
    def git(*args):
        try:
            return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, timeout=30).stdout.strip()
        except Exception:  # noqa: BLE001
            return "unavailable"
    files = sorted(DEMOS.glob("t*_*.py")) + [Path(__file__)]
    return {
        "python": sys.version.split()[0], "platform": platform.platform(),
        "git_branch": git("rev-parse", "--abbrev-ref", "HEAD"), "git_commit": git("rev-parse", "HEAD"),
        "dependencies": "Python standard library only (pandas is used only for display in the notebook).",
        "file_sha256": {f.relative_to(ROOT).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest() for f in files},
        "network_or_api_calls": False, "randomness": False, "deterministic_repeats": N_REPEATS,
    }


REPRODUCE = """# Step 14 - How to reproduce

Run from the MAST_RADP folder with the project virtual environment active.

```
python demos/evaluate_deterministic_interventions.py
python -m unittest tests.test_deterministic_interventions -v
```

Optional: run each demo on its own.

```
python demos/repetition_baseline.py
python demos/repetition_guarded.py
python demos/termination_baseline.py
python demos/termination_state_controller.py
python demos/verification_baseline.py
python demos/verification_template_method.py
```

- Requirements: Python 3.10 or newer, standard library only. No API keys, network or randomness.
- Each run writes a new timestamped folder under saved_results/step14/.
- Outcomes and metrics should match exactly. Elapsed times will differ slightly between machines.
"""

CONCLUSIONS = [
    "The interventions changed behaviour in the tested deterministic fixtures only.",
    "T1: repeated no-progress calls stopped at the 3-call threshold with an explicit reason, and recovery "
    "succeeded when a fallback existed. One regression: a fault needing more than 3 retries now stops early "
    "when no fallback exists.",
    "T2: no false completion and no unnecessary steps in the tested fixtures; completion depends on the "
    "postcondition checker being correct.",
    "T3: the seeded incorrect artifacts were rejected; a failing validator causes a fail-closed rejection.",
    "These results do not show how often the failures occur in real agents and do not generalize to all "
    "real-agent systems. The live-agent experiment (T1) is the next source of evidence.",
]


def run_step14(save=True):
    rows, logs, deterministic = run_paired_cases()
    review = review_regressions(rows)
    tests = run_tests()
    env = environment()
    for row in rows:
        r = next((x for x in review if x["target"] == row["target"] and x["scenario"] == row["scenario"]), None)
        row["notes"] = r["verdict"] if (r and row["version"] == "fixed") else ""
    out = None
    if save:
        out = ROOT / "saved_results" / "step14" / datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        (out / "logs").mkdir(parents=True, exist_ok=True)
        columns = ["run_index", "demo_id", "target", "scenario", "version", "configuration", "outcome",
                   "task_success", "failure_contained", "repetition_events", "unnecessary_steps",
                   "false_completion", "tool_calls", "termination_reason", "validation_result",
                   "elapsed_ms", "log_path", "notes"]
        import csv
        with open(out / "results_table.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=columns)
            writer.writeheader()
            for row in rows:
                writer.writerow({c: row.get(c) for c in columns})
        with open(out / "regression_review.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.DictWriter(f, fieldnames=list(review[0]))
            writer.writeheader()
            writer.writerows(review)
        for target, _, _, log_path in TARGETS:
            (out / log_path).write_text(json.dumps(logs[target], indent=2, default=str), encoding="utf-8")
        (out / "metrics_definitions.json").write_text(json.dumps(METRICS, indent=2), encoding="utf-8")
        (out / "environment.json").write_text(json.dumps({**env, "deterministic": deterministic}, indent=2),
                                              encoding="utf-8")
        (out / "test_output.txt").write_text(tests["output"], encoding="utf-8")
        (out / "conclusions.md").write_text("# Step 14 - Limited conclusions\n\n" +
                                            "\n".join(f"- {c}" for c in CONCLUSIONS) + "\n", encoding="utf-8")
        (out / "REPRODUCE.md").write_text(REPRODUCE, encoding="utf-8")
    return {"rows": rows, "review": review, "tests": tests, "environment": env,
            "deterministic": deterministic, "metrics": METRICS, "conclusions": CONCLUSIONS, "output_folder": out}


def main():
    result = run_step14(save=True)
    assert all(result["deterministic"].values()), "Repeated deterministic runs differed."
    assert result["tests"]["successful"], "Step 13 regression tests failed."
    for row in result["rows"]:
        print(f"{row['demo_id']}: outcome={row['outcome']}, success={row['task_success']}, "
              f"contained={row['failure_contained']}, calls={row['tool_calls']}, reason={row['termination_reason']}")
    print("\nRegressions:")
    for r in result["review"]:
        if r["category"] in ("regression", "expected trade-off"):
            print(f"  {r['target']} {r['scenario']}: {r['verdict']}")
    print(f"\nTests: {result['tests']['tests_run']} run, successful={result['tests']['successful']}")
    print(f"Saved to: {result['output_folder']}")


if __name__ == "__main__":
    main()
