import io
import json

import pytest

from guide import provider
from guide.core import Source
from guide.pipeline import run_question


@pytest.mark.parametrize('decision,status', [
    ('allow', 'answered'), ('off_topic', 'refused'), ('injection', 'refused'), ('unclear', 'clarify')
])
def test_flow_preserves_decisions_and_stage_order(decision, status):
    sources = [Source('Example', 1, 'Frodo carried the ring.')]
    events = []

    def prepare(question):
        return {'decision': decision, 'question': 'Who carried the ring?' if decision == 'allow' else None}

    def retrieve(query, docs):
        assert query == 'Who carried the ring?'
        return docs

    def complete(question, context):
        assert question == 'Quem levou o anel?'
        assert context == [{'source': 0, 'title': 'Example', 'text': sources[0].text}]
        return {'status': 'answered', 'answer': 'Frodo.', 'citations': [
            {'source': 0, 'excerpt': sources[0].text, 'translation': 'Frodo levou o anel.'}
        ]}

    result = run_question('Quem levou o anel?', sources, prepare, complete,
                          lambda stage, value: events.append((stage, value)), retrieve)
    assert result['status'] == status
    expected = [('screening', prepare('Quem levou o anel?'))]
    if decision == 'allow':
        expected += [('retrieval_started', None), ('retrieval', sources), ('answer_started', None)]
        assert result['citations'][0]['url'] == sources[0].url
    else:
        assert result['citations'] == []
    assert events == expected


def test_skips_answer_when_no_sources():
    def fail(*args):
        pytest.fail('Answer must not be called')

    result = run_question('Pergunta?', [], lambda q: {'decision': 'allow', 'question': 'Question?'}, fail)
    assert result['status'] == 'insufficient'


def test_rejects_invented_citation():
    source = Source('Example', 1, 'Frodo carried the ring.')

    def complete(question, context):
        return {'status': 'answered', 'answer': 'Invented.', 'citations': [
            {'source': 0, 'excerpt': 'This is an invented excerpt.', 'translation': 'Inventado.'}
        ]}

    with pytest.raises(ValueError, match='Excerpt not found'):
        run_question('Pergunta?', [source], lambda q: {'decision': 'allow', 'question': 'Frodo?'}, complete)


def test_evaluator_keeps_stages_and_validates_answer(tmp_path, monkeypatch, capsys):
    import sys
    from guide import evaluate
    source = Source('Example', 1, 'Frodo carried the ring.')
    case = {'id': 'case', 'question': 'Quem?', 'expected_status': 'answered', 'review_guidance': 'Check Frodo.', 'expected_source_revisions': {'Example': 1}}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]))
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--cases', str(path), '--case', 'case', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    monkeypatch.setattr(evaluate, 'hybrid_retrieve', lambda q, sources: sources)
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who carried the ring?'})
    monkeypatch.setattr(evaluate, 'complete_with_kimi', lambda *args: {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Frodo levou o anel.'}]})
    assert evaluate.main() == 0
    result = json.loads(capsys.readouterr().out.splitlines()[0])
    assert result['status_match'] is True
    assert result['stages']['retrieval']
    assert result['result']['citations'][0]['translation'] == 'Frodo levou o anel.'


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

    monkeypatch.setattr(provider, 'urlopen', send)
    provider.prepare_question_with_kimi('fake-key', question, usage.append)
    provider.complete_with_kimi('fake-key', question, context, usage.append)
    assert usage == [{'total_tokens': 1}, {'total_tokens': 2}]
    assert len(requests) == 2
    for payload, prompt, limit, data in [
        (requests[0], provider.SCREENING_PROMPT, 600, {'question': question}),
        (requests[1], provider.SYSTEM_PROMPT, 1200, {'question': question, 'sources': context}),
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
    monkeypatch.setattr(provider, 'urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(response).encode()))
    with pytest.raises(ValueError):
        provider.complete_with_kimi('test-key', 'Quem?', [], recorded.append)
    assert recorded == [response['usage']]


def test_model_configuration_excludes_key():
    model = provider.KimiChat(api_key='private-marker', max_completion_tokens=600)
    assert 'private-marker' not in repr(model)
    assert 'api_key' not in model.model_dump()
    assert 'private-marker' not in json.dumps(model.to_json())
