# From Failure to Fix

Extending the MAST Multi-Agent Failure Taxonomy with Design-Pattern-Based Remediation.
This CIS 566 course project builds on the original MAST repository and dataset.
It adds diagnostic processing, a reviewed issue sample, deterministic baseline/
intervention comparisons, and two separate Gemini live-agent investigations.
The upstream research is credited below; this project does not claim authorship
of its taxonomy, source traces or original annotation resources.

All final code, notebooks, results and logs are on the `final-project` branch.
The final report and presentation describe the same results as this repository.

**Team:** Husnaa Anwar Khan, Ahmad Jayeb, Simon Njewa and Ryan Chang
(University of Michigan–Dearborn, CIS 566: Software Architecture and Design Patterns).

## Project links

- GitHub repository (final branch): https://github.com/RyanChang0369/MAST_RADP/tree/final-project
- Final report (Overleaf): https://www.overleaf.com/project/6ada69c36c5da9bb3a7d5022

## Results at a glance

| Part | Result |
|---|---|
| Diagnostic classifier (Gemini, development set) | 480 completed responses, 349 valid (72.7%). 728 development and 323 held-out traces not classified. Low recall; labels used only as supporting evidence. |
| GitHub issue review | 17 cases (6 AutoGen, 6 CrewAI, 5 LangGraph), 238 reviewed case–category decisions. |
| Deterministic demonstrations | 14 matched scenarios. Baselines failed in 7; the fixed versions removed all 7 failures and kept normal behavior. One regression (T1 long transient fault) and one deliberate trade-off (T3 rejects when the validator crashes). |
| Live-agent experiment | 54 trials (two 12-trial pilots and a 30-trial main run). No repetition events, so a live benefit of the T1 fix could not be measured. |

## Design patterns and where they are implemented

| Target (MAST category) | Pattern | Fixed version | Baseline |
|---|---|---|---|
| T1 Step repetition | Chain of Responsibility with State-based recovery | `demos/repetition_guarded.py` | `demos/repetition_baseline.py` |
| T2 Termination | State | `demos/termination_state_controller.py` | `demos/termination_baseline.py` |
| T3 Verification | Template Method | `demos/verification_template_method.py` | `demos/verification_baseline.py` |

The UML class diagrams of the three fixes are in the final report (Fig. 2).

## Repository navigation

| Purpose | Location |
|---|---|
| Main diagnostic notebook and project analysis | `llm_judge_pipeline.ipynb` |
| Versioned classifier implementation | `gemini_workflow.py` |
| Reviewed additional GitHub issue notebook | `github_issue_classification_reviewed.ipynb` |
| Earlier issue notebook (historical draft) | `github_issue_classification_historical.ipynb` |
| Final additional eight-case review | `additional_issue_labels_reviewed.csv` |
| Earlier labels (historical draft, not scoring input) | `additional_issue_labels_draft.csv` |
| Seventeen-case issue inventory | `data/step8/github_cases.json` |
| Deterministic demonstrations | `demos/repetition_*`, `demos/termination_*`, `demos/verification_*` |
| Deterministic paired evaluation | `demos/evaluate_deterministic_interventions.py` |
| Primary live-agent experiment | `demos/live_agent_experiment.py` |
| Separate live-agent pilot comparison | `demos/live_agent_pilot_comparison.py` |
| Gemini pilot transport | `demos/gemini_live_adapter.py` |
| Offline tests | `tests/` |
| Saved experiments and provenance | `saved_results/` |
| Previous-to-current filenames | [docs/filename_map.md](docs/filename_map.md) |
| Machine-readable filename map | [docs/filename_map.csv](docs/filename_map.csv) |

The main notebook remains the canonical workflow. Draft notebooks and label files
are preserved to distinguish earlier work from the reviewed issue export.
Historic classifier status notes are in `docs/history/`; their checkpoint counts
and instructions are not statements of current project status.

## Setup

Use Python 3.11 and the repository's `requirements.txt`. From the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

If an existing project environment works, use it rather than recreating it.
Dependencies are pinned in the supplied requirements; environment reproduction
also depends on those package versions being available for the target platform.

## Offline verification

With the project environment active, run from the repository root:

```powershell
python -m unittest discover -s tests -v
```

The deterministic suite (`tests/test_deterministic_interventions.py`) contains
the 15 regression tests reported in the paper. These checks use local fixtures or mock clients; they do not make live model
requests. They can restore missing historical source witnesses from the frozen,
hash-verified sources embedded in `gemini_workflow.py`. This restoration does not
download datasets or recreate model results. Existing differing witness files
are reported, not silently overwritten.

Useful focused commands:

```powershell
python -m unittest discover -s tests -p test_deterministic_interventions.py -v
python -m unittest discover -s tests -p test_live_agent_experiment.py -v
python -m unittest discover -s tests -p test_live_agent_pilot.py -v
python -m unittest discover -s tests -p test_gemini_live_adapter.py -v
python demos/live_agent_experiment.py selftest
python demos/live_agent_pilot_comparison.py
```

The final command exits offline unless `--live` is explicitly supplied.
`demos/legacy_agent_prototype.py` is a preserved initial prototype, not the
Gemini experiment entry point. Its standalone checks are available as
`tests/test_legacy_agent_mock.py` and `tests/test_legacy_tool_execution.py`.

## Deterministic demonstrations

```powershell
python demos/evaluate_deterministic_interventions.py
```

This runs the matched local cases, checks outcomes and creates a new timestamped
Step 14 result folder. No API key or network is required. Individual scripts can
also be run directly:

```powershell
python demos/repetition_baseline.py
python demos/repetition_guarded.py
python demos/termination_baseline.py
python demos/termination_state_controller.py
python demos/verification_baseline.py
python demos/verification_template_method.py
```

Repetition uses Chain of Responsibility with State-based recovery; termination
uses State; verification uses Template Method. Containment is not task success:
the repetition guard has a documented longer-transient-fault regression, and a
validator failure produces a deliberate fail-closed rejection.

## Inspect existing live results

The primary experiment and separate pilot both use Gemini but have different
tasks, settings and recovery protocols. Do not pool them as one experiment.

Primary experiment:

- `saved_results/step15/pilot_20261203T223740Z/`: 12 pilot trials, protocol v1.
- `saved_results/step15/pilot_20261203T230149Z/`: 12 pilot trials, protocol v2.
- `saved_results/step15/main_20261203T230824Z/`: 30 main trials.
- Total: 54 trials, including the two pilots. The main run alone has 30.

Separate pilot comparison:

- `saved_results/step15/20261204T040849384136Z/`: one API-error attempt.
- `saved_results/step15/20261204T041125600460Z/`: two normal-case trials;
  `answer_format_review.json` preserves a separate post-hoc review of the
  original bare-JSON scoring, accepting a single JSON fence.
- `saved_results/step15/20261204T041400659470Z/`: four fault-case trials.
- Total: seven recorded attempts, six without an API error.

No repetition event or guard activation was observed in these recorded live
runs. This does not establish a live improvement from the intervention.
Mock outcomes are software tests, not additional live observations.

Existing primary results can be reanalyzed without API calls:

```powershell
python demos/live_agent_experiment.py analyze --experiment main_20261203T230824Z
```

This rewrites derived analysis files for that folder. Inspect raw trial JSON or
the existing tables directly when you only need a read-only review.

## Live execution is separate

Both live entry points consume Gemini project quota. Use local `GEMINI_API_KEY`
configuration; never commit credentials, `.env` files or virtual environments.
Review the current API limits and experiment plan before starting requests.
Do not run multiple experiments or the classifier against shared quota at once.

- Primary runner: `python demos/live_agent_experiment.py --help`.
  Its `pilot` and `main` subcommands are LIVE, not offline tests.
- Separate runner: `python demos/live_agent_pilot_comparison.py --help`.
  It requires `--live` for requests. See [the pilot protocol](docs/live_agent_pilot_protocol.md).

The classifier notebook has its own setup and request controls. Some setup cells
may download the pinned public dataset when missing. Keep inference flags off
when inspecting saved results; do not use Run All as an instruction to start
new model evaluations. Classifier coverage and human-reference validation remain
partial, as documented in the paper and saved records.

## Artifact names and historical integrity

The [filename map](docs/filename_map.md) records all 24 renamed source/documents.
Active imports, notebook source cells, tests and current instructions use the new
paths. Raw results, recorded source hashes, timestamps, trace identities and
historical notebook outputs retain their original values. Use the map when
following older artifact references. The original run commit remains the source
of truth for exact historical reproduction.

## Upstream research and attribution

This repository is derived from the MAST project accompanying *Why Do
Multi-Agent LLM Systems Fail?* by Cemri et al. (2025).

- Paper: https://arxiv.org/abs/2503.13657
- Original repository: https://github.com/multi-agent-systems-failure-taxonomy/MAST
- Dataset used by this project: https://huggingface.co/datasets/mcemri/MAST-Data
  (pinned revision `95118ac951421753cf1deb87ddea3b01e693c41b`, as downloaded by `gemini_workflow.py`)
- Upstream repository description and citation: [docs/upstream/README.md](docs/upstream/README.md)

Original assets, source traces and annotation resources retain their upstream
attribution. The root README describes the course project's additions rather
than presenting the original MAST study as work performed by this team.
