import io
import json

import pytest

from evaluations.cost import estimated_cost
from guide.llm import kimi
from guide.rag.answer import complete_with_kimi
from guide.rag.screening import prepare_question_with_kimi
from guide.llm.prompts import SCREENING_PROMPT, SYSTEM_PROMPT


def test_provider_reports_usage_without_changing_answer(monkeypatch):
    provider_response = {'choices': [{'message': {'content': '{"status":"insufficient","answer":"Não sei.","citations":[]}'}}], 'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'prompt_tokens_details': {'cached_tokens': 2, 'cache_write_tokens': 3}}}
    recorded = []
    monkeypatch.setattr('guide.llm.kimi.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(provider_response).encode()))
    answer = complete_with_kimi('test-key', 'Pergunta?', [], recorded.append)
    assert answer['status'] == 'insufficient'
    assert str(estimated_cost(recorded[0])) == '0.0000664'


@pytest.mark.parametrize('returned, expected', [('Who carried the Ring?', 'Who carried the Ring?'), ('  Who carried it?  ', 'Who carried it?')])
def test_translation_returns_english_question(monkeypatch, returned, expected):
    payload = {'choices': [{'message': {'content': json.dumps({'decision': 'allow', 'question': returned})}}]}
    monkeypatch.setattr('guide.llm.kimi.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    assert prepare_question_with_kimi('test-key', 'Quem levou o Anel?') == {'decision': 'allow', 'question': expected}


def test_translation_rejects_empty_response(monkeypatch):
    payload = {'choices': [{'message': {'content': '{"decision":"allow","question":" "}'}}]}
    monkeypatch.setattr('guide.llm.kimi.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    with pytest.raises(ValueError):
        prepare_question_with_kimi('test-key', 'Quem?')


@pytest.mark.parametrize('decision', ['off_topic', 'injection', 'unclear'])
def test_screening_accepts_known_refusals(monkeypatch, decision):
    payload = {'choices': [{'message': {'content': json.dumps({'decision': decision, 'question': None})}}]}
    monkeypatch.setattr('guide.llm.kimi.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    assert prepare_question_with_kimi('test-key', 'Pergunta?') == {'decision': decision, 'question': None}


@pytest.mark.parametrize('body', [{'decision': 'unknown', 'question': None}, {'decision': 'injection', 'question': 'bad'}, {'question': 'Who?'}])
def test_screening_rejects_malformed_decisions(monkeypatch, body):
    payload = {'choices': [{'message': {'content': json.dumps(body)}}]}
    monkeypatch.setattr('guide.llm.kimi.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    with pytest.raises(ValueError):
        prepare_question_with_kimi('test-key', 'Pergunta?')


def test_kimi_requests_preserve_the_original_contract_and_usage(monkeypatch):
    from langsmith.utils import tracing_is_enabled

    monkeypatch.setenv('LANGSMITH_TRACING', 'true')
    question = 'Quem é {Frodo}?'
    context = [{'source': 0, 'title': 'Example', 'text': 'A {hobbit}.'}]
    requests = []
    usage = []

    def send(request, timeout):
        assert not tracing_is_enabled()
        assert timeout == 90
        assert request.full_url == 'https://api.moonshot.ai/v1/chat/completions'
        assert request.get_header('Authorization') == 'Bearer fake-key'
        requests.append(json.loads(request.data))
        content = {'decision': 'allow', 'question': 'Who is {Frodo}?'} if len(requests) == 1 else {'status': 'insufficient', 'answer': 'Não sei.'}
        return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(content)}}],
                                      'usage': {'total_tokens': len(requests)}}).encode())

    monkeypatch.setattr(kimi, 'urlopen', send)
    prepare_question_with_kimi('fake-key', question, usage.append)
    complete_with_kimi('fake-key', question, context, usage.append)
    assert usage == [{'total_tokens': 1}, {'total_tokens': 2}]
    assert len(requests) == 2
    for payload, prompt, limit, data in [
        (requests[0], SCREENING_PROMPT, 600, {'question': question}),
        (requests[1], SYSTEM_PROMPT, 1200, {'question': question, 'sources': context}),
    ]:
        assert payload == {
            'model': 'kimi-k3.1-pro', 'reasoning_effort': 'low', 'max_completion_tokens': limit,
            'response_format': {'type': 'json_object'},
            'messages': [{'role': 'system', 'content': prompt},
                         {'role': 'user', 'content': json.dumps(data, ensure_ascii=False)}],
        }


@pytest.mark.parametrize('content', ['{"status": "answered"', '[]', '```json\n{}\n```'])
def test_invalid_output_still_records_usage_once(monkeypatch, content):
    recorded = []
    response = {'choices': [{'message': {'content': content}}], 'usage': {'total_tokens': 10}}
    monkeypatch.setattr(kimi, 'urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(response).encode()))
    with pytest.raises(ValueError):
        complete_with_kimi('test-key', 'Quem?', [], recorded.append)
    assert recorded == [response['usage']]


def test_model_configuration_excludes_key():
    model = kimi.KimiChat(api_key='private-marker', max_completion_tokens=600)
    assert 'private-marker' not in repr(model)
    assert 'api_key' not in model.model_dump()
    assert 'private-marker' not in json.dumps(model.to_json())


def stream_events(*events):
    return io.BytesIO(b': keepalive\r\n\r\n' + b''.join(
        b'data: ' + (event if isinstance(event, bytes) else json.dumps(event, ensure_ascii=False).encode()) + b'\r\n\r\n'
        for event in events
    ))


def test_stream_notifies_before_next_delta_and_reports_usage(monkeypatch):
    received = []
    usage = []
    requests = []
    start = '{"answer":"Aulë'
    end = ' criou os Anões."}'
    body = stream_events(
        {'choices': [{'delta': {'role': 'assistant', 'content': None}}]},
        {'choices': [{'delta': {'reasoning_content': 'private'}}]},
        {'choices': [{'delta': {'content': start}}]},
        {'choices': [{'delta': {'content': end}}]},
        {'choices': [{'delta': {}, 'finish_reason': 'stop'}]},
        {'choices': [], 'usage': {'total_tokens': 15}},
        b'[DONE]',
    )

    def send(request, timeout):
        requests.append(json.loads(request.data))
        return body

    def observe(text):
        if not received:
            assert 'criou os Anões'.encode() in body.getvalue()[body.tell():]
        received.append(text)

    monkeypatch.setattr(kimi, 'urlopen', send)
    result = kimi.request_kimi('test-key', SYSTEM_PROMPT, {}, 1200, usage.append, on_content=observe)
    assert len(requests) == 1 and requests[0]['stream'] is True
    assert received == [start, start + end]
    assert usage == [{'total_tokens': 15}]
    assert result == {'answer': 'Aulë criou os Anões.'}


def test_stream_validates_final_json_after_reporting_usage(monkeypatch):
    body = stream_events(
        {'choices': [{'delta': {'content': '{"answer":'}, 'finish_reason': 'stop'}]},
        {'choices': [], 'usage': {'total_tokens': 3}},
        b'[DONE]',
    )
    monkeypatch.setattr(kimi, 'urlopen', lambda *args, **kwargs: body)
    usage = []
    with pytest.raises(ValueError):
        kimi.request_kimi('test-key', SYSTEM_PROMPT, {}, 1200, usage.append, on_content=lambda text: None)
    assert usage == [{'total_tokens': 3}]


@pytest.mark.parametrize('events', [
    (),
    (b'[DONE]',),
    ({'choices': [{'delta': {}, 'finish_reason': 'length'}]}, b'[DONE]'),
    ({'choices': [{'delta': {}, 'finish_reason': 'stop'}]},),
    ({'error': {'message': 'provider failure'}}, b'[DONE]'),
    ({'choices': [{'delta': {'content': ['invalid']}}]}, b'[DONE]'),
    ({'choices': [{'delta': None}]}, b'[DONE]'),
    (b'broken', b'[DONE]'),
])
def test_stream_rejects_broken_or_truncated_responses(monkeypatch, events):
    body = stream_events({'choices': [{'delta': {'content': '{}'}}]}, *events)
    monkeypatch.setattr(kimi, 'urlopen', lambda *args, **kwargs: body)
    with pytest.raises(ValueError):
        kimi.request_kimi('test-key', SYSTEM_PROMPT, {}, 1200, None, on_content=lambda text: None)


def test_stream_stops_when_consumer_disconnects(monkeypatch):
    body = stream_events({'choices': [{'delta': {'content': '{}'}}]}, b'broken')
    monkeypatch.setattr(kimi, 'urlopen', lambda *args, **kwargs: body)

    def disconnected(text):
        raise ConnectionAbortedError()

    with pytest.raises(ConnectionAbortedError):
        kimi.request_kimi('test-key', SYSTEM_PROMPT, {}, 1200, None, on_content=disconnected)
    assert body.closed
