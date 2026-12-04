"""Gemini generateContent transport and conversation adapter, with no SDK dependency.

The response-shaped objects are an internal interface for the shared experiment
loop, not requests to an OpenAI endpoint. Importing this file makes no requests.
"""
import copy
import json
import re
import time
import urllib.error
import urllib.request
import uuid
from types import SimpleNamespace as NS


class GeminiRequestError(RuntimeError):
    def __init__(self, status_code=None):
        super().__init__('Gemini request failed; inspect the recorded error type/status.')
        self.status_code = status_code


def post_json(url, payload, api_key, timeout):
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None
    request = urllib.request.Request(
        url, data=json.dumps(payload).encode('utf-8'),
        headers={'Content-Type': 'application/json', 'x-goog-api-key': api_key})
    try:
        with urllib.request.build_opener(NoRedirect).open(request, timeout=timeout) as response:
            return json.load(response)
    except urllib.error.HTTPError as error:
        # Do not expose headers, credentials or provider error bodies.
        raise GeminiRequestError(error.code) from None


def declarations(tools):
    result = []
    for tool in tools:
        schema = copy.deepcopy(tool['parameters'])
        schema.pop('additionalProperties', None)
        result.append({'name': tool['name'], 'description': tool['description'],
                       'parameters': schema})
    return result


class GeminiClient:
    """Single-threaded client; resets conversation on each new trial.

    Retains complete model content, including thoughtSignature fields, when
    sending history back. Function response name/id are matched to the prior
    functionCall. This is deliberately manual; no automatic function execution.
    """
    def __init__(self, api_key, *, transport=post_json, request_gap=6.1,
                 clock=time.monotonic, sleep=time.sleep):
        self.api_key = api_key
        self.transport = transport
        self.request_gap = request_gap
        self.clock, self.sleep = clock, sleep
        self.last_request = None
        self.history = []
        self.last_id = None
        self.pending = {}

    def with_options(self, *, timeout, max_retries):
        if max_retries != 0:
            raise ValueError('Automatic retries are disabled for this experiment')
        client = self
        class Bound:
            def __init__(self):
                self.responses = self
            def create(self, **kwargs):
                return client.generate(timeout=timeout, **kwargs)
        return Bound()

    def generate(self, *, model, instructions, input, tools, tool_choice,
                 max_output_tokens, parallel_tool_calls=False,
                 previous_response_id=None, timeout=30):
        model = model.removeprefix('models/')
        if not re.fullmatch(r'gemini-[A-Za-z0-9._-]+', model):
            raise ValueError('Expected a Gemini model identifier')
        if previous_response_id is None:
            self.history, self.pending = [], {}
            if not isinstance(input, str):
                raise ValueError('A new conversation requires a task string')
            self.history.append({'role': 'user', 'parts': [{'text': input}]})
        else:
            if previous_response_id != self.last_id:
                raise ValueError('Conversation identity mismatch')
            parts = []
            for item in input:
                call_id = item['call_id']
                call = self.pending.pop(call_id)
                response = {'name': call['name'], 'response': json.loads(item['output'])}
                if 'id' in call:
                    response['id'] = call['id']
                parts.append({'functionResponse': response})
            self.history.append({'role': 'user', 'parts': parts})
        if tool_choice not in ('auto', 'none'):
            raise ValueError('Unsupported function calling mode')
        payload = {
            'systemInstruction': {'parts': [{'text': instructions}]},
            'contents': copy.deepcopy(self.history),
            'tools': [{'functionDeclarations': declarations(tools)}],
            'toolConfig': {'functionCallingConfig': {'mode': tool_choice.upper()}},
            'generationConfig': {'maxOutputTokens': max_output_tokens},
        }
        # Gemini may still return multiple calls in AUTO mode. The shared loop
        # detects and records this as a protocol outcome instead of hiding it.
        started = self.clock()
        if self.last_request is not None:
            wait = max(0, self.request_gap - (started - self.last_request))
            if wait >= timeout:
                raise TimeoutError('Pacing would exhaust the request budget')
            if wait:
                self.sleep(wait)
        remaining = timeout - (self.clock() - started)
        if remaining <= 0:
            raise TimeoutError('Request deadline exhausted before dispatch')
        self.last_request = self.clock()
        raw = self.transport(
            f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
            payload, self.api_key, remaining)
        candidates = raw.get('candidates', [])
        complete = len(candidates) == 1 and candidates[0].get('finishReason') == 'STOP'
        content = candidates[0].get('content', {}) if len(candidates) == 1 else {}
        self.history.append(copy.deepcopy(content))
        self.last_id = raw.get('responseId') or ('local-' + uuid.uuid4().hex)
        output, texts = [], []
        for i, part in enumerate(content.get('parts', [])):
            if 'functionCall' in part:
                call = part['functionCall']
                local_id = f'{self.last_id}:{i}'
                self.pending[local_id] = copy.deepcopy(call)
                output.append(NS(type='function_call', name=call.get('name'),
                                 arguments=json.dumps(call.get('args')), call_id=local_id))
            elif 'text' in part and not part.get('thought', False):
                texts.append(part['text'])
        return NS(id=self.last_id, status='completed' if complete else 'incomplete',
                  output=output, output_text=''.join(texts),
                  usage=raw.get('usageMetadata'), raw_response=raw)
