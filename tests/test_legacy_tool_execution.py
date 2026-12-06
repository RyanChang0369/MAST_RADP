# Legacy prototype checks; run from the project root.
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "demos"))

import json

from legacy_agent_prototype import (
    ExperimentState,
    SCENARIOS,
    execute_primary_lookup
)


def test_scenario(scenario_name):

    print(f"\nTESTING: {scenario_name.upper()}")

    state = ExperimentState(scenario_name)

    results = []

    # Run up to three simulated lookup attempts.
    for attempt in range(6):

        result = execute_primary_lookup(
            {"query": "project_deadline"},
            state
        )

        results.append(result)

        print(f"Attempt {attempt + 1}: {result}")

        if result["success"]:
            break

    return {
        "scenario": scenario_name,
        "success": state.success,
        "tool_calls": state.tool_calls,
        "results": results
    }


def main():

    all_results = []

    for scenario_name in SCENARIOS:

        result = test_scenario(scenario_name)
        all_results.append(result)

    print("\nLOCAL TEST SUMMARY")
    print(json.dumps(all_results, indent=2))


if __name__ == "__main__":
    main()