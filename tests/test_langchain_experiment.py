import pytest
from guide.core import Source
from guide.langchain_experiment import build_chain
from guide.pipeline import run_question


@pytest.mark.parametrize('decision', ['allow', 'off_topic', 'injection', 'unclear'])
def test_experiment_matches_existing_flow_and_stages(decision):
    sources = [Source('Example', 1, 'Frodo carried the ring.')]
    prepare = lambda q: {'decision': decision, 'question': 'Who carried the ring?' if decision == 'allow' else None}
    retrieve = lambda q, docs: docs
    complete = lambda q, ctx: {'status': 'answered', 'answer': 'Frodo.', 'citations': [{'source': 0, 'excerpt': sources[0].text, 'translation': 'Frodo levou o anel.'}]}
    existing, experimental = [], []
    expected = run_question('Quem levou o anel?', sources, prepare, complete, lambda stage, value: existing.append(stage), retrieve)
    actual = build_chain(sources, prepare, retrieve, complete, lambda stage, value: experimental.append(stage)).invoke('Quem levou o anel?')
    assert actual == expected
    assert experimental == existing


def test_experiment_skips_answer_when_no_sources():
    def fail(*args): pytest.fail('Answer must not be called')
    chain = build_chain([], lambda q: {'decision': 'allow', 'question': 'Question?'}, lambda q, sources: [], fail)
    assert chain.invoke('Pergunta?')['status'] == 'insufficient'


def test_experiment_rejects_invented_citation():
    source = Source('Example', 1, 'Frodo carried the ring.')
    chain = build_chain([source], lambda q: {'decision': 'allow', 'question': 'Question?'}, lambda q, sources: sources,
                        lambda q, ctx: {'status': 'answered', 'answer': 'Invented.', 'citations': [{'source': 0, 'excerpt': 'This is an invented excerpt.', 'translation': 'Inventado.'}]})
    with pytest.raises(ValueError):
        chain.invoke('Pergunta?')


def test_evaluator_langchain_flag_keeps_stages_and_validates_answer(tmp_path, monkeypatch, capsys):
    import json
    import sys
    from guide import evaluate
    source = Source('Example', 1, 'Frodo carried the ring.')
    case = {'id': 'case', 'question': 'Quem?', 'expected_status': 'answered', 'review_guidance': 'Check Frodo.', 'expected_source_revisions': {'Example': 1}}
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps([case]))
    monkeypatch.setattr(sys, 'argv', ['evaluate', '--corpus', 'unused', '--cases', str(path), '--case', 'case', '--confirm-paid', '--langchain'])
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
