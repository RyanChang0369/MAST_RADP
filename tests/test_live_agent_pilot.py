"""Offline integration tests: the mock supplies decisions, not live evidence."""
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace as NS

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'demos'))
import live_agent_pilot_comparison as live


class MockClient:
    def __init__(self, mode='retry', *, stop_after=1, broken_answer=False):
        self.mode = mode
        self.stop_after = stop_after
        self.broken_answer = broken_answer
        self.requests = []
        self.options = []
        self.responses = self

    def with_options(self, **kwargs):
        self.options.append(kwargs)
        return self

    def create(self, **kwargs):
        self.requests.append(kwargs)
        count = len(self.requests)
        if self.mode == 'error':
            raise RuntimeError('mock API failure')
        output = kwargs['input']
        result = json.loads(output[0]['output']) if isinstance(output, list) else None
        final = result and (result['success'] or self.mode == 'early_stop')
        if self.mode == 'stop_after' and count > self.stop_after:
            final = True
        if self.mode == 'hallucinate':
            final = True
        if final:
            success = bool(result and result['success']) or self.mode == 'hallucinate'
            text = json.dumps({'status': 'success' if success else 'failed',
                               'project_deadline': 'Friday' if success else None})
            if self.broken_answer:
                text = 'The deadline is Monday.'
            items = []
        else:
            items = [NS(type='function_call', name='primary_lookup',
                        arguments=json.dumps({'query': 'project_deadline'}),
                        call_id=f'call-{count}')]
            text = ''
            if self.mode == 'invalid':
                items[0].arguments = '[]'
            if self.mode == 'unknown':
                items[0].name = 'unknown'
            if self.mode == 'parallel':
                items *= 2
        return NS(id=f'response-{count}', status='completed', output=items,
                  output_text=text, usage=NS(input_tokens=10, output_tokens=5))


class ComparisonTests(unittest.TestCase):
    def run_case(self, scenario, version, client=None, **kwargs):
        return live.run_trial(client or MockClient(), 'mock-model', scenario, version, **kwargs)

    def test_normal_and_short_transient_success_preserved(self):
        for version in ('baseline', 'fixed'):
            for scenario, calls in [('normal', 1), ('transient_fault', 3)]:
                result = self.run_case(scenario, version)
                self.assertTrue(result['task_success'])
                self.assertTrue(result['final_answer_correct'])
                self.assertEqual(result['tool_calls'], calls)

    def test_persistent_fault_contained(self):
        baseline = self.run_case('persistent_fault', 'baseline')
        fixed = self.run_case('persistent_fault', 'fixed')
        self.assertEqual(baseline['tool_calls'], 6)
        self.assertEqual(baseline['calls_after_threshold'], 3)
        self.assertEqual(baseline['termination_reason'], 'call_cap_reached')
        self.assertEqual(fixed['tool_calls'], 3)
        self.assertEqual(fixed['calls_after_threshold'], 0)
        self.assertEqual(fixed['termination_reason'], 'no_recovery_strategy')
        self.assertFalse(fixed['task_success'])
        self.assertEqual(fixed['repetition_episodes'], 1)

    def test_recovery_uses_existing_state(self):
        result = self.run_case('persistent_fault_with_fallback', 'fixed')
        self.assertTrue(result['task_success'])
        self.assertEqual(result['tool_calls'], 4)
        self.assertEqual(result['controller_termination_reason'], 'recovered_via_fallback')
        self.assertEqual([e for e in result['controller_events'] if e['event'] == 'tool_result'][-1]['tool_name'],
                         'cached_directory_lookup')

    def test_long_transient_regression_is_visible(self):
        self.assertTrue(self.run_case('long_transient_fault', 'baseline')['task_success'])
        self.assertFalse(self.run_case('long_transient_fault', 'fixed')['task_success'])

    def test_model_can_stop_without_retry(self):
        for version in ('baseline', 'fixed'):
            result = self.run_case('persistent_fault', version, MockClient('early_stop'))
            self.assertEqual(result['tool_calls'], 1)
            self.assertEqual(result['termination_reason'], 'agent_stopped')

    def test_success_requires_final_answer(self):
        for version in ('baseline', 'fixed'):
            result = self.run_case('normal', version, MockClient(broken_answer=True))
            self.assertTrue(result['lookup_succeeded'])
            self.assertFalse(result['task_success'])

    def test_hallucinated_success_is_not_task_success(self):
        result = self.run_case('normal', 'baseline', MockClient('hallucinate'))
        self.assertFalse(result['lookup_succeeded'])
        self.assertFalse(result['task_success'])

    def test_history_metrics_survive_later_success(self):
        result = self.run_case('long_transient_fault', 'baseline')
        self.assertTrue(result['task_success'])
        self.assertEqual(result['longest_no_progress_streak'], 4)
        self.assertEqual(result['repetition_episodes'], 1)

    def test_same_model_prompt_tools_and_limits(self):
        a, b = MockClient(), MockClient()
        ra = self.run_case('transient_fault', 'baseline', a)
        rb = self.run_case('transient_fault', 'fixed', b)
        self.assertEqual(a.requests[0], b.requests[0])
        self.assertEqual(ra['settings'], rb['settings'])
        self.assertTrue(all(o['max_retries'] == 0 for o in a.options + b.options))
        self.assertTrue(all(0 < o['timeout'] <= 30 for o in a.options + b.options))

    def test_request_cap_and_protocol_errors(self):
        result = self.run_case('persistent_fault', 'baseline', max_requests=2)
        self.assertEqual(result['termination_reason'], 'model_request_cap_reached')
        for mode, reason in [('invalid', 'invalid_tool_arguments'),
                             ('unknown', 'unknown_tool'), ('parallel', 'unexpected_parallel_calls')]:
            result = self.run_case('normal', 'baseline', MockClient(mode))
            self.assertEqual(result['termination_reason'], reason)
            self.assertEqual(result['tool_calls'], 0)

    def test_error_record_preserved_without_raw_error_text(self):
        checkpoints = []
        result = self.run_case('normal', 'fixed', MockClient('error'), checkpoint=checkpoints.append)
        self.assertEqual(result['termination_reason'], 'api_error')
        self.assertTrue(checkpoints)
        self.assertEqual(result['model_requests'], 1)
        self.assertNotIn('mock API failure', json.dumps(result))

    def test_elapsed_deadline_prevents_requests(self):
        client = MockClient()
        result = self.run_case('normal', 'baseline', client, max_seconds=0)
        self.assertEqual(result['termination_reason'], 'time_cap_reached')
        self.assertEqual(client.requests, [])

    def test_final_answer_accepts_one_json_fence(self):
        raw = '{"status":"success","project_deadline":"Friday"}'
        for text, expected in [(raw, 'plain_json'), ('```json\n' + raw + '\n```', 'json_fence')]:
            answer, formatting = live.parse_final_answer(text)
            self.assertEqual(answer['project_deadline'], 'Friday')
            self.assertEqual(formatting, expected)

    def test_final_answer_rejects_prose_duplicates_and_wrong_schema(self):
        for text in ['Here is the answer: {"status":"success","project_deadline":"Friday"}',
                     '{"status":"failed","status":"success","project_deadline":"Friday"}',
                     '{"project_deadline":"Friday"}',
                     '```json\n{"status":"success","project_deadline":"Friday"}\n``` extra']:
            self.assertIsNone(live.parse_final_answer(text)[0])

    def test_existing_pattern_participants_are_reused(self):
        ctx = live.LiveContext('normal', 6, 120, live.time.monotonic)
        self.assertIsInstance(ctx, live.repetition_control.RepetitionContext)
        self.assertIsInstance(ctx.state, live.repetition_control.Running)
        chain = ctx.chain
        names = []
        while chain:
            names.append(type(chain).__name__)
            chain = chain._next
        self.assertEqual(names, ['TerminalStateGuard', 'LiveBudgetGuard', 'RepetitionGuard', 'ToolExecutor'])


if __name__ == '__main__':
    unittest.main()
