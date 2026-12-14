import pytest

from guide.sources import Source
from guide.rag.pipeline import run_question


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
