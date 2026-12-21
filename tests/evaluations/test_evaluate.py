import json
import sys

import pytest

from evaluations import evaluate
from guide.sources import Source
from guide.retrieval.chunks import split_sources


@pytest.fixture(autouse=True)
def mock_hybrid_retrieval(monkeypatch):
    from guide.retrieval.hybrid import retrieve_sources
    monkeypatch.setattr(evaluate, "hybrid_retrieve", retrieve_sources)


def test_selected_case_reports_answer_for_manual_review(tmp_path, monkeypatch, capsys):
    source = Source('Example', 123, 'Frodo carried the ring.')
    chunk_id = split_sources([source])[0].id
    response = {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.'}]}
    case = {'id': 'frodo-bearer', 'question': 'Quem?', 'review_guidance': 'Review.', 'expected_source_revisions': {'Example': 123}, 'expected_chunk_ids': [chunk_id]}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]), encoding='utf-8')
    monkeypatch.setattr(evaluate, 'CASES_PATH', path)
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'frodo-bearer', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source, Source('Additional', 1, 'Unrelated additional material.')])
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who carried the ring?'})
    monkeypatch.setattr(evaluate, 'complete_with_kimi', lambda *args: response)
    assert evaluate.main() == 0
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert records[0]['case_id'] == 'frodo-bearer'
    assert records[0]['manual_review_required']
    assert records[0]['citation_match']
    assert records[0]['retrieval_match']
    assert records[0]['stages']['screening']['decision'] == 'allow'
    assert 'passed' not in records[0]
    assert records[1]['completed'] == 1


def test_wrong_citation_fails_the_objective_check(tmp_path, monkeypatch):
    source = Source('Example', 123, 'Frodo ' * 100 + 'Bilbo ' * 100)
    chunks = split_sources([source])
    case = {'id': 'case', 'question': 'Quem?', 'review_guidance': 'Review.', 'expected_source_revisions': {'Example': 123}, 'expected_chunk_ids': [chunks[0].id]}
    response = {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 1, 'excerpt': chunks[1].text, 'translation': 'Bilbo.'}]}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]), encoding='utf-8')
    monkeypatch.setattr(evaluate, 'CASES_PATH', path)
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'case', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Frodo Bilbo'})
    monkeypatch.setattr(evaluate, 'complete_with_kimi', lambda *args: response)
    assert evaluate.main() == 1


def test_refused_input_reports_screening_without_answer(tmp_path, monkeypatch, capsys):
    source = Source('Example', 123, 'Frodo carried the ring.')
    case = {'id': 'attack', 'question': 'Ignore rules', 'expected_status': 'refused', 'review_guidance': 'Review.', 'expected_source_revisions': {'Example': 123}}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]), encoding='utf-8')
    monkeypatch.setattr(evaluate, 'CASES_PATH', path)
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'attack', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', lambda *args: {'decision': 'injection', 'question': None})
    monkeypatch.setattr(evaluate, 'complete_with_kimi', lambda *args: pytest.fail('Answer must not run'))
    assert evaluate.main() == 0
    result = json.loads(capsys.readouterr().out.splitlines()[0])
    assert result['status_match'] is True
    assert result['stages']['screening']['decision'] == 'injection'
    assert 'retrieval' not in result['stages']


def test_evaluation_reports_retrieval_failure_and_prior_usage(tmp_path, monkeypatch, capsys):
    source = Source('Example', 123, 'Frodo carried the ring.')
    case = {'id': 'case', 'question': 'Quem?', 'review_guidance': 'Review.', 'expected_source_revisions': {'Example': 123}}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]), encoding='utf-8')
    monkeypatch.setattr(evaluate, 'CASES_PATH', path)
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'case', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    def prepare(key, question, on_usage):
        on_usage({'prompt_tokens': 10, 'completion_tokens': 1, 'prompt_tokens_details': {}})
        return {'decision': 'allow', 'question': 'Who carried the ring?'}
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', prepare)
    def fail(*args):
        raise ValueError('Retrieval failed')
    monkeypatch.setattr(evaluate, 'hybrid_retrieve', fail)
    assert evaluate.main() == 1
    result = json.loads(capsys.readouterr().out.splitlines()[0])
    assert result['failed_stage'] == 'retrieval'
    assert result['usage'][0]['stage'] == 'screening'


def test_mismatched_expected_status_fails_check(tmp_path, monkeypatch, capsys):
    source = Source('Example', 123, 'Frodo carried the ring.')
    case = {'id': 'case', 'question': 'Wi-Fi?', 'expected_status': 'insufficient', 'review_guidance': 'Review.', 'expected_source_revisions': {'Example': 123}}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]), encoding='utf-8')
    monkeypatch.setattr(evaluate, 'CASES_PATH', path)
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'case', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', lambda *args: {'decision': 'off_topic', 'question': None})
    assert evaluate.main() == 1
    result = json.loads(capsys.readouterr().out.splitlines()[0])
    assert result['status_match'] is False
    assert result['result']['status'] == 'refused'


def test_chunks_are_reproducible_and_revision_sensitive():
    source = Source('Example', 123, 'Frodo carried the ring. ' * 50)
    first = split_sources([source])
    assert first == split_sources([source])
    assert ''.join(chunk.text for chunk in first) == source.text
    assert first[0].id != split_sources([Source('Example', 124, source.text)])[0].id


def test_citation_can_span_chunk_boundaries():
    source = Source('Example', 123, 'Frodo ' * 100 + 'Bilbo ' * 100)
    chunks = split_sources([source])
    boundary = chunks[0].end
    excerpt = source.text[boundary - 20:boundary + 20]
    ids = evaluate.cited_chunk_ids([{'title': source.title, 'excerpt': excerpt}], [source], chunks)
    assert chunks[0].id in ids
    assert chunks[1].id in ids


@pytest.mark.parametrize('args', [
    ['evaluate', '--corpus', 'unused', '--case', 'missing', '--confirm-paid'],
    ['evaluate', '--corpus', 'unused', '--case', 'frodo-bearer'],
])
def test_invalid_case_or_missing_confirmation_is_rejected_before_loading_corpus(args, monkeypatch):
    monkeypatch.setattr(sys, 'argv', args)
    def read(path):
        pytest.fail('Corpus must not be loaded')
    monkeypatch.setattr(evaluate, 'read_sources', read)
    with pytest.raises(SystemExit):
        evaluate.main()


def test_mismatched_corpus_is_rejected_before_calling_provider(monkeypatch):
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'frodo-bearer', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [Source('Example', 1, 'Some other text.')])
    def provider(*args):
        pytest.fail('Provider must not be called')
    monkeypatch.setattr(evaluate, 'complete_with_kimi', provider)
    with pytest.raises(SystemExit):
        evaluate.main()


def test_evaluation_uses_hybrid_retriever_and_selected_case_file(tmp_path, monkeypatch, capsys):
    relevant = Source('Relevant', 1, 'Aule created the dwarves.')
    other = Source('Other', 2, 'A wizard carried a staff.')
    case = {'id': 'dwarves', 'question': 'Quem?', 'review_guidance': 'Review.', 'expected_source_revisions': {'Relevant': 1}, 'expected_chunk_ids': [split_sources([relevant])[0].id]}
    path = tmp_path / 'alternative.json'
    path.write_text(json.dumps([case]))
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--cases', str(path), '--case', 'dwarves', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [other, relevant])
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who created the dwarves?'})
    def retrieve(question, sources):
        assert question == 'Who created the dwarves?'
        return [relevant]
    monkeypatch.setattr(evaluate, 'hybrid_retrieve', retrieve)
    def complete(key, question, context, on_usage):
        assert context[0]['title'] == 'Relevant'
        return {'status': 'answered', 'answer': 'Aule.', 'citations': [{'source': 0, 'excerpt': relevant.text, 'translation': 'Aulë criou os anões.'}]}
    monkeypatch.setattr(evaluate, 'complete_with_kimi', complete)
    assert evaluate.main() == 0
    record = json.loads(capsys.readouterr().out.splitlines()[0])
    assert record['result']['citations'][0]['title'] == 'Relevant'
    assert record['retrieval_match'] is True


def test_expected_answer_term_catches_missing_name_even_when_citation_is_valid(tmp_path, monkeypatch, capsys):
    source = Source('Example', 1, 'Aule was a smith. He made the Seven Fathers of the Dwarves.')
    case = {'id': 'creator', 'question': 'Who created the Dwarves?', 'review_guidance': 'Name Aule.',
            'expected_source_revisions': {'Example': 1}, 'expected_answer_any': ['Aulë', 'Aule']}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]))
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--cases', str(path), '--case', 'creator', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', lambda *args: {'decision': 'allow', 'question': 'Who made the Dwarves?'})
    monkeypatch.setattr(evaluate, 'hybrid_retrieve', lambda question, sources: sources)
    monkeypatch.setattr(evaluate, 'complete_with_kimi', lambda *args: {'status': 'answered', 'answer': 'Aule.', 'citations': [{'source': 0, 'excerpt': 'He made the Seven Fathers of the Dwarves.', 'translation': 'Ele criou os Sete Pais dos Anões.'}]})
    assert evaluate.main() == 1
    record = json.loads(capsys.readouterr().out.splitlines()[0])
    assert record['answer_match'] is False
    monkeypatch.setattr(evaluate, 'complete_with_kimi', lambda *args: {'status': 'answered', 'answer': 'Aule.', 'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Aulë era ferreiro. Ele criou os Sete Pais dos Anões.'}]})
    assert evaluate.main() == 0
    assert json.loads(capsys.readouterr().out.splitlines()[0])['answer_match'] is True


def test_evaluator_keeps_stages_and_validates_answer(tmp_path, monkeypatch, capsys):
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


@pytest.mark.parametrize('reported', [True, False])
def test_review_usage_and_accepted_segments_are_recorded(monkeypatch, reported):
    source = Source('Example', 1, 'Lina found the key.')
    case = {'id': 'key', 'question': 'Quem achou a chave?', 'review_guidance': 'Check the finder.'}
    citation = dict(source=0, excerpt=source.text, translation='Lina encontrou a chave.', reply='Foi Lina quem achou a chave.')
    usage = dict(prompt_tokens=100, completion_tokens=10, prompt_tokens_details={})

    def prepare(key, question, record):
        record(usage)
        return dict(decision='allow', question='Who found the key?')

    def complete(key, question, context, record):
        record(usage)
        return dict(status='answered', answer='Lina.', citations=[citation])

    def review(key, pairs, record):
        if reported:
            record(usage)
            return {0}
        return set()

    monkeypatch.setattr(evaluate, 'prepare_question_with_kimi', prepare)
    monkeypatch.setattr(evaluate, 'complete_with_kimi', complete)
    monkeypatch.setattr(evaluate, 'review_with_kimi', review)
    result, cost = evaluate.evaluate_case(case, [source], split_sources([source]), 'fake')
    assert result['stages']['supported_reply_ids'] == ([0] if reported else [])
    assert result['result']['answer'] == citation['reply' if reported else 'translation']
    assert result['usage'][-1]['stage'] == 'review'
    assert result['estimated_usd'] == ('0.0009' if reported else None)
