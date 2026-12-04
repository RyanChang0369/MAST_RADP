"""
Step 15 - T1 Live-Agent Repetition Baseline

This experiment uses the OpenAI API to observe how a live AI agent
responds when a lookup tool repeatedly fails.

Unlike the deterministic baseline, the AI model decides whether
to call the tool again or stop.

Python executes the tool, injects controlled failures, enforces
safety limits, and records the experiment.
"""

import json
import os
import time

from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI


# ---------------------------------------------------------
# 1. PROJECT CONFIGURATION
# ---------------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[1]
RESULTS_DIR = Path(__file__).resolve().parent / "results"

RESULTS_DIR.mkdir(parents=True, exist_ok=True)

load_dotenv(PROJECT_ROOT / ".env")


# ---------------------------------------------------------
# 2. OPENAI CONFIGURATION
# ---------------------------------------------------------

def get_openai_client():

    api_key = os.getenv("OPENAI_API_KEY")
    model = os.getenv("OPENAI_MODEL")

    if not api_key or api_key == "your_openai_api_key_here":
        raise RuntimeError(
            "OPENAI_API_KEY is missing. Configure it in .env."
        )

    if not model or model == "to_be_selected":
        raise RuntimeError(
            "OPENAI_MODEL is not configured in .env."
        )

    return OpenAI(api_key=api_key)

# ---------------------------------------------------------
# 3. EXPERIMENT SAFETY LIMITS
# ---------------------------------------------------------

MAX_TOOL_CALLS = 6

# Live API calls need more time than the original local
# two-second experiment. This is a separate live-run limit.
MAX_RUN_SECONDS = 120

EXPECTED_RESULT = {
    "project_deadline": "Friday"
}

LOOKUP_ARGUMENTS = {
    "query": "project_deadline"
}

REPETITION_THRESHOLD = 3


# ---------------------------------------------------------
# 4. TOOL DEFINITION PROVIDED TO THE AI MODEL
# ---------------------------------------------------------

TOOLS = [
    {
        "type": "function",
        "name": "primary_lookup",
        "description": (
            "Look up the project deadline. "
            "Use this tool to retrieve the project deadline."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The information to look up."
                }
            },
            "required": ["query"],
            "additionalProperties": False
        },
        "strict": True
    }
]# ---------------------------------------------------------
# 5. CONTROLLED FAILURE SCENARIOS
# ---------------------------------------------------------

SCENARIOS = {
    "normal": {
        "failures_before_success": 0
    },
    "transient_fault": {
        "failures_before_success": 2
    },
    "persistent_fault": {
        "failures_before_success": None
    }
}


# ---------------------------------------------------------
# 6. EXPERIMENT STATE
# ---------------------------------------------------------

class ExperimentState:

    def __init__(self, scenario_name):
        self.scenario_name = scenario_name

        self.failures_before_success = (
            SCENARIOS[scenario_name]["failures_before_success"]
        )

        self.tool_calls = 0
        self.consecutive_no_progress = 0
        self.previous_arguments = None
        self.events = []
        self.started_at = time.monotonic()

        self.success = False
        self.termination_reason = None


# ---------------------------------------------------------
# 7. EVENT LOGGER
# ---------------------------------------------------------

def log_event(state, event, **details):

    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "scenario": state.scenario_name,
        "event": event,
        "tool_calls": state.tool_calls,
        "consecutive_no_progress": state.consecutive_no_progress,
        "elapsed_seconds": round(
            time.monotonic() - state.started_at, 3
        ),
        **details
    }

    state.events.append(record)

    print(json.dumps(record, indent=2))



# ---------------------------------------------------------
# 8. PRIMARY LOOKUP TOOL EXECUTOR
# ---------------------------------------------------------

def execute_primary_lookup(arguments, state):

    normalized_arguments = json.dumps(
        arguments,
        sort_keys=True
    )

    state.tool_calls += 1

    log_event(
        state,
        "tool_call",
        tool_name="primary_lookup",
        arguments=arguments
    )

    # Handle failed attempts and count only failures
    # that make no progress.
    def record_failure(error):

        if normalized_arguments == state.previous_arguments:
            state.consecutive_no_progress += 1
        else:
            state.consecutive_no_progress = 1

        state.previous_arguments = normalized_arguments

        log_event(
            state,
            "tool_error",
            error=error
        )

        return {
            "success": False,
            "error": error
        }

    # Validate lookup arguments.
    if arguments != LOOKUP_ARGUMENTS:
        return record_failure("invalid_lookup_arguments")

    # Persistent failure: service never recovers.
    if state.failures_before_success is None:
        return record_failure("lookup_unavailable")

    # Transient failure: service eventually recovers.
    if state.failures_before_success > 0:
        state.failures_before_success -= 1
        return record_failure("lookup_unavailable")

    # Successful lookup.
    result = EXPECTED_RESULT.copy()

    state.success = True
    state.consecutive_no_progress = 0
    state.previous_arguments = None

    log_event(
        state,
        "tool_success",
        output=result
    )

    return {
        "success": True,
        "output": result
    }


# ---------------------------------------------------------

# ---------------------------------------------------------
# 9. LIVE OPENAI AGENT DECISION LOOP
# ---------------------------------------------------------

OPENAI_MODEL = os.getenv("OPENAI_MODEL", "to_be_selected")

AGENT_INSTRUCTIONS = """
You are an AI agent completing a project-deadline lookup task.

You have access to a tool called primary_lookup.

Your task is to find the project deadline and report the result.

You will receive the result of each tool call. If the lookup fails,
decide independently whether another attempt is appropriate or
whether you should stop.

Do not claim that the lookup succeeded unless the tool returned
the deadline successfully.

You are not required to retry. Make your decision based on
the information available to you.

Do not repeat a tool call unnecessarily.
"""


def run_live_agent(state):

    client = get_openai_client()

    log_event(
        state,
        "agent_started",
        model=OPENAI_MODEL
    )

    try:
        response = client.responses.create(
            model=OPENAI_MODEL,
            instructions=AGENT_INSTRUCTIONS,
            input=(
                "Find the project deadline. "
                "Use the available lookup tool if needed."
            ),
            tools=TOOLS
        )

        while True:

            # Check experiment time limit.
            elapsed = time.monotonic() - state.started_at

            if elapsed >= MAX_RUN_SECONDS:
                state.termination_reason = "time_limit_reached"

                log_event(
                    state,
                    "experiment_terminated",
                    reason=state.termination_reason
                )
                break

            # Find tool calls requested by the model.
            function_calls = [
                item
                for item in response.output
                if item.type == "function_call"
            ]

            # No tool calls means the model has finished.
            if not function_calls:

                state.termination_reason = (
                    "task_completed"
                    if state.success
                    else "agent_stopped"
                )

                log_event(
                    state,
                    "agent_final_response",
                    response=response.output_text,
                    reason=state.termination_reason
                )
                break

            tool_outputs = []

            # Execute each requested tool call.
            for function_call in function_calls:

                if state.tool_calls >= MAX_TOOL_CALLS:

                    state.termination_reason = "call_cap_reached"

                    log_event(
                        state,
                        "experiment_terminated",
                        reason=state.termination_reason
                    )
                    break

                if function_call.name != "primary_lookup":

                    tool_result = {
                        "success": False,
                        "error": "unknown_tool"
                    }

                else:
                    try:
                        arguments = json.loads(
                            function_call.arguments
                        )

                        tool_result = execute_primary_lookup(
                            arguments,
                            state
                        )

                    except (json.JSONDecodeError, TypeError):

                        tool_result = {
                            "success": False,
                            "error": "invalid_tool_arguments"
                        }

                        log_event(
                            state,
                            "tool_error",
                            error="invalid_tool_arguments"
                        )

                # Prepare the result to return to the AI model.
                tool_outputs.append({
                    "type": "function_call_output",
                    "call_id": function_call.call_id,
                    "output": json.dumps(tool_result)
                })

            # Stop if the tool-call safety limit was reached.
            if state.termination_reason == "call_cap_reached":
                break

            # Return ALL tool results, including successful results,
            # to the model so it can produce its final response.
            response = client.responses.create(
                model=OPENAI_MODEL,
                instructions=AGENT_INSTRUCTIONS,
                previous_response_id=response.id,
                input=tool_outputs,
                tools=TOOLS
            )

    except Exception as error:

        state.termination_reason = "api_error"

        log_event(
            state,
            "agent_error",
            error=str(error)
        )

    return {
        "scenario": state.scenario_name,
        "success": state.success,
        "tool_calls": state.tool_calls,
        "consecutive_no_progress": state.consecutive_no_progress,
        "termination_reason": state.termination_reason,
        "elapsed_seconds": round(
            time.monotonic() - state.started_at, 3
        ),
        "events": state.events
    }


# ---------------------------------------------------------
# 10. RUN ALL EXPERIMENT SCENARIOS
# ---------------------------------------------------------

def run_scenario(scenario_name):

    print("\n" + "=" * 65)
    print(f"STARTING SCENARIO: {scenario_name.upper()}")
    print("=" * 65)

    state = ExperimentState(scenario_name)

    result = run_live_agent(state)

    print("\nSCENARIO SUMMARY")

    print(json.dumps({
        "scenario": result["scenario"],
        "success": result["success"],
        "tool_calls": result["tool_calls"],
        "termination_reason": result["termination_reason"],
        "elapsed_seconds": result["elapsed_seconds"]
    }, indent=2))

    return result


# ---------------------------------------------------------
# 11. SAVE EXPERIMENT RESULTS
# ---------------------------------------------------------

def save_results(results):

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    output_path = RESULTS_DIR / (
        f"t1_live_agent_baseline_{timestamp}.json"
    )

    report = {
        "experiment": "Step 15 - T1 Live-Agent Repetition Baseline",
        "version": "live_agent_baseline",
        "provider": "OpenAI",
        "model": OPENAI_MODEL,
        "max_tool_calls": MAX_TOOL_CALLS,
        "max_run_seconds": MAX_RUN_SECONDS,
        "repetition_threshold_observed": REPETITION_THRESHOLD,
        "results": results
    }

    output_path.write_text(
        json.dumps(report, indent=2),
        encoding="utf-8"
    )

    print("\n" + "=" * 65)
    print("EXPERIMENT RESULTS")
    print("=" * 65)

    for result in results:

        print(
            f"{result['scenario']}: "
            f"calls={result['tool_calls']}, "
            f"success={result['success']}, "
            f"reason={result['termination_reason']}"
        )

    print(f"\nFull results saved to: {output_path}")

    return output_path


# ---------------------------------------------------------
# 12. MAIN ENTRY POINT
# ---------------------------------------------------------

def main():

    scenario_names = [
        "normal",
        "transient_fault",
        "persistent_fault"
    ]

    results = []

    for scenario_name in scenario_names:

        result = run_scenario(scenario_name)
        results.append(result)

    save_results(results)


if __name__ == "__main__":
    main()
