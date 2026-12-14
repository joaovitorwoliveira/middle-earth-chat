import json

import pytest
from fastapi.testclient import TestClient

from guide.api import routes
from guide.main import app
from guide.retrieval import embeddings
from guide.retrieval.hybrid import retrieve_sources
from guide.sources import Source


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(routes, 'hybrid_retrieve', retrieve_sources)
    with TestClient(app) as client:
        yield client


def test_page_is_available(client):
    response = client.get('/')
    assert response.status_code == 200
    assert 'Guia da Terra-média' in response.text


def test_api_requires_explicit_budget_configuration(client, monkeypatch):
    for name in ('MOONSHOT_API_KEY', 'GUIDE_BUDGET_PATH', 'GUIDE_CORPUS_PATH', 'GUIDE_REQUEST_LIMIT'):
        monkeypatch.delenv(name, raising=False)
    response = client.post('/api/ask', json={'question': 'Quem?'})
    assert response.status_code == 503
    assert 'configurada' in response.json()['error']


@pytest.mark.parametrize('body', [json.dumps({'question': ''}), json.dumps({'question': ' '}), json.dumps({'question': 'x' * 501}), '{', 'x' * 4097])
def test_invalid_question_is_rejected_without_api(client, body):
    response = client.post('/api/ask', content=body, headers={'Content-Type': 'application/json'})
    assert response.status_code == 400


def test_invalid_content_type_is_rejected(client):
    response = client.post('/api/ask', content='{"question":"Quem?"}', headers={'Content-Type': 'text/plain'})
    assert response.status_code == 400


def test_valid_question_returns_verified_citation(client, tmp_path, monkeypatch):
    source = Source('Example', 123, 'Frodo carried the ring.')
    response = {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}]}
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(routes, 'read_sources', lambda path: (source,))
    monkeypatch.setattr(routes, 'prepare_question_with_kimi', lambda key, question: {'decision': 'allow', 'question': 'Who carried the ring?'})
    def complete(key, question, context):
        assert question == 'Quem levou o anel?'
        assert context[0]['text'] == 'Frodo carried the ring.'
        return response
    monkeypatch.setattr(routes, 'complete_with_kimi', complete)
    first = client.post('/api/ask', json={'question': 'Quem levou o anel?'})
    second = client.post('/api/ask', json={'question': 'E depois?'})
    assert first.status_code == 200
    assert first.json()['citations'][0]['translation'] == 'Frodo levou o anel.'
    assert second.status_code == 429


def test_translation_failure_does_not_generate_answer(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(routes, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    def fail(*args):
        raise ValueError('Invalid translation')
    monkeypatch.setattr(routes, 'prepare_question_with_kimi', fail)
    monkeypatch.setattr(routes, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    assert client.post('/api/ask', json={'question': 'Quem levou o anel?'}).status_code == 503


def test_empty_retrieval_returns_insufficient_without_answer_call(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(routes, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr(routes, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Unrelated zebras'})
    monkeypatch.setattr(routes, 'hybrid_retrieve', lambda question, sources: [])
    monkeypatch.setattr(routes, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    result = client.post('/api/ask', json={'question': 'Zebras?'}).json()
    assert result['status'] == 'insufficient'


def test_question_with_missing_detail_reaches_answer_and_reports_insufficient(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(routes, 'read_sources', lambda path: [Source('Example', 123, 'Elrond convened the council.')])
    monkeypatch.setattr(routes, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'What was Elrond’s Wi-Fi password?'})
    def complete(key, question, context):
        assert question == 'Qual era a senha do Wi-Fi de Elrond?'
        assert context[0]['text'] == 'Elrond convened the council.'
        return {'status': 'insufficient', 'answer': 'As fontes não informam uma senha.', 'citations': []}
    monkeypatch.setattr(routes, 'complete_with_kimi', complete)
    response = client.post('/api/ask', json={'question': 'Qual era a senha do Wi-Fi de Elrond?'})
    assert response.status_code == 200
    assert response.json()['status'] == 'insufficient'
    assert response.json()['citations'] == []


def test_one_request_limit_blocks_answer_after_translation(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '1'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(routes, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr(routes, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who carried the ring?'})
    monkeypatch.setattr(routes, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    assert client.post('/api/ask', json={'question': 'Quem levou o anel?'}).status_code == 429


@pytest.mark.parametrize('decision,status', [('off_topic', 'refused'), ('injection', 'refused'), ('unclear', 'clarify')])
def test_screening_stops_retrieval_and_answer(client, tmp_path, monkeypatch, decision, status):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(routes, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr(routes, 'prepare_question_with_kimi', lambda *args: {'decision': decision, 'question': None})
    monkeypatch.setattr(routes, 'hybrid_retrieve', lambda *args: pytest.fail('Retrieval must not run'))
    monkeypatch.setattr(routes, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    result = client.post('/api/ask', json={'question': 'Pergunta?'}).json()
    assert result['status'] == status
    assert result['answer']
    assert result['citations'] == []


def test_live_request_uses_hybrid_retrieval(client, tmp_path, monkeypatch):
    monkeypatch.setattr(routes, 'hybrid_retrieve', embeddings.hybrid_retrieve)
    monkeypatch.setenv('GUIDE_EMBEDDING_CACHE', str(tmp_path / 'embeddings.db'))
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    sources = [Source('Noise', 1, 'A wizard carried a staff.'), Source('Relevant', 2, 'Aule created the dwarves.')]
    monkeypatch.setattr(routes, 'read_sources', lambda path: sources)
    monkeypatch.setattr(routes, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who created dwarves?'})
    class Vector:
        def __init__(self, values): self.values = values
        def tolist(self): return self.values
    class Model:
        def embed(self, texts):
            return [Vector([1, 0] if i == 0 or 'Aule' in text else [0, 1]) for i, text in enumerate(texts)]
    monkeypatch.setattr(embeddings, 'embedding_model', lambda: Model())
    def complete(key, question, context):
        assert context[0]['title'] == 'Relevant'
        return {'status': 'answered', 'answer': 'Aule.', 'citations': [{'source': 0, 'excerpt': 'Aule created the dwarves.', 'translation': 'Aulë criou os anões.'}]}
    monkeypatch.setattr(routes, 'complete_with_kimi', complete)
    response = client.post('/api/ask', json={'question': 'Quem criou os anões?'})
    assert response.status_code == 200
    assert response.json()['citations'][0]['title'] == 'Relevant'


def test_http_flow_reserves_calls_and_verifies_provider_output(tmp_path, monkeypatch):
    import io

    from guide.llm import kimi
    from guide.storage.corpus import import_sources

    corpus = tmp_path / 'corpus.db'
    fixture = tmp_path / 'sources.json'
    fixture.write_text(json.dumps([
        {'title': 'The Council of Elrond', 'revision': 1, 'text': 'Frodo carried the ring.'},
        {'title': 'Fellowship of the Ring', 'revision': 2, 'text': 'The company set out.'},
    ]))
    import_sources(fixture, corpus)
    monkeypatch.setenv('GUIDE_CORPUS_PATH', str(corpus))
    monkeypatch.setenv('GUIDE_BUDGET_PATH', str(tmp_path / 'budget.db'))
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '2')
    monkeypatch.setenv('MOONSHOT_API_KEY', 'test-key')
    monkeypatch.setattr(routes, 'hybrid_retrieve', retrieve_sources)
    calls = []

    def send(request, timeout):
        messages = json.loads(request.data)['messages']
        calls.append(json.loads(messages[-1]['content']))
        if len(calls) == 1:
            result = {'decision': 'allow', 'question': 'Who carried the ring?'}
        else:
            result = {'status': 'answered', 'answer': 'Unverified text.', 'citations': [
                {'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}
            ]}
        return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(result)}}]}).encode())

    monkeypatch.setattr(kimi, 'urlopen', send)
    question = {'question': 'Quem levou o anel?'}
    with TestClient(app) as client:
        response = client.post('/api/ask', json=question)
        assert response.status_code == 200
        assert response.json()['answer'] == 'Frodo levou o anel.'
        assert response.json()['citations'][0]['url'].endswith('oldid=1')
        assert client.post('/api/ask', json=question).status_code == 429
    assert len(calls) == 2
    assert calls[0] == question
    assert calls[1]['sources'][0]['text'] == 'Frodo carried the ring.'
