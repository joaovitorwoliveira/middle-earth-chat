import pytest

from guide.rag.answer import answer_question
from guide.sources import Source


@pytest.fixture
def sources():
    return [Source('Example', 123, 'Frodo carried the ring. The group departed together.')]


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
