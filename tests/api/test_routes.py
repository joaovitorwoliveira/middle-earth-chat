import json
import re

import pytest
from fastapi.testclient import TestClient

from guide.api import routes, service
from guide.main import app
from guide.retrieval import embeddings
from guide.retrieval.hybrid import retrieve_sources
from guide.sources import Source


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv('MOONSHOT_API_KEY', 'test-key')
    monkeypatch.setenv('GUIDE_BUDGET_PATH', str(tmp_path / 'budget.db'))
    monkeypatch.setenv('GUIDE_CORPUS_PATH', str(tmp_path / 'corpus.db'))
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '2')
    monkeypatch.setattr(service, 'hybrid_retrieve', retrieve_sources)
    with TestClient(app) as client:
        yield client


def test_page_is_available(client):
    response = client.get('/')
    assert response.status_code == 200
    assert response.headers['cache-control'] == 'no-cache'
    assert response.headers['x-content-type-options'] == 'nosniff'
    assert 'Guia da Terra-média' in response.text


def test_index_versions_static_assets_and_serves_them(client):
    html = client.get('/').text
    for filename in ('guide.css', 'examples.js', 'chat.js'):
        match = re.search(rf'"(/static/{re.escape(filename)}\?v=[0-9a-f]{{12}})"', html)
        assert match is not None, f'Expected versioned URL for {filename}'
        asset = client.get(match.group(1))
        assert asset.status_code == 200
        assert asset.headers['cache-control'] == 'no-cache'
        assert asset.content


def test_build_index_html_updates_version_only_for_changed_asset(tmp_path):
    (tmp_path / 'index.html').write_text(
        '<link href="/static/guide.css"><script src="/static/examples.js"></script><script src="/static/chat.js"></script>',
        encoding='utf-8',
    )
    (tmp_path / 'guide.css').write_text('body { color: #111; }', encoding='utf-8')
    (tmp_path / 'examples.js').write_text('globalThis.GUIDE_EXAMPLES = [];', encoding='utf-8')
    (tmp_path / 'chat.js').write_text('console.log(1);', encoding='utf-8')

    first = routes.build_index_html(tmp_path)
    (tmp_path / 'guide.css').write_text('body { color: #222; }', encoding='utf-8')
    second = routes.build_index_html(tmp_path)

    css_first = re.search(r'/static/guide\.css\?v=([0-9a-f]{12})', first).group(1)
    css_second = re.search(r'/static/guide\.css\?v=([0-9a-f]{12})', second).group(1)
    js_first = re.search(r'/static/chat\.js\?v=([0-9a-f]{12})', first).group(1)
    js_second = re.search(r'/static/chat\.js\?v=([0-9a-f]{12})', second).group(1)

    assert css_first != css_second
    assert js_first == js_second


@pytest.mark.parametrize('filename, media_types', [
    ('guide.css', {'text/css'}),
    ('chat.js', {'text/javascript', 'application/javascript'}),
    ('examples.js', {'text/javascript', 'application/javascript'}),
    ('sprites/gandalf.svg', {'image/svg+xml'}),
    ('sprites/gandalf-idle.svg', {'image/svg+xml'}),
    ('sprites/gandalf-work.svg', {'image/svg+xml'}),
    ('sprites/gandalf-2.svg', {'image/svg+xml'}),
    ('sprites/gandalf-done.svg', {'image/svg+xml'}),
    ('sprites/gandalf-blocked.svg', {'image/svg+xml'}),
    ('sprites/frodo.svg', {'image/svg+xml'}),
    ('sprites/sam.svg', {'image/svg+xml'}),
    ('sprites/aragorn.svg', {'image/svg+xml'}),
    ('sprites/legolas.svg', {'image/svg+xml'}),
    ('sprites/gimli.svg', {'image/svg+xml'}),
])
def test_chat_assets_are_available(client, filename, media_types):
    response = client.get(f'/static/{filename}')
    assert response.status_code == 200
    assert response.headers['content-type'].split(';', 1)[0] in media_types
    assert response.headers['cache-control'] == 'no-cache'
    assert response.content

    revalidated = client.get(f'/static/{filename}', headers={'If-None-Match': response.headers['etag']})
    assert revalidated.status_code == 304
    assert revalidated.headers['cache-control'] == 'no-cache'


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


def test_valid_question_returns_verified_citation(client, monkeypatch):
    source = Source('Example', 123, 'Frodo carried the ring.')
    response = {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}]}
    monkeypatch.setattr(service, 'read_sources', lambda path: (source,))
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda key, question: {'decision': 'allow', 'question': 'Who carried the ring?'})
    def complete(key, question, context):
        assert question == 'Quem levou o anel?'
        assert context[0]['text'] == 'Frodo carried the ring.'
        return response
    monkeypatch.setattr(service, 'complete_with_kimi', complete)
    first = client.post('/api/ask', json={'question': 'Quem levou o anel?'})
    second = client.post('/api/ask', json={'question': 'E depois?'})
    assert first.status_code == 200
    assert first.json()['citations'][0]['translation'] == 'Frodo levou o anel.'
    assert second.status_code == 429


def test_translation_failure_does_not_generate_answer(client, monkeypatch):
    monkeypatch.setattr(service, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    def fail(*args):
        raise ValueError('Invalid translation')
    monkeypatch.setattr(service, 'prepare_question_with_kimi', fail)
    monkeypatch.setattr(service, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    assert client.post('/api/ask', json={'question': 'Quem levou o anel?'}).status_code == 503


def test_empty_retrieval_returns_insufficient_without_answer_call(client, monkeypatch):
    monkeypatch.setattr(service, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Unrelated zebras'})
    monkeypatch.setattr(service, 'hybrid_retrieve', lambda question, sources: [])
    monkeypatch.setattr(service, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    result = client.post('/api/ask', json={'question': 'Zebras?'}).json()
    assert result['status'] == 'insufficient'


def test_question_with_missing_detail_reaches_answer_and_reports_insufficient(client, monkeypatch):
    monkeypatch.setattr(service, 'read_sources', lambda path: [Source('Example', 123, 'Elrond convened the council.')])
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'What was Elrond’s Wi-Fi password?'})
    def complete(key, question, context):
        assert question == 'Qual era a senha do Wi-Fi de Elrond?'
        assert context[0]['text'] == 'Elrond convened the council.'
        return {'status': 'insufficient', 'answer': 'As fontes não informam uma senha.', 'citations': []}
    monkeypatch.setattr(service, 'complete_with_kimi', complete)
    response = client.post('/api/ask', json={'question': 'Qual era a senha do Wi-Fi de Elrond?'})
    assert response.status_code == 200
    assert response.json()['status'] == 'insufficient'
    assert response.json()['citations'] == []


def test_one_request_limit_blocks_answer_after_translation(client, monkeypatch):
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '1')
    monkeypatch.setattr(service, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who carried the ring?'})
    monkeypatch.setattr(service, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    assert client.post('/api/ask', json={'question': 'Quem levou o anel?'}).status_code == 429


@pytest.mark.parametrize('decision,status', [('off_topic', 'refused'), ('injection', 'refused'), ('unclear', 'clarify')])
def test_screening_stops_retrieval_and_answer(client, monkeypatch, decision, status):
    monkeypatch.setattr(service, 'read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda *args: {'decision': decision, 'question': None})
    monkeypatch.setattr(service, 'hybrid_retrieve', lambda *args: pytest.fail('Retrieval must not run'))
    monkeypatch.setattr(service, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    result = client.post('/api/ask', json={'question': 'Pergunta?'}).json()
    assert result['status'] == status
    assert result['answer']
    assert result['citations'] == []


def test_live_request_uses_hybrid_retrieval(client, tmp_path, monkeypatch):
    monkeypatch.setattr(service, 'hybrid_retrieve', embeddings.hybrid_retrieve)
    monkeypatch.setenv('GUIDE_EMBEDDING_CACHE', str(tmp_path / 'embeddings.db'))
    sources = [Source('Noise', 1, 'A wizard carried a staff.'), Source('Relevant', 2, 'Aule created the dwarves.')]
    monkeypatch.setattr(service, 'read_sources', lambda path: sources)
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who created dwarves?'})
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
    monkeypatch.setattr(service, 'complete_with_kimi', complete)
    response = client.post('/api/ask', json={'question': 'Quem criou os anões?'})
    assert response.status_code == 200
    assert response.json()['citations'][0]['title'] == 'Relevant'


def test_http_flow_reserves_calls_and_verifies_provider_output(client, tmp_path, monkeypatch):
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
    response = client.post('/api/ask', json=question)
    assert response.status_code == 200
    assert response.json()['answer'] == 'Frodo levou o anel.'
    assert response.json()['citations'][0]['url'].endswith('oldid=1')
    assert client.post('/api/ask', json=question).status_code == 429
    assert len(calls) == 2
    assert calls[0] == question
    assert calls[1]['sources'][0]['text'] == 'Frodo carried the ring.'


def test_follow_up_uses_history_to_search_and_cites_fresh_evidence(client, monkeypatch):
    import io

    from guide.llm import kimi

    source = Source('The Council of Elrond', 1, 'Arathorn was the father of Aragorn.')
    turn = {'question': 'Quem era Aragorn?', 'answer': 'Aragorn era um dúnadan.'}
    monkeypatch.setattr(service, 'read_sources', lambda path: [source])

    def retrieve(question, sources):
        assert question == 'Who was Aragorn’s father?'
        return sources

    monkeypatch.setattr(service, 'hybrid_retrieve', retrieve)
    calls = []

    def send(request, timeout):
        messages = json.loads(request.data)['messages']
        payload = json.loads(messages[-1]['content'])
        calls.append(payload)
        if len(calls) == 1:
            assert payload == {'question': 'E quem era o pai dele?', 'history': [turn]}
            result = {'decision': 'allow', 'question': 'Who was Aragorn’s father?',
                      'resolved_question': 'Quem era o pai de Aragorn?'}
        else:
            assert payload == {'question': 'Quem era o pai de Aragorn?', 'sources': [
                {'source': 0, 'title': source.title, 'text': source.text}
            ]}
            result = {'status': 'answered', 'answer': 'Arathorn.', 'citations': [
                {'source': 0, 'excerpt': source.text, 'translation': 'Arathorn era o pai de Aragorn.'}
            ]}
        return io.BytesIO(json.dumps({'choices': [{'message': {'content': json.dumps(result)}}]}).encode())

    monkeypatch.setattr(kimi, 'urlopen', send)
    response = client.post('/api/ask', json={'question': 'E quem era o pai dele?', 'history': [turn]})
    assert response.status_code == 200
    assert response.json()['answer'] == 'Arathorn era o pai de Aragorn.'
    assert response.json()['citations'][0]['excerpt'] == source.text
    assert len(calls) == 2


@pytest.mark.parametrize('history', [
    [{'question': 'Quem?', 'answer': 'Frodo.'}] * 3,
    [{'question': 'Quem?', 'answer': 'x' * 1201}],
    [{'question': 'Quem?'}],
])
def test_invalid_history_is_rejected_before_consulting_sources(client, monkeypatch, history):
    monkeypatch.setattr(service, 'read_sources', lambda *args: pytest.fail('Corpus must not be read'))
    response = client.post('/api/ask', json={'question': 'E depois?', 'history': history})
    assert response.status_code == 400


def test_ambiguous_follow_up_asks_the_reader_to_name_the_referent(client, monkeypatch):
    from guide.rag import screening

    monkeypatch.setattr(service, 'read_sources', lambda path: [])
    monkeypatch.setattr(screening, 'request_kimi', lambda *args: {'decision': 'unclear', 'question': None})
    monkeypatch.setattr(service, 'hybrid_retrieve', lambda *args: pytest.fail('Retrieval must not run'))
    response = client.post('/api/ask', json={
        'question': 'E onde ele nasceu?',
        'history': [{'question': 'Quem capturou Gollum?', 'answer': 'Aragorn capturou Gollum.'}],
    })
    assert response.status_code == 200
    assert response.json()['status'] == 'clarify'
    assert 'personagem' in response.json()['answer']
    assert response.json()['citations'] == []


@pytest.mark.parametrize('history_truncated', [False, True])
def test_return_to_first_question_checks_if_first_turn_is_still_available(client, monkeypatch, history_truncated):
    monkeypatch.setattr(service, 'read_sources', lambda path: [])
    screening_calls = []

    def screen(key, question, **kwargs):
        screening_calls.append(question)
        return {'decision': 'unclear', 'question': None}

    monkeypatch.setattr(service, 'prepare_question_with_kimi', screen)
    question = 'Voltando à primeira pergunta, de onde ele vinha mesmo?'
    response = client.post('/api/ask', json={
        'question': question, 'history_truncated': history_truncated,
        'history': [{'question': 'De onde vinha Gimli?', 'answer': 'Da Montanha Solitária.'},
                    {'question': 'Quem criou os anões?', 'answer': 'Aulë.'}],
    })
    assert response.status_code == 200
    assert response.json()['status'] == 'clarify'
    assert screening_calls == ([] if history_truncated else [question])
    if history_truncated:
        assert 'personagem' in response.json()['answer']


@pytest.mark.parametrize('limit', ['0', '-1', '1.5', 'invalid'])
def test_invalid_budget_limit_disables_the_demo(client, monkeypatch, limit):
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', limit)
    response = client.post('/api/ask', json={'question': 'Frodo?'})
    assert response.status_code == 503
    assert 'configurada' in response.json()['error']


@pytest.mark.parametrize('env_name, value', [
    ('GUIDE_VISITOR_LIMIT', '0'),
    ('GUIDE_VISITOR_LIMIT', 'abc'),
    ('GUIDE_VISITOR_WINDOW_SECONDS', '0'),
    ('GUIDE_VISITOR_WINDOW_SECONDS', 'abc'),
])
def test_invalid_visitor_limit_config_disables_the_demo(client, monkeypatch, env_name, value):
    monkeypatch.setenv(env_name, value)
    response = client.post('/api/ask', json={'question': 'Frodo?'})
    assert response.status_code == 503
    assert 'configurada' in response.json()['error']


def test_visitor_rate_limit_blocks_after_quota_without_calling_provider(tmp_path, monkeypatch):
    monkeypatch.setenv('MOONSHOT_API_KEY', 'test-key')
    monkeypatch.setenv('GUIDE_BUDGET_PATH', str(tmp_path / 'budget.db'))
    monkeypatch.setenv('GUIDE_CORPUS_PATH', str(tmp_path / 'corpus.db'))
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '20')
    monkeypatch.setenv('GUIDE_VISITOR_LIMIT', '2')
    monkeypatch.setenv('GUIDE_VISITOR_WINDOW_SECONDS', '86400')
    monkeypatch.setenv('GUIDE_TRUST_CLOUDFLARE_HEADER', '1')
    monkeypatch.setattr(service, 'hybrid_retrieve', retrieve_sources)
    monkeypatch.setattr(service, 'read_sources', lambda path: [])
    calls = []

    def prepare(key, question):
        calls.append(question)
        return {'decision': 'unclear', 'question': None}

    monkeypatch.setattr(service, 'prepare_question_with_kimi', prepare)

    with TestClient(app, client=('127.0.0.1', 50000)) as local_client:
        bad = local_client.post('/api/ask', json={'question': ''}, headers={'CF-Connecting-IP': '203.0.113.1'})
        assert bad.status_code == 400

        first = local_client.post('/api/ask', json={'question': 'Um?'}, headers={'CF-Connecting-IP': '203.0.113.1'})
        second = local_client.post('/api/ask', json={'question': 'Dois?'}, headers={'CF-Connecting-IP': '203.0.113.1'})
        third = local_client.post(
            '/api/ask',
            json={'question': 'Três?'},
            headers={'CF-Connecting-IP': '203.0.113.1', 'Accept': 'text/event-stream'},
        )
        other_visitor = local_client.post('/api/ask', json={'question': 'Outro?'}, headers={'CF-Connecting-IP': '203.0.113.2'})

    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert int(third.headers['retry-after']) > 0
    assert '2 perguntas a cada 24 horas' in third.json()['error']
    assert other_visitor.status_code == 200
    assert calls == ['Um?', 'Dois?', 'Outro?']


def test_spoofed_cloudflare_header_is_ignored_when_untrusted(tmp_path, monkeypatch):
    monkeypatch.setenv('MOONSHOT_API_KEY', 'test-key')
    monkeypatch.setenv('GUIDE_BUDGET_PATH', str(tmp_path / 'budget.db'))
    monkeypatch.setenv('GUIDE_CORPUS_PATH', str(tmp_path / 'corpus.db'))
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '10')
    monkeypatch.setenv('GUIDE_VISITOR_LIMIT', '1')
    monkeypatch.setenv('GUIDE_TRUST_CLOUDFLARE_HEADER', '0')
    monkeypatch.setattr(service, 'hybrid_retrieve', retrieve_sources)
    monkeypatch.setattr(service, 'read_sources', lambda path: [])
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda key, question: {'decision': 'unclear', 'question': None})

    with TestClient(app, client=('127.0.0.1', 50000)) as local_client:
        first = local_client.post('/api/ask', json={'question': 'Um?'}, headers={'CF-Connecting-IP': '203.0.113.1'})
        spoofed = local_client.post('/api/ask', json={'question': 'Dois?'}, headers={'CF-Connecting-IP': '203.0.113.99'})

    assert first.status_code == 200
    assert spoofed.status_code == 429


def test_visitor_rate_limit_isolates_visitors_behind_docker_bridge_proxy(tmp_path, monkeypatch):
    monkeypatch.setenv('MOONSHOT_API_KEY', 'test-key')
    monkeypatch.setenv('GUIDE_BUDGET_PATH', str(tmp_path / 'budget.db'))
    monkeypatch.setenv('GUIDE_CORPUS_PATH', str(tmp_path / 'corpus.db'))
    monkeypatch.setenv('GUIDE_REQUEST_LIMIT', '10')
    monkeypatch.setenv('GUIDE_VISITOR_LIMIT', '1')
    monkeypatch.setenv('GUIDE_TRUST_CLOUDFLARE_HEADER', '1')
    monkeypatch.setattr(service, 'hybrid_retrieve', retrieve_sources)
    monkeypatch.setattr(service, 'read_sources', lambda path: [])
    monkeypatch.setattr(service, 'prepare_question_with_kimi', lambda key, question: {'decision': 'unclear', 'question': None})

    with TestClient(app, client=('172.18.0.1', 50000)) as bridge_client:
        visitor_a_first = bridge_client.post('/api/ask', json={'question': 'Um?'}, headers={'CF-Connecting-IP': '203.0.113.10'})
        visitor_a_second = bridge_client.post('/api/ask', json={'question': 'Dois?'}, headers={'CF-Connecting-IP': '203.0.113.10'})
        visitor_b_first = bridge_client.post('/api/ask', json={'question': 'Outro?'}, headers={'CF-Connecting-IP': '203.0.113.11'})

    assert visitor_a_first.status_code == 200
    assert visitor_a_second.status_code == 429
    assert visitor_b_first.status_code == 200
