import json
import sys

import pytest

from guide import evaluate
from guide.core import Source
from guide.chunks import split_sources


def test_selected_case_reports_answer_for_manual_review(tmp_path, monkeypatch, capsys):
    source = Source('Example', 123, 'Frodo carried the ring.')
    chunk_id = split_sources([source])[0].id
    response = {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'title': 'Example', 'excerpt': 'Frodo carried the ring.'}]}
    case = {'id': 'frodo-bearer', 'question': 'Quem?', 'review_guidance': 'Review.', 'expected_source_revisions': {'Example': 123}, 'expected_chunk_ids': [chunk_id]}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]), encoding='utf-8')
    monkeypatch.setattr(evaluate, 'CASES_PATH', path)
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'frodo-bearer', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    monkeypatch.setattr(evaluate, 'answer_question', lambda *args: response)
    assert evaluate.main() == 0
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert records[0]['case_id'] == 'frodo-bearer'
    assert records[0]['manual_review_required']
    assert records[0]['citation_match']
    assert 'passed' not in records[0]
    assert records[1]['completed'] == 1


def test_wrong_citation_fails_the_objective_check(tmp_path, monkeypatch):
    source = Source('Example', 123, 'Frodo ' * 100 + 'Bilbo ' * 100)
    chunks = split_sources([source])
    case = {'id': 'case', 'question': 'Quem?', 'review_guidance': 'Review.', 'expected_source_revisions': {'Example': 123}, 'expected_chunk_ids': [chunks[0].id]}
    response = {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'title': 'Example', 'excerpt': chunks[1].text}]}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]), encoding='utf-8')
    monkeypatch.setattr(evaluate, 'CASES_PATH', path)
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--case', 'case', '--confirm-paid'])
    monkeypatch.setenv('MOONSHOT_API_KEY', 'fake')
    monkeypatch.setattr(evaluate, 'read_sources', lambda path: [source])
    monkeypatch.setattr(evaluate, 'answer_question', lambda *args: response)
    assert evaluate.main() == 1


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
