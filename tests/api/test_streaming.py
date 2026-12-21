import asyncio
import io
import json
from threading import Event

import pytest
from fastapi.testclient import TestClient

from guide.api import service
from guide.api.routes import answer_events
from guide.api.schemas import Question
from guide.config import load_settings
from guide.llm import kimi
from guide.main import app
from guide.sources import Source


HEADERS = {'Accept': 'text/event-stream'}
QUESTION = {'question': 'Quem criou os Anões e forjou Angainor?'}
SOURCE = Source('Example', 1, 'Aulë made the Dwarves. Aulë forged Angainor.')
FIRST = {'source': 0, 'excerpt': 'Aulë made the Dwarves.', 'translation': 'Aulë criou os Anões.'}
SECOND = {'source': 0, 'excerpt': 'Aulë forged Angainor.', 'translation': 'Aulë forjou Angainor.'}


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setenv('GUIDE_BUDGET_PATH', str(tmp_path / 'budget.db'))
    monkeypatch.setenv('GUIDE_CORPUS_PATH', str(tmp_path / 'corpus.db'))
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '4')
    monkeypatch.setattr(service, 'read_sources', lambda path: [SOURCE])
    monkeypatch.setattr(service, 'hybrid_retrieve', lambda question, sources: sources)
    with TestClient(app) as client:
        yield client


def provider(monkeypatch, decision='allow', verdict=None, **overrides):
    calls = []
    payload = dict(status='answered', answer='Unverified text', false_premise=False, citations=[FIRST, SECOND])
    payload.update(overrides)

    def send(request, timeout):
        data = json.loads(request.data)
        calls.append(data)
        if data.get('stream'):
            answer = json.dumps(payload, ensure_ascii=False)
            deltas = [{'reasoning_content': 'Private reasoning'}] + [{'content': ch} for ch in answer]
            events = [{'choices': [{'delta': delta}]} for delta in deltas]
            events.append({'choices': [{'delta': {}, 'finish_reason': 'stop'}]})
            stream = ''.join(f'data: {json.dumps(event)}\n\n' for event in events) + 'data: [DONE]\n\n'
            return io.BytesIO(stream.encode())
        result = payload
        if data['max_completion_tokens'] == 900:
            if isinstance(verdict, Exception):
                raise verdict
            result = verdict
        if data['max_completion_tokens'] == 600:
            result = {'decision': decision, 'question': 'Who?' if decision == 'allow' else None}
        return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(result)}}]}).encode())

    monkeypatch.setattr(kimi, 'urlopen', send)
    return calls


def ask(client):
    response = client.post('/api/ask', headers=HEADERS, json=QUESTION)
    assert response.headers['content-type'].startswith('text/event-stream')
    assert 'Private reasoning' not in response.text
    assert 'Unverified text' not in response.text
    events = [json.loads(line[5:]) for line in response.text.splitlines() if line.startswith('data:')]
    return [(event['type'], event['data']) for event in events]


def test_stream_delivers_verified_translations_and_matches_json(client, monkeypatch):
    calls = provider(monkeypatch)
    events = ask(client)
    assert len(calls) == 2
    expected = client.post('/api/ask', json=QUESTION).json()
    assert events == [
        ('stage', 'screening'), ('stage', 'retrieval'), ('stage', 'answer'),
        ('preview', 'Aulë criou os Anões.'),
        ('preview', 'Aulë criou os Anões. Aulë forjou Angainor.'),
        ('final', expected),
    ]
    assert len(calls) == 4
    assert expected['citations'][1]['url'] == SOURCE.url


def test_second_invalid_citation_ends_with_an_error(client, monkeypatch):
    calls = provider(monkeypatch, citations=[FIRST, dict(SECOND, excerpt='Invented excerpt')])
    events = ask(client)
    assert events[-2] == ('preview', FIRST['translation'])
    assert events[-1][0] == 'error'
    assert 'verificável' in events[-1][1]['error']
    assert len(calls) == 2


def test_preview_includes_premise_warning_and_handles_escaped_braces(client, monkeypatch):
    citation = dict(FIRST, translation='Aulë disse "}".')
    provider(monkeypatch, false_premise=True, citations=[citation])
    events = ask(client)
    assert events[-2] == ('preview', events[-1][1]['answer'])
    assert events[-2][1].startswith('Pelo que encontrei, foi um pouco diferente.')
    assert events[-2][1].endswith(citation['translation'])


def test_insufficient_evidence_never_appears_as_a_preview(client, monkeypatch):
    provider(monkeypatch, status='insufficient')
    events = ask(client)
    assert [kind for kind, data in events] == ['stage', 'stage', 'stage', 'final']
    assert events[-1][1]['status'] == 'insufficient'


def test_clarification_skips_search_and_generation(client, monkeypatch):
    calls = provider(monkeypatch, decision='unclear')
    events = ask(client)
    assert events[0] == ('stage', 'screening')
    assert len(events) == 2 and events[-1][1]['status'] == 'clarify'
    assert len(calls) == 1


def test_limit_prevents_answer_request(client, monkeypatch):
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '1')
    calls = provider(monkeypatch)
    assert 'limite' in ask(client)[-1][1]['error']
    assert 'limite' in ask(client)[-1][1]['error']
    assert len(calls) == 1


def test_invalid_request_returns_json_before_stream_starts(client, monkeypatch):
    calls = provider(monkeypatch)
    response = client.post('/api/ask', headers=HEADERS, json={'question': ''})
    assert response.status_code == 400 and response.json()['error']
    assert not calls


def test_disconnect_after_first_preview_stops_reading_the_provider(client, monkeypatch):
    release = Event()
    closed = Event()
    calls = provider(monkeypatch)
    send = kimi.urlopen

    class PausedStream(io.BytesIO):
        def __iter__(self):
            for line in iter(self.readline, b""):
                yield line
                if b'"content": "}"' in line:
                    assert release.wait(5)

        def __exit__(self, exc_type, exc, traceback):
            super().__exit__(exc_type, exc, traceback)
            if exc_type is ConnectionAbortedError:
                closed.set()

    def open_response(request, timeout):
        body = send(request, timeout)
        if calls[-1].get('stream'):
            return PausedStream(body.getvalue())
        return body

    async def disconnect():
        stream = answer_events(Question(**QUESTION), load_settings())
        try:
            async for line in stream:
                event = json.loads(line[5:])
                if event['type'] == 'preview':
                    assert event['data'] == FIRST['translation']
                    break
            else:
                pytest.fail('Expected a preview before the second citation')
        finally:
            await stream.aclose()
            release.set()
        assert await asyncio.to_thread(closed.wait, 3)

    monkeypatch.setattr(kimi, 'urlopen', open_response)
    asyncio.run(asyncio.wait_for(disconnect(), 5))
    assert len(calls) == 2


def test_stream_and_json_review_once_each_after_showing_only_translations(client, monkeypatch):
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '6')
    calls = provider(monkeypatch, verdict={'supported': [0]}, citations=[
        dict(FIRST, reply='Os Anões foram criados por Aulë.'),
        dict(SECOND, reply='Melkor forjou Angainor.'),
    ])
    events = ask(client)
    result = client.post('/api/ask', json=QUESTION).json()
    assert events[-3:] == [
        ('preview', FIRST['translation']),
        ('preview', 'Aulë criou os Anões. Aulë forjou Angainor.'),
        ('final', result),
    ]
    assert result['answer'] == 'Os Anões foram criados por Aulë. Aulë forjou Angainor.'
    assert result['citations'][0]['translation'] == FIRST['translation']
    assert len(calls) == 6
    for request in (calls[2], calls[5]):
        assert json.loads(request['messages'][-1]['content']) == [
            {'id': 0, 'source': FIRST['excerpt'], 'claim': 'Os Anões foram criados por Aulë.'},
            {'id': 1, 'source': SECOND['excerpt'], 'claim': 'Melkor forjou Angainor.'},
        ]


@pytest.mark.parametrize('verdict', [
    TimeoutError(), None, {}, {'supported': '0'}, {'supported': [False]},
    {'supported': [0, 0]}, {'supported': [0, 1]}, {'supported': [0, []]},
])
def test_failed_or_invalid_review_keeps_translation_and_consumes_reservation(client, monkeypatch, verdict):
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '3')
    calls = provider(monkeypatch, verdict=verdict, citations=[dict(FIRST, reply='Melkor criou os Anões.')])
    assert ask(client)[-1][1]['answer'] == FIRST['translation']
    assert 'limite' in ask(client)[-1][1]['error']
    assert len(calls) == 3


def test_exhausted_review_budget_still_returns_translation(client, monkeypatch):
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '2')
    calls = provider(monkeypatch, citations=[dict(FIRST, reply='Melkor criou os Anões.')])
    assert ask(client)[-1][1]['answer'] == FIRST['translation']
    assert len(calls) == 2
