# Step 15: Gemini live-agent pilot

## Status

The shared runner now uses Gemini only. Offline integration and Gemini-wire
tests pass; no live API calls or behavioral experiment results exist yet.
The mock model's retries are programmed test inputs, not real-model evidence.

## What was reused

- The prototype prompt, tool declaration, scenario specification and expected lookup
  arguments are loaded from literal assignments in his original source with
  Python AST. His OpenAI module is not imported or executed by this runner.
- The repetition RepetitionContext, guard handlers, Running/Recovering/Completed/Failed
  states and deterministic lookup fixtures are reused directly.
- The contributor prototype and deterministic intervention files remain unchanged.
- `gemini_live_adapter.py` sends REST generateContent requests using only the
  Python standard library. No new provider SDK installation is required.
- The existing dotenv package is used only when an explicit live run starts.

## Offline checks

```powershell
python -m unittest discover -s tests -p test_live_agent_pilot.py -v
python -m unittest discover -s tests -p test_gemini_live_adapter.py -v
python demos/live_agent_pilot_comparison.py
```

The two test modules contain 25 offline tests. The final command exits without requesting an API
key, loading .env, or calling any provider. The classifier notebook is separate.

## Conditions and outcomes

Baseline and fixed runs share the same instructions, tool declarations, model,
fault schedule, six-call cap, 120-second nominal deadline, ten-model-request cap
and 2048 max output tokens per request. A final JSON answer contract is appended
equally to the prototype instructions. No temperature/thinking override is
assumed; provider defaults apply and the raw modelVersion is retained.

The baseline lets the model choose retries. The fixed mode routes proposed calls
through the repetition guard chain. After three identical no-progress executions the
next identical proposal is blocked; State-based recovery tries an available
fallback or records an explicit safe failure. Recovery is controller-driven,
not claimed to be a spontaneous model action. An available fallback is exposed
to both modes. Invalid/unknown tools and parallel call batches terminate with
explicit outcomes instead of silently executing extra actions.

After a tool succeeds, BOTH modes disable further tool calls and request a
final answer. Task success requires tool-supplied evidence and a final JSON
answer giving Friday. Lookup success, final-answer correctness, safe failure,
cap hits, API errors and repetition measurements remain separate. The guard
contains repetition, but can still harm a long transient-fault task; this known
Step 14 regression must remain in the interpretation.

## Gemini history, transport and limits

Complete raw model content is replayed in subsequent generateContent requests,
including thoughtSignature fields. Matching functionResponse names and IDs are
returned as user content. No OpenAI endpoint or API key is used. Raw Gemini
responses, finish reasons, usageMetadata and modelVersion are retained.

Gemini AUTO function calling does not guarantee exactly one call per response;
multiple calls are a recorded protocol outcome. After success the mode is NONE.
Do not interpret blocked, MAX_TOKENS or other incomplete responses as success.
HTTP errors such as 429 stop the batch; there are no automatic retries.

Requests are spaced at least 6.1 seconds apart by default across sequential
trials in this runner. This is a configurable local pacing choice, not a claim
about current project quota. Check actual model/project limits before the pilot.
Do not run the classifier or another live runner against the same quota at the
same time. This runner does not share the classifier's local quota ledger.

The remaining trial budget is applied to each HTTP operation, capped at 30
seconds. Pacing time counts against that request budget. Deadline checks run
before and after requests and before guarded actions. Transport timeout
semantics can overrun the nominal 120-second deadline: this is not an OS-level
hard wall-clock termination guarantee.

## Future live pilot (not executed)

Use the existing local GEMINI_API_KEY. Model priority is --model, GEMINI_MODEL,
then LLM_MODEL. No .env file or credential value needs to be shared or committed.
Confirm model availability and support for generateContent function calling
before making a live request. Do not guess a different model from examples.

Start with normal-task baseline/fixed runs to verify API compatibility:

```powershell
python demos/live_agent_pilot_comparison.py --live --scenarios normal --repeats 1
```

This is two pilot trials, not a completed experiment. It allows at most 20
model requests across the pair. No token bound is a monetary estimate: input
context, model pricing and quota also matter. An unexpected API error stops the
batch with partial and completed records retained.

Only after reviewing that pilot, run the fault scenarios with agreed quota:

```powershell
python demos/live_agent_pilot_comparison.py --live --scenarios normal transient_fault persistent_fault --repeats 1
```

That is six trials, at most 60 requests. The additional long_transient_fault
and persistent_fault_with_fallback scenarios are available through --scenarios
for later protocol checks. The final trial count requires a budget and pilot
review; one pair per scenario is not statistical evidence of improvement.

`saved_results/step15/<timestamp>/` receives a protocol, source hashes, recorded
order seed, schedule, model outputs/usage and per-trial checkpoints. Order within
each scenario pair is shuffled. Each trial has fresh conversation history.
Interrupted trials remain started/running; they are not automatically resent.
Deterministic Step 14 results stay separate from live baseline/fixed results.

If the actual baseline chooses not to repeat, report that finding. Do not force
the model's actions to manufacture repetition. Final conclusions and Step 16
independent teammate review remain outstanding.

## API references checked during implementation

- https://ai.google.dev/api/generate-content
- https://ai.google.dev/gemini-api/docs/function-calling

No live request has verified this model/account's actual endpoint compatibility.

## Compatibility pilot revision: explicit query identifier

The first live attempt (20261204T040849384136Z) received a model tool proposal
with query "project deadline", which the exact-match local fixture rejected.
Its second model request returned HTTP 503. It is an API-error trial, not
success or evidence that the repetition guard helped. The batch stopped.

The derived tool schema now restricts query to the enum ["project_deadline"]
and explicitly describes the required identifier, equally in baseline and
fixed tools. Contributor source files, task, faults and intervention are
unchanged. New protocol files record the actual revised schema. Preserve
this pilot separately; do not pool it into the later comparison.

## Answer-format scoring revision

Pilot 20261204T041125600460Z successfully retrieved Friday in both versions,
but returned valid JSON inside one Markdown code fence. The original bare-JSON
checker classified both as incorrect_or_missing_final_answer. The checker now
accepts either bare JSON or one complete JSON fence; it still rejects prose,
duplicate keys, missing/extra fields and wrong answers. The change applies
identically to baseline and fixed and is versioned json_or_single_fence_v2.

Original trial scores and raw responses are preserved. A separate
answer_format_review.json in that pilot folder records the post-hoc format
review, source hashes and reviewed successes. The bare-JSON formatting contract
was not met; correct task content and formatting compliance are distinguished.
No API calls were needed for the reanalysis. Future results record the scoring
version, answer format and bare_json_contract_met explicitly.
