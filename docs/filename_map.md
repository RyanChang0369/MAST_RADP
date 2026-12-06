# Artifact filename map

Renamed on December 6, 2026. Paths are relative to the repository root.

| Previous path | Current path |
|---|---|
| `demos/t1_repetition_baseline.py` | `demos/repetition_baseline.py` |
| `demos/t1_repetition_fixed.py` | `demos/repetition_guarded.py` |
| `demos/t2_termination_baseline.py` | `demos/termination_baseline.py` |
| `demos/t2_termination_fixed.py` | `demos/termination_state_controller.py` |
| `demos/t3_verification_baseline.py` | `demos/verification_baseline.py` |
| `demos/t3_verification_fixed.py` | `demos/verification_template_method.py` |
| `demos/step14_run_outcomes.py` | `demos/evaluate_deterministic_interventions.py` |
| `demos/step15_live_agent.py` | `demos/live_agent_experiment.py` |
| `demos/t1_live_comparison.py` | `demos/live_agent_pilot_comparison.py` |
| `demos/t1_live_agent_baseline.py` | `demos/legacy_agent_prototype.py` |
| `demos/test_t1_live_agent_mock.py` | `tests/test_legacy_agent_mock.py` |
| `demos/test_t1_live_local.py` | `tests/test_legacy_tool_execution.py` |
| `tests/test_step13_fixed_demos.py` | `tests/test_deterministic_interventions.py` |
| `tests/test_step15_harness.py` | `tests/test_live_agent_experiment.py` |
| `tests/test_step15_gemini_adapter.py` | `tests/test_gemini_live_adapter.py` |
| `tests/test_step15_live_comparison.py` | `tests/test_live_agent_pilot.py` |
| `llm_judge_pipeline_17_cases_updated.ipynb` | `github_issue_classification_historical.ipynb` |
| `llm_judge_pipeline_17_cases_updated_reviewed_FINAL.ipynb` | `github_issue_classification_reviewed.ipynb` |
| `simon_eight_case_category_labels.csv` | `additional_issue_labels_draft.csv` |
| `simon_eight_case_category_labels_reviewed.csv` | `additional_issue_labels_reviewed.csv` |
| `README_Simon_Njewa_Contribution.md` | `docs/additional_issue_analysis.md` |
| `STEP15_PILOT.md` | `docs/live_agent_pilot_protocol.md` |
| `STEP6_CHECKLIST.md` | `docs/history/classifier_evaluation_checklist.md` |
| `WORKFLOW_STATUS.md` | `docs/history/workflow_status.md` |

## Provenance and reproduction

- Historical result filenames, trace hashes, timestamps, JSON/CSV records and notebook outputs are unchanged.
- Notebook source cells and current source/documentation references use the new names.
- References inside older logs, provenance records and reproduction notes resolve through this map.
- Source hashes recorded in old protocols identify the original source at its original commit. Renamed source is not claimed to be byte-identical.
- Use the original run commit to reproduce an exact historical implementation; use this map for current navigation.
- The original upstream README content is retained in `docs/upstream/README.md`; the root README now describes the course project.
- No evaluation protocol, model output, trial score or fault fixture was changed by this cleanup.
- Legacy prototype scripts remain available for provenance, not as the Gemini live-run entry point.
- The paper and presentation still need their artifact references updated from this mapping.

## Intermediate local name

The original `llm_judge_pipeline_17_cases_updated.ipynb` was briefly named
`github_issue_classification_draft.ipynb` during cleanup. Its final current
name is `github_issue_classification_historical.ipynb`. This intermediate
name was not committed or pushed.

## Neutral technical identifiers and local branch names

See `docs/technical_name_map.csv` for the additional alias/variable cleanup.
The current local branch is `final-project`; the previous local classifier
branch was `ahmad/classifier-full-run`. The inactive local comparison branch
is now `archive/reference-comparison` (formerly `ahmad/step7-grok`).
No remote branch was renamed or deleted by the local cleanup. The upstream
still points to the existing shared branch until a coordinated remote update.

Current code aliases and reviewed-notebook variables use role-based names.
Contributor attribution, historical notebook source/outputs, previous-name maps,
Git commit authors and names embedded in immutable experiment provenance remain.
The reviewed extension notebook retains literal old run/export paths where
needed to load existing results; those are provenance identifiers rather than
new project naming. Generated contribution packages now use
`additional_issue_contribution` and `additional_issue_contribution.zip`.
