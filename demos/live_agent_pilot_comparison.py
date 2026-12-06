"""Step 15 pilot runner. No API calls unless --live is explicitly supplied.

Extends the initial model-driven loop with the repetition guard/state participants.
The original contributor files are not modified. Mock tests are not live evidence.
"""
import argparse
import ast
import hashlib
import json
import os
import random
import re
import time
from datetime import datetime, timezone
from pathlib import Path

from types import SimpleNamespace
from gemini_live_adapter import GeminiClient

# Reuse the prototype static experiment specification without importing his OpenAI
# module, constructing a client, loading secrets or requiring the OpenAI SDK.
PROTOTYPE_SOURCE = Path(__file__).resolve().with_name('legacy_agent_prototype.py')
_source_tree = ast.parse(PROTOTYPE_SOURCE.read_text(encoding='utf-8'))
_spec = {}
for _statement in _source_tree.body:
    if isinstance(_statement, ast.Assign):
        for _target in _statement.targets:
            if isinstance(_target, ast.Name) and _target.id in {
                'SCENARIOS', 'LOOKUP_ARGUMENTS', 'TOOLS', 'AGENT_INSTRUCTIONS'
            }:
                _spec[_target.id] = ast.literal_eval(_statement.value)
if set(_spec) != {'SCENARIOS', 'LOOKUP_ARGUMENTS', 'TOOLS', 'AGENT_INSTRUCTIONS'}:
    raise RuntimeError("Prototype experiment specification changed; review mapping")
experiment_spec = SimpleNamespace(**_spec, __file__=str(PROTOTYPE_SOURCE))
import repetition_guarded as repetition_control

ROOT = Path(__file__).resolve().parents[1]
SCENARIOS = {
    **{name: (item['failures_before_success'], False)
       for name, item in experiment_spec.SCENARIOS.items()},
    'long_transient_fault': (4, False),
    'persistent_fault_with_fallback': (None, True),
}
INSTRUCTIONS = experiment_spec.AGENT_INSTRUCTIONS + '''
When finished, return only a JSON object with fields "status" and
"project_deadline". Use status "success" and the retrieved deadline only
if a tool supplied it. Otherwise use status "failed" and project_deadline null.
If available, cached_directory_lookup is an alternative lookup source.
'''


class LiveBudgetGuard(repetition_control.Handler):
    """Same budget checks as the repetition guard, configured for network latency."""
    def handle(self, request, context):
        if context.calls >= context.max_calls:
            return repetition_control.Decision(False, 'call_cap_reached', type(self).__name__)
        if context.elapsed() >= context.max_seconds:
            return repetition_control.Decision(False, 'time_cap_reached', type(self).__name__)
        return super().handle(request, context)


class LiveContext(repetition_control.RepetitionContext):
    def __init__(self, scenario, max_calls, max_seconds, clock):
        failures, fallback = SCENARIOS[scenario]
        super().__init__(repetition_control.lookup_fixture(failures, fallback))
        self.clock = clock
        self.started = clock()
        self.max_calls, self.max_seconds = max_calls, max_seconds
        self.pending = self.primary_request()
        head = repetition_control.TerminalStateGuard()
        head.set_next(LiveBudgetGuard()).set_next(
            repetition_control.RepetitionGuard()).set_next(repetition_control.ToolExecutor())
        self.chain = head

    def elapsed(self):
        return self.clock() - self.started

    def primary_request(self):
        return getattr(self, 'pending', None) or super().primary_request()

    def execute(self, request):
        # Reuse the original execution/history implementation. Only its local
        # fixture function is adapted to validate the model's actual arguments.
        primary, fallback = self.fixture['primary'], self.fixture['fallback']
        valid = request.arguments == experiment_spec.LOOKUP_ARGUMENTS
        try:
            if not valid:
                self.fixture['primary'] = lambda _: (None, 'invalid_lookup_arguments')
                if fallback:
                    self.fixture['fallback'] = lambda: (None, 'invalid_lookup_arguments')
            super().execute(request)
        finally:
            self.fixture['primary'], self.fixture['fallback'] = primary, fallback


def tool_definitions(fallback_available):
    tools = json.loads(json.dumps(experiment_spec.TOOLS))
    # Both versions use the same explicit task schema. The local fixture
    # accepts a canonical query identifier, not an arbitrary search phrase.
    query = tools[0]['parameters']['properties']['query']
    query['enum'] = ['project_deadline']
    query['description'] = 'Use the exact query identifier project_deadline.'
    if fallback_available:
        alternative = json.loads(json.dumps(tools[0]))
        alternative['name'] = 'cached_directory_lookup'
        alternative['description'] = 'Retrieve the deadline from an alternative cached source.'
        tools.append(alternative)
    return tools


def as_dict(value):
    if value is None:
        return None
    if isinstance(value, dict):
        return value
    return value.model_dump(mode='json') if hasattr(value, 'model_dump') else dict(vars(value))


def parse_final_answer(text):
    """Accept bare JSON or exactly one JSON code fence, never prose extraction."""
    if not isinstance(text, str):
        return None, 'invalid'
    candidate = text.strip()
    formatting = 'plain_json'
    fence = re.fullmatch(r"```(?:json)?\s*\n(.*?)\n```", candidate, re.DOTALL)
    if fence:
        candidate = fence.group(1).strip()
        formatting = 'json_fence'

    def unique_fields(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError('Duplicate final-answer field')
            result[key] = value
        return result
    try:
        answer = json.loads(candidate, object_pairs_hook=unique_fields)
    except (ValueError, TypeError):
        return None, 'invalid'
    if not isinstance(answer, dict) or set(answer) != {'status', 'project_deadline'}:
        return None, 'invalid'
    return answer, formatting


def run_trial(client, model, scenario, version, *, max_calls=6,
              max_seconds=120, max_requests=10, request_timeout=30,
              max_output_tokens=2048, clock=time.monotonic, checkpoint=None):
    if version not in ('baseline', 'fixed'):
        raise ValueError('Unknown version')
    context = LiveContext(scenario, max_calls, max_seconds, clock)
    tools = tool_definitions(SCENARIOS[scenario][1])
    events, model_records = [], []
    previous_id = None
    next_input = 'Find the project deadline using the available lookup tools.'
    reason, final_text = None, None
    lookup_succeeded = False
    requests = 0

    def record(event, **details):
        events.append({'sequence': len(events) + 1, 'event': event,
                       'elapsed_seconds': context.elapsed(), **details})
        if checkpoint:
            checkpoint({'scenario': scenario, 'version': version,
                        'model': model, 'events': events,
                        'model_records': model_records, 'controller_events': context.events})

    while reason is None:
        remaining = max_seconds - context.elapsed()
        if remaining <= 0:
            reason = 'time_cap_reached'
            break
        if requests >= max_requests:
            reason = 'model_request_cap_reached'
            break
        if context.calls >= max_calls and not lookup_succeeded:
            reason = 'call_cap_reached'
            break
        kwargs = dict(model=model, instructions=INSTRUCTIONS, input=next_input,
                      tools=tools, parallel_tool_calls=False,
                      tool_choice='none' if lookup_succeeded else 'auto',
                      max_output_tokens=max_output_tokens)
        if previous_id:
            kwargs['previous_response_id'] = previous_id
        requests += 1
        record('model_request', request_number=requests,
               tool_choice=kwargs['tool_choice'], timeout=min(request_timeout, remaining))
        try:
            # Disable SDK retries; HTTP operation timeout plus deadline checks.
            bounded = client.with_options(timeout=min(request_timeout, remaining), max_retries=0)
            response = bounded.responses.create(**kwargs)
        except Exception as error:
            reason = 'api_error'
            record('api_error', error_type=type(error).__name__,
                   http_status=getattr(error, 'status_code', None))
            break
        calls = [item for item in response.output if item.type == 'function_call']
        model_records.append({
            'response_id': response.id, 'status': getattr(response, 'status', None),
            'usage': as_dict(getattr(response, 'usage', None)),
            'output': [as_dict(item) for item in response.output],
            'output_text': response.output_text,
            'raw_provider_response': getattr(response, 'raw_response', None),
        })
        record('model_response', response_id=response.id)
        if context.elapsed() >= max_seconds:
            reason = 'time_cap_reached'
            break
        if getattr(response, 'status', 'completed') != 'completed':
            reason = 'incomplete_model_response'
            break
        if not calls:
            final_text = response.output_text
            reason = 'agent_final_response'
            break
        # Reject unexpected parallel batches instead of biasing the controller
        # by silently running several requests from a stale model observation.
        if len(calls) != 1:
            reason = 'unexpected_parallel_calls'
            break
        call = calls[0]
        if lookup_succeeded:
            reason = 'tool_call_after_lookup_completion'
            break
        allowed_names = {t['name'] for t in tools}
        try:
            arguments = json.loads(call.arguments)
            if not isinstance(arguments, dict):
                raise ValueError('Arguments must be an object')
        except (ValueError, TypeError):
            reason = 'invalid_tool_arguments'
            record('protocol_error', reason=reason)
            break
        if call.name not in allowed_names:
            reason = 'unknown_tool'
            break
        request = repetition_control.CallRequest(call.name, arguments)
        before = context.calls
        context.pending = request
        record('tool_proposed', tool_name=call.name, normalized_arguments=request.normalized)
        if version == 'fixed':
            # Running delegates through the guard chain. Recovering either
            # invokes the same available fallback or enters Failed.
            context.state.step(context)
            if isinstance(context.state, repetition_control.Recovering):
                record('intervention_triggered', reason='repetition_without_progress')
                context.state.step(context)
            if isinstance(context.state, repetition_control.Failed):
                reason = context.termination_reason
                break
        else:
            decision = LiveBudgetGuard().handle(request, context)
            if not decision.allowed:
                reason = decision.reason
                break
            context.execute(request)
        lookup_succeeded = lookup_succeeded or context.postcondition_met()
        result = {'success': context.postcondition_met(),
                  'output': context.last_output, 'error': context.last_error}
        record('tool_outcome', executed_calls=context.calls - before,
               lookup_succeeded=lookup_succeeded, result=result)
        next_input = [{'type': 'function_call_output', 'call_id': call.call_id,
                       'output': json.dumps(result)}]
        previous_id = response.id

    answer, answer_format = parse_final_answer(final_text)
    final_answer_correct = (isinstance(answer, dict)
                            and answer.get('status') == 'success'
                            and answer.get('project_deadline') == 'Friday')
    success = lookup_succeeded and final_answer_correct
    if reason == 'agent_final_response':
        reason = 'task_completed' if success else (
            'incorrect_or_missing_final_answer' if lookup_succeeded else 'agent_stopped')
    tool_events = [e for e in context.events if e['event'] == 'tool_result']
    streak = after_threshold = episodes = longest = 0
    previous_key = None
    for event in tool_events:
        key = (event['tool_name'], event['normalized_arguments'])
        if key != previous_key:
            streak = 0
        if streak >= repetition_control.REPETITION_THRESHOLD:
            after_threshold += 1
        streak = 0 if event['made_progress'] else streak + 1
        episodes += int(streak == repetition_control.REPETITION_THRESHOLD)
        longest = max(longest, streak)
        previous_key = key
    record('trial_terminated', reason=reason, task_success=success)
    return {
        'scenario': scenario, 'version': version, 'model': model, 'provider': 'Gemini',
        'task_success': success, 'lookup_succeeded': lookup_succeeded,
        'final_answer_correct': final_answer_correct, 'final_response': final_text,
        'answer_format': answer_format, 'bare_json_contract_met': answer_format == 'plain_json',
        'answer_scoring_version': 'json_or_single_fence_v2',
        'termination_reason': reason, 'controller_termination_reason': context.termination_reason,
        'tool_calls': context.calls, 'model_requests': requests,
        'repetition_episodes': episodes, 'longest_no_progress_streak': longest,
        'calls_after_threshold': after_threshold,
        'elapsed_seconds': context.elapsed(), 'events': events,
        'controller_events': context.events, 'model_records': model_records,
        'settings': {'max_calls': max_calls, 'max_seconds': max_seconds,
                     'max_requests': max_requests, 'request_timeout': request_timeout,
                     'max_output_tokens': max_output_tokens,
                     'repetition_threshold': repetition_control.REPETITION_THRESHOLD,
                     'failures_before_success': SCENARIOS[scenario][0],
                     'fallback_available': SCENARIOS[scenario][1],
                     'parallel_batches': 'reject', 'automatic_retries': 0},
    }


def atomic_json(path, data):
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(data, indent=2), encoding='utf-8')
    temp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live', action='store_true', help='Explicitly allow billable requests')
    parser.add_argument('--model', default=None)
    parser.add_argument('--request-gap', type=float, default=6.1)
    parser.add_argument('--repeats', type=int, default=1)
    parser.add_argument('--order-seed', type=int, default=15)
    parser.add_argument('--scenarios', nargs='+', choices=list(SCENARIOS),
                        default=['normal', 'transient_fault', 'persistent_fault'])
    args = parser.parse_args()
    if not args.live:
        parser.exit(0, 'Offline by default. Run the mock tests; use --live only for an approved pilot.\n')
    if not 1 <= args.repeats <= 20:
        parser.error('repeats must be between 1 and 20')
    from dotenv import load_dotenv
    load_dotenv(ROOT / '.env', override=False)
    model = args.model or os.getenv('GEMINI_MODEL') or os.getenv('LLM_MODEL')
    if not model or model == 'to_be_selected':
        parser.error('Set GEMINI_MODEL, LLM_MODEL or --model before a live run')
    api_key = os.getenv('GEMINI_API_KEY')
    if not api_key or api_key == 'your_gemini_api_key_here':
        parser.error('Configure GEMINI_API_KEY locally before a live run')
    if args.request_gap < 0:
        parser.error('request-gap must be nonnegative')
    client = GeminiClient(api_key, request_gap=args.request_gap)
    import sys
    folder = ROOT / 'saved_results' / 'step15' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
    folder.mkdir(parents=True)
    schedule = []
    rng = random.Random(args.order_seed)
    for repeat in range(args.repeats):
        for scenario in args.scenarios:
            versions = ['baseline', 'fixed']
            rng.shuffle(versions)
            schedule.extend({'pair': repeat, 'scenario': scenario, 'version': v} for v in versions)
    atomic_json(folder / 'protocol.json', {
        'stage': 'pilot' if args.repeats == 1 else 'trial_batch',
        'answer_scoring_version': 'json_or_single_fence_v2',
        'model': model, 'order_seed': args.order_seed, 'schedule': schedule,
        'instructions': INSTRUCTIONS, 'tools_without_fallback': tool_definitions(False),
        'tools_with_fallback': tool_definitions(True),
        'python': sys.version, 'provider': 'Gemini', 'transport': 'stdlib REST generateContent',
        'request_gap_seconds': args.request_gap,
        'adapter_sha256': hashlib.sha256(Path(__file__).with_name('gemini_live_adapter.py').read_bytes()).hexdigest(),
        'source_sha256': {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in [Path(__file__), Path(experiment_spec.__file__), Path(repetition_control.__file__),
                                    Path(repetition_control.baseline.__file__)]},
        'limits': {'tool_calls': 6, 'requests_per_trial': 10,
                   'max_output_tokens_per_request': 2048, 'seconds_per_trial': 120,
                   'http_operation_timeout_seconds': 30, 'automatic_retries': 0},
    })
    results = []
    for i, trial in enumerate(schedule):
        path = folder / f'trial_{i:03d}.json'
        atomic_json(path, {'status': 'started', **trial})
        result = run_trial(client, model, trial['scenario'], trial['version'],
                           checkpoint=lambda partial: atomic_json(path, {'status': 'running', **trial, **partial}))
        atomic_json(path, {'status': 'finished', **trial, **result})
        results.append({**trial, **result})
        atomic_json(folder / 'results.json', results)
        print(trial, result['termination_reason'], 'success=', result['task_success'])
        if result['termination_reason'] == 'api_error':
            print('Stopped batch after API error; completed and partial records are preserved.')
            break
    print('Saved:', folder)


if __name__ == '__main__':
    main()
