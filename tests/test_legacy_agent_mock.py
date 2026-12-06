# Legacy prototype checks; run from the project root.
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "demos"))


import json
from types import SimpleNamespace

import legacy_agent_prototype as agent


# ---------------------------------------------------------
# 1. SIMULATED MODEL RESPONSES
# ---------------------------------------------------------

class FakeResponses:

    def __init__(self, scenario_name):
        self.scenario_name = scenario_name

    def create(self, **kwargs):

        # First response: request a tool call.
        if "previous_response_id" not in kwargs:
            return self.tool_call_response()

        result = json.loads(kwargs["input"][-1]["output"])

        # Successful lookup: return a final answer.
        if result.get("success"):
            return SimpleNamespace(
                id="mock-final",
                output=[],
                output_text="The project deadline is Friday."
            )

        # Early-stop scenario: stop after the first failure.
        if self.scenario_name == "early_stop":
            return SimpleNamespace(
                id="mock-stop",
                output=[],
                output_text="The lookup failed. I will stop."
            )

        # Other scenarios: retry after failure.
        return self.tool_call_response()

    def tool_call_response(self):

        return SimpleNamespace(
            id="mock-tool-call",
            output=[
                SimpleNamespace(
                    type="function_call",
                    name="primary_lookup",
                    arguments=json.dumps({
                        "query": "project_deadline"
                    }),
                    call_id="mock-call-id"
                )
            ],
            output_text=""
        )


# ---------------------------------------------------------
# 2. SIMULATED OPENAI CLIENT
# ---------------------------------------------------------

class FakeOpenAIClient:

    def __init__(self, scenario_name):
        self.responses = FakeResponses(scenario_name)


# ---------------------------------------------------------
# 3. RUN ONE MOCK SCENARIO
# ---------------------------------------------------------

def run_mock_scenario(scenario_name):

    print("\n" + "=" * 60)
    print("MOCK AGENT SCENARIO:", scenario_name.upper())
    print("=" * 60)

    # Use persistent fault behavior for early_stop,
    # but give it a separate scenario name in the logs.
    state_scenario = (
        "persistent_fault"
        if scenario_name == "early_stop"
        else scenario_name
    )

    state = agent.ExperimentState(state_scenario)
    state.scenario_name = scenario_name

    # Temporarily replace the real API client.
    original_client = agent.get_openai_client

    agent.get_openai_client = lambda: FakeOpenAIClient(
        scenario_name
    )

    try:
        result = agent.run_live_agent(state)

    finally:
        # Restore the original API client function.
        agent.get_openai_client = original_client

    print("\nSCENARIO RESULT:")

    print(json.dumps({
        "scenario": result["scenario"],
        "success": result["success"],
        "tool_calls": result["tool_calls"],
        "consecutive_no_progress": result["consecutive_no_progress"],
        "termination_reason": result["termination_reason"]
    }, indent=2))

    return result


# ---------------------------------------------------------
# 4. RUN ALL FOUR SCENARIOS
# ---------------------------------------------------------

def main():

    scenario_names = [
        "normal",
        "transient_fault",
        "persistent_fault",
        "early_stop"
    ]

    results = []

    for scenario_name in scenario_names:
        results.append(run_mock_scenario(scenario_name))

    # -----------------------------------------------------
    # 5. VERIFY EXPECTED RESULTS
    # -----------------------------------------------------

    assert results[0]["tool_calls"] == 1
    assert results[0]["success"] is True

    assert results[1]["tool_calls"] == 3
    assert results[1]["success"] is True

    assert results[2]["tool_calls"] == 6
    assert results[2]["success"] is False
    assert results[2]["termination_reason"] == "call_cap_reached"

    assert results[3]["tool_calls"] == 1
    assert results[3]["success"] is False
    assert results[3]["termination_reason"] == "agent_stopped"

    # -----------------------------------------------------
    # 6. FINAL SUMMARY
    # -----------------------------------------------------

    print("\n" + "=" * 60)
    print("MOCK AGENT TEST SUMMARY")
    print("=" * 60)

    for result in results:
        print(
            f"{result['scenario']}: "
            f"calls={result['tool_calls']}, "
            f"success={result['success']}, "
            f"reason={result['termination_reason']}"
        )

    print("\nALL FOUR MOCK AGENT TESTS PASSED.")


if __name__ == "__main__":
    main()
