"""Gemini wire-format tests using an injected offline HTTP transport."""
import copy
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'demos'))
import live_agent_pilot_comparison as live
from gemini_live_adapter import GeminiClient, GeminiRequestError


class MockGeminiTransport:
    def __init__(self, *, finish='STOP', empty=False, error=False):
        self.requests = []
        self.finish, self.empty, self.error = finish, empty, error

    def __call__(self, url, payload, key, timeout):
        self.requests.append((url, copy.deepcopy(payload), timeout))
        if self.error:
            raise GeminiRequestError(429)
        if self.empty:
            return {'promptFeedback': {'blockReason': 'SAFETY'}}
        last = payload['contents'][-1]['parts'][0]
        result = last.get('functionResponse', {}).get('response')
        if result and result['success']:
            parts = [{'thought': True, 'text': 'not a final answer'},
                     {'text': json.dumps({'status': 'success', 'project_deadline': 'Friday'})}]
        else:
            parts = [{'thoughtSignature': 'mock-signature',
                      'functionCall': {'id': 'provider-call-id', 'name': 'primary_lookup',
                                       'args': {'query': 'project_deadline'}}}]
        return {'responseId': f'gemini-{len(self.requests)}',
                'modelVersion': 'mock-gemini-version',
                'usageMetadata': {'promptTokenCount': 100, 'candidatesTokenCount': 10},
                'candidates': [{'finishReason': self.finish,
                                'content': {'role': 'model', 'parts': parts}}]}


class GeminiAdapterTests(unittest.TestCase):
    def client(self, transport):
        return GeminiClient('offline-fake-key', transport=transport, request_gap=0)

    def trial(self, scenario, version, transport=None):
        transport = transport or MockGeminiTransport()
        result = live.run_trial(self.client(transport), 'gemini-mock', scenario, version)
        return result, transport

    def test_gemini_end_to_end_normal_and_transient(self):
        for version in ['baseline', 'fixed']:
            for scenario, calls in [('normal', 1), ('transient_fault', 3)]:
                result, _ = self.trial(scenario, version)
                self.assertTrue(result['task_success'])
                self.assertEqual(result['tool_calls'], calls)
                self.assertEqual(result['provider'], 'Gemini')

    def test_gemini_end_to_end_persistent_and_recovery(self):
        baseline, _ = self.trial('persistent_fault', 'baseline')
        fixed, _ = self.trial('persistent_fault', 'fixed')
        recovered, _ = self.trial('persistent_fault_with_fallback', 'fixed')
        self.assertEqual(baseline['calls_after_threshold'], 3)
        self.assertEqual(fixed['calls_after_threshold'], 0)
        self.assertEqual(fixed['tool_calls'], 3)
        self.assertEqual(fixed['termination_reason'], 'no_recovery_strategy')
        self.assertTrue(recovered['task_success'])

    def test_model_parts_signatures_and_function_ids_preserved(self):
        _, transport = self.trial('transient_fault', 'baseline')
        contents = transport.requests[1][1]['contents']
        self.assertEqual(contents[1]['parts'][0]['thoughtSignature'], 'mock-signature')
        response = contents[2]['parts'][0]['functionResponse']
        self.assertEqual(response['id'], 'provider-call-id')
        self.assertEqual(response['name'], 'primary_lookup')
        self.assertFalse(response['response']['success'])

    def test_rest_endpoint_and_payload(self):
        _, transport = self.trial('normal', 'baseline')
        url, payload, timeout = transport.requests[0]
        self.assertEqual(url, 'https://generativelanguage.googleapis.com/v1beta/models/gemini-mock:generateContent')
        self.assertEqual(payload['toolConfig']['functionCallingConfig']['mode'], 'AUTO')
        self.assertEqual(transport.requests[1][1]['toolConfig']['functionCallingConfig']['mode'], 'NONE')
        declarations = payload['tools'][0]['functionDeclarations']
        self.assertEqual(declarations[0]['name'], 'primary_lookup')
        self.assertNotIn('strict', declarations[0])
        self.assertNotIn('additionalProperties', declarations[0]['parameters'])
        self.assertNotIn('offline-fake-key', json.dumps(payload))
        self.assertGreater(timeout, 0)

    def test_query_identifier_is_explicit_for_both_tools(self):
        for tool in live.tool_definitions(True):
            self.assertEqual(tool['parameters']['properties']['query']['enum'],
                             ['project_deadline'])

    def test_token_usage_and_raw_response_logged(self):
        result, _ = self.trial('normal', 'fixed')
        record = result['model_records'][0]
        self.assertEqual(record['usage']['promptTokenCount'], 100)
        self.assertEqual(record['raw_provider_response']['modelVersion'], 'mock-gemini-version')

    def test_truncated_and_blocked_responses_not_success(self):
        for transport in [MockGeminiTransport(finish='MAX_TOKENS'), MockGeminiTransport(empty=True)]:
            result, _ = self.trial('normal', 'fixed', transport)
            self.assertFalse(result['task_success'])
            self.assertEqual(result['termination_reason'], 'incomplete_model_response')
            self.assertEqual(result['tool_calls'], 0)

    def test_quota_error_is_logged_once_without_retry(self):
        result, transport = self.trial('normal', 'fixed', MockGeminiTransport(error=True))
        self.assertEqual(result['termination_reason'], 'api_error')
        self.assertEqual(len(transport.requests), 1)
        error = next(e for e in result['events'] if e['event'] == 'api_error')
        self.assertEqual(error['http_status'], 429)

    def test_history_resets_for_new_trial(self):
        transport = MockGeminiTransport()
        client = self.client(transport)
        for _ in range(2):
            live.run_trial(client, 'gemini-mock', 'normal', 'baseline')
        self.assertEqual(len(transport.requests[2][1]['contents']), 1)

    def test_pacing_counts_against_request_deadline(self):
        transport = MockGeminiTransport()
        client = GeminiClient('offline-key', transport=transport, request_gap=6,
                              clock=lambda: 0, sleep=lambda _: self.fail('Must not sleep beyond budget'))
        client.last_request = 0
        result = live.run_trial(client, 'gemini-mock', 'normal', 'baseline', request_timeout=1)
        self.assertEqual(result['termination_reason'], 'api_error')
        self.assertEqual(transport.requests, [])


if __name__ == '__main__':
    unittest.main()
