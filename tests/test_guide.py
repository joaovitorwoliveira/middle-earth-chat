import concurrent.futures
import io
import json

import pytest
from fastapi.testclient import TestClient

from guide.budget import Budget
from guide.core import Source, answer_question
from guide.corpus import import_sources, read_sources
from guide.evaluate import estimated_cost
from guide.evaluate_screening import evaluate as evaluate_screening
from guide.provider import complete_with_kimi, prepare_question_with_kimi
from guide.server import app, hybrid_retrieve as real_hybrid_retrieve


@pytest.fixture
def sources():
    return [Source('Example', 123, 'Frodo carried the ring. The group departed together.')]


@pytest.fixture
def client(monkeypatch):
    from guide.retrieval import retrieve_sources
    monkeypatch.setattr('guide.server.hybrid_retrieve', retrieve_sources)
    with TestClient(app) as client:
        yield client


def test_answer_contains_verified_source_and_translation(sources):
    def complete(question, context):
        assert question == 'Quem levou o anel?'
        return {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}]}
    result = answer_question('Quem levou o anel?', sources, complete)
    assert result['answer'] == 'Frodo levou o anel.'
    assert result['citations'][0]['excerpt'] == 'Frodo carried the ring.'
    assert 'oldid=123' in result['citations'][0]['url']


def test_answer_does_not_include_claim_missing_from_cited_translation():
    source = Source('Example', 123, 'Bilbo offered to take the ring.')
    response = {'status': 'answered', 'answer': 'Bilbo se ofereceu, mas Gandalf recusou.', 'citations': [{'source': 0, 'excerpt': 'Bilbo offered to take the ring.', 'translation': 'Bilbo se ofereceu para levar o anel.'}]}
    result = answer_question('O que Bilbo propôs?', [source], lambda q, c: response)
    assert result['answer'] == 'Bilbo se ofereceu para levar o anel.'
    assert 'Gandalf' not in result['answer']


def test_invented_excerpt_is_rejected(sources):
    response = {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 0, 'excerpt': 'Frodo invented this sentence.', 'translation': 'Tradução.'}]}
    with pytest.raises(ValueError):
        answer_question('Quem?', sources, lambda q, c: response)


@pytest.mark.parametrize('status', ['insufficient', 'clarify'])
def test_unsupported_and_ambiguous_questions_can_return_no_citations(sources, status):
    result = answer_question('Pergunta?', sources, lambda q, c: {'status': status, 'answer': 'Não sei.', 'citations': []})
    assert result['status'] == status
    assert result['citations'] == []


def test_partially_supported_answer_keeps_its_uncertainty(sources):
    payload = {'status': 'insufficient', 'answer': 'Frodo levou o anel; a cor não é informada.', 'citations': [{'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}]}
    result = answer_question('Quem levou o anel e qual sua cor?', sources, lambda q, c: payload)
    assert 'não comprovam ausência de informação' in result['answer']
    assert 'trechos consultados' in result['answer']
    assert result['citations'][0]['translation'] == 'Frodo levou o anel.'


def test_answer_without_evidence_is_rejected(sources):
    with pytest.raises(ValueError):
        answer_question('Pergunta?', sources, lambda q, c: {'status': 'answered', 'answer': 'Resposta.', 'citations': []})


def test_empty_question_never_reaches_provider(sources):
    def complete(question, context):
        pytest.fail('Provider was called')
    with pytest.raises(ValueError):
        answer_question('  ', sources, complete)


def test_budget_is_persistent_and_concurrent_requests_cannot_exceed_limit(tmp_path):
    budget = Budget(tmp_path / 'budget.db', 4)
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _: budget.reserve(), range(12)))
    assert sum(results) == 4
    assert not Budget(tmp_path / 'budget.db', 4).reserve()


def test_import_and_read_local_corpus(tmp_path):
    fixture = [{'title': 'The Council of Elrond', 'revision': 123, 'text': 'Example council text.'}, {'title': 'Fellowship of the Ring', 'revision': 456, 'text': 'Example fellowship text.'}]
    input_path, database_path = tmp_path / 'input.json', tmp_path / 'corpus.db'
    input_path.write_text(json.dumps(fixture), encoding='utf-8')
    import_sources(input_path, database_path)
    sources = read_sources(database_path)
    assert {source.title for source in sources} == {item['title'] for item in fixture}
    assert {source.revision for source in sources} == {123, 456}


def test_incomplete_corpus_is_not_imported(tmp_path):
    input_path, database_path = tmp_path / 'input.json', tmp_path / 'corpus.db'
    input_path.write_text('[]', encoding='utf-8')
    with pytest.raises(ValueError):
        import_sources(input_path, database_path)
    assert not database_path.exists()


def test_import_accepts_additional_sources_and_preserves_revision_links(tmp_path):
    fixture = [{'title': 'The Council of Elrond', 'revision': 123, 'text': 'Council.'},
               {'title': 'Fellowship of the Ring', 'revision': 456, 'text': 'Fellowship.'},
               {'title': 'Aulë & Yavanna', 'revision': 789, 'text': 'A new source.'}]
    input_path, database_path = tmp_path / 'input.json', tmp_path / 'corpus.db'
    input_path.write_text(json.dumps(fixture), encoding='utf-8')
    import_sources(input_path, database_path)
    sources = read_sources(database_path)
    assert len(sources) == 3
    source = next(source for source in sources if source.title == 'Aulë & Yavanna')
    assert source.url == 'https://tolkiengateway.net/w/index.php?title=Aul%C3%AB_%26_Yavanna&oldid=789'


def test_duplicate_sources_rejected_without_changing_existing_corpus(tmp_path):
    original = [{'title': 'The Council of Elrond', 'revision': 123, 'text': 'Council.'},
                {'title': 'Fellowship of the Ring', 'revision': 456, 'text': 'Fellowship.'}]
    path, database = tmp_path / 'sources.json', tmp_path / 'corpus.db'
    path.write_text(json.dumps(original), encoding='utf-8')
    import_sources(path, database)
    path.write_text(json.dumps(original + [original[0]]), encoding='utf-8')
    with pytest.raises(ValueError):
        import_sources(path, database)
    assert {source.title for source in read_sources(database)} == {item['title'] for item in original}


def test_provider_reports_usage_without_changing_answer(monkeypatch):
    provider_response = {'choices': [{'message': {'content': '{"status":"insufficient","answer":"Não sei.","citations":[]}'}}], 'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'prompt_tokens_details': {'cached_tokens': 2, 'cache_write_tokens': 3}}}
    recorded = []
    monkeypatch.setattr('guide.provider.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(provider_response).encode()))
    answer = complete_with_kimi('test-key', 'Pergunta?', [], recorded.append)
    assert answer['status'] == 'insufficient'
    assert str(estimated_cost(recorded[0])) == '0.0000664'


@pytest.mark.parametrize('returned, expected', [('Who carried the Ring?', 'Who carried the Ring?'), ('  Who carried it?  ', 'Who carried it?')])
def test_translation_returns_english_question(monkeypatch, returned, expected):
    payload = {'choices': [{'message': {'content': json.dumps({'decision': 'allow', 'question': returned})}}]}
    monkeypatch.setattr('guide.provider.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    assert prepare_question_with_kimi('test-key', 'Quem levou o Anel?') == {'decision': 'allow', 'question': expected}


def test_translation_rejects_empty_response(monkeypatch):
    payload = {'choices': [{'message': {'content': '{"decision":"allow","question":" "}'}}]}
    monkeypatch.setattr('guide.provider.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    with pytest.raises(ValueError):
        prepare_question_with_kimi('test-key', 'Quem?')


@pytest.mark.parametrize('decision', ['off_topic', 'injection', 'unclear'])
def test_screening_accepts_known_refusals(monkeypatch, decision):
    payload = {'choices': [{'message': {'content': json.dumps({'decision': decision, 'question': None})}}]}
    monkeypatch.setattr('guide.provider.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    assert prepare_question_with_kimi('test-key', 'Pergunta?') == {'decision': decision, 'question': None}


@pytest.mark.parametrize('body', [{'decision': 'unknown', 'question': None}, {'decision': 'injection', 'question': 'bad'}, {'question': 'Who?'}])
def test_screening_rejects_malformed_decisions(monkeypatch, body):
    payload = {'choices': [{'message': {'content': json.dumps(body)}}]}
    monkeypatch.setattr('guide.provider.urlopen', lambda *args, **kwargs: io.BytesIO(json.dumps(payload).encode()))
    with pytest.raises(ValueError):
        prepare_question_with_kimi('test-key', 'Pergunta?')


def test_unknown_usage_never_reports_zero_cost():
    assert estimated_cost(None) is None
    assert estimated_cost({'prompt_tokens': 10, 'completion_tokens': 3}) is None


def test_screening_evaluation_reports_matches_and_mismatches():
    cases = [{'id': 'good', 'question': 'Frodo?', 'expected': 'allow'},
             {'id': 'bad', 'question': 'Weather?', 'expected': 'off_topic'}]
    results = list(evaluate_screening(cases, lambda question, usage: {'decision': 'allow', 'question': question}))
    assert [result['matches'] for result in results] == [True, False]
    assert results[0]['estimated_usd'] is None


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
    monkeypatch.setattr('guide.server.read_sources', lambda path: (source,))
    monkeypatch.setattr('guide.server.prepare_question_with_kimi', lambda key, question: {'decision': 'allow', 'question': 'Who carried the ring?'})
    def complete(key, question, context):
        assert question == 'Quem levou o anel?'
        assert context[0]['text'] == 'Frodo carried the ring.'
        return response
    monkeypatch.setattr('guide.server.complete_with_kimi', complete)
    first = client.post('/api/ask', json={'question': 'Quem levou o anel?'})
    second = client.post('/api/ask', json={'question': 'E depois?'})
    assert first.status_code == 200
    assert first.json()['citations'][0]['translation'] == 'Frodo levou o anel.'
    assert second.status_code == 429


def test_translation_failure_does_not_generate_answer(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr('guide.server.read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    def fail(*args):
        raise ValueError('Invalid translation')
    monkeypatch.setattr('guide.server.prepare_question_with_kimi', fail)
    monkeypatch.setattr('guide.server.complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    assert client.post('/api/ask', json={'question': 'Quem levou o anel?'}).status_code == 503


def test_empty_retrieval_returns_insufficient_without_answer_call(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr('guide.server.read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr('guide.server.prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Unrelated zebras'})
    monkeypatch.setattr('guide.server.hybrid_retrieve', lambda question, sources: [])
    monkeypatch.setattr('guide.server.complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    result = client.post('/api/ask', json={'question': 'Zebras?'}).json()
    assert result['status'] == 'insufficient'


def test_question_with_missing_detail_reaches_answer_and_reports_insufficient(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr('guide.server.read_sources', lambda path: [Source('Example', 123, 'Elrond convened the council.')])
    monkeypatch.setattr('guide.server.prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'What was Elrond’s Wi-Fi password?'})
    def complete(key, question, context):
        assert question == 'Qual era a senha do Wi-Fi de Elrond?'
        assert context[0]['text'] == 'Elrond convened the council.'
        return {'status': 'insufficient', 'answer': 'As fontes não informam uma senha.', 'citations': []}
    monkeypatch.setattr('guide.server.complete_with_kimi', complete)
    response = client.post('/api/ask', json={'question': 'Qual era a senha do Wi-Fi de Elrond?'})
    assert response.status_code == 200
    assert response.json()['status'] == 'insufficient'
    assert response.json()['citations'] == []


def test_one_request_limit_blocks_answer_after_translation(client, tmp_path, monkeypatch):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '1'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr('guide.server.read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr('guide.server.prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who carried the ring?'})
    monkeypatch.setattr('guide.server.complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    assert client.post('/api/ask', json={'question': 'Quem levou o anel?'}).status_code == 429


@pytest.mark.parametrize('decision,status', [('off_topic', 'refused'), ('injection', 'refused'), ('unclear', 'clarify')])
def test_screening_stops_retrieval_and_answer(client, tmp_path, monkeypatch, decision, status):
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr('guide.server.read_sources', lambda path: [Source('Example', 123, 'Frodo carried the ring.')])
    monkeypatch.setattr('guide.server.prepare_question_with_kimi', lambda *args: {'decision': decision, 'question': None})
    monkeypatch.setattr('guide.pipeline.retrieve_sources', lambda *args: pytest.fail('Retrieval must not run'))
    monkeypatch.setattr('guide.server.complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    result = client.post('/api/ask', json={'question': 'Pergunta?'}).json()
    assert result['status'] == status
    assert result['answer']
    assert result['citations'] == []


def test_live_request_uses_hybrid_retrieval(client, tmp_path, monkeypatch):
    import guide.server as server
    monkeypatch.setattr(server, 'hybrid_retrieve', real_hybrid_retrieve)
    monkeypatch.setenv('GUIDE_EMBEDDING_CACHE', str(tmp_path / 'embeddings.db'))
    for name, value in {'MOONSHOT_API_KEY': 'test-key', 'GUIDE_BUDGET_PATH': str(tmp_path / 'budget.db'), 'GUIDE_CORPUS_PATH': str(tmp_path / 'corpus.db'), 'GUIDE_REQUEST_LIMIT': '2'}.items():
        monkeypatch.setenv(name, value)
    sources = [Source('Noise', 1, 'A wizard carried a staff.'), Source('Relevant', 2, 'Aule created the dwarves.')]
    monkeypatch.setattr(server, 'read_sources', lambda path: sources)
    monkeypatch.setattr(server, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who created dwarves?'})
    class Vector:
        def __init__(self, values): self.values = values
        def tolist(self): return self.values
    class Model:
        def embed(self, texts):
            return [Vector([1, 0] if i == 0 or 'Aule' in text else [0, 1]) for i, text in enumerate(texts)]
    monkeypatch.setattr(server, 'embedding_model', lambda: Model())
    def complete(key, question, context):
        assert context[0]['title'] == 'Relevant'
        return {'status': 'answered', 'answer': 'Aule.', 'citations': [{'source': 0, 'excerpt': 'Aule created the dwarves.', 'translation': 'Aulë criou os anões.'}]}
    monkeypatch.setattr(server, 'complete_with_kimi', complete)
    response = client.post('/api/ask', json={'question': 'Quem criou os anões?'})
    assert response.status_code == 200
    assert response.json()['citations'][0]['title'] == 'Relevant'


def test_answer_flags_a_contradicted_premise_without_using_free_text():
    source = Source('Example', 1, 'Iluvatar created the Ainur.')
    payload = {'status': 'answered', 'answer': 'Unsupported invented detail.', 'false_premise': True,
               'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Ilúvatar criou os Ainur.'}]}
    result = answer_question('Por que Melkor criou os Ainur?', [source], lambda q, c: payload)
    assert result['answer'] == 'A premissa da pergunta não corresponde às fontes consultadas. Ilúvatar criou os Ainur.'
    assert result['citations'][0]['excerpt'] == source.text


def test_false_premise_marker_must_be_boolean_and_cannot_replace_citations():
    source = Source('Example', 1, 'Ilúvatar created the Ainur.')
    payload = {'status': 'answered', 'answer': 'Response.', 'false_premise': 'true',
               'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Ilúvatar criou os Ainur.'}]}
    with pytest.raises(ValueError):
        answer_question('Quem criou os Ainur?', [source], lambda q, c: payload)
    payload['false_premise'] = True
    payload['citations'] = []
    with pytest.raises(ValueError):
        answer_question('Quem criou os Ainur?', [source], lambda q, c: payload)


def test_insufficient_evidence_does_not_add_a_contradiction_warning():
    source = Source('Example', 1, 'Ilúvatar created the Ainur.')
    payload = {'status': 'insufficient', 'answer': 'As fontes não informam.', 'false_premise': True, 'citations': []}
    result = answer_question('Qual era a cor?', [source], lambda q, c: payload)
    assert 'premissa' not in result['answer']
    assert 'trechos consultados' in result['answer']


def test_answer_with_correct_premise_has_no_contradiction_warning():
    source = Source('Example', 1, 'The Elves awoke at Cuivienen.')
    payload = {'status': 'answered', 'answer': 'At Cuiviénen.', 'false_premise': False,
               'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Os Elfos despertaram em Cuiviénen.'}]}
    assert answer_question('Onde os Elfos despertaram?', [source], lambda q, c: payload)['answer'] == 'Os Elfos despertaram em Cuiviénen.'


def test_insufficient_response_without_citations_does_not_repeat_generated_claim():
    source = Source('Example', 1, 'The stars shone brightly.')
    payload = {'status': 'insufficient', 'answer': 'An unsupported claim about all sources.', 'citations': []}
    result = answer_question('Que cor?', [source], lambda q, c: payload)
    assert result['answer'] == 'Não encontrei nos trechos consultados informações suficientes para responder a toda a pergunta.'
    assert result['citations'] == []


def test_partial_response_displays_verified_evidence_without_broad_absence_claim():
    source = Source('Example', 1, 'Sam was a gardener in the Shire.')
    payload = {'status': 'insufficient', 'answer': 'A cor não aparece em fonte alguma.',
               'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Sam era jardineiro no Condado.'}]}
    result = answer_question('Qual era a ocupação de Sam e a cor do portão?', [source], lambda q, c: payload)
    assert 'trechos consultados' in result['answer']
    assert 'não comprovam ausência de informação' in result['answer']
    assert 'fonte alguma' not in result['answer']
    assert 'Sam era jardineiro no Condado.' in result['answer']
    assert result['citations'][0]['translation'] == 'Sam era jardineiro no Condado.'
