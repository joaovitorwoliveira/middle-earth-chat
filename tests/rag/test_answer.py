import json

import pytest

from guide.rag.answer import answer_question
from guide.rag.citations import citation_previews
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
    assert 'não consegui confirmar o restante' in result['answer']
    assert 'trechos que encontrei' in result['answer']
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
    assert result['answer'] == 'Pelo que encontrei, foi um pouco diferente. Ilúvatar criou os Ainur.'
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
    assert 'Pelo que encontrei, foi um pouco diferente' not in result['answer']
    assert 'trechos que encontrei' in result['answer']


def test_answer_with_correct_premise_has_no_contradiction_warning():
    source = Source('Example', 1, 'The Elves awoke at Cuivienen.')
    payload = {'status': 'answered', 'answer': 'At Cuiviénen.', 'false_premise': False,
               'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Os Elfos despertaram em Cuiviénen.'}]}
    assert answer_question('Onde os Elfos despertaram?', [source], lambda q, c: payload)['answer'] == 'Os Elfos despertaram em Cuiviénen.'


def test_insufficient_response_without_citations_does_not_repeat_generated_claim():
    source = Source('Example', 1, 'The stars shone brightly.')
    payload = {'status': 'insufficient', 'answer': 'An unsupported claim about all sources.', 'citations': []}
    result = answer_question('Que cor?', [source], lambda q, c: payload)
    assert result['answer'] == 'Não consegui confirmar isso nos trechos que encontrei.'
    assert result['citations'] == []


def test_partial_response_displays_verified_evidence_without_broad_absence_claim():
    source = Source('Example', 1, 'Sam was a gardener in the Shire.')
    payload = {'status': 'insufficient', 'answer': 'A cor não aparece em fonte alguma.',
               'citations': [{'source': 0, 'excerpt': source.text, 'translation': 'Sam era jardineiro no Condado.'}]}
    result = answer_question('Qual era a ocupação de Sam e a cor do portão?', [source], lambda q, c: payload)
    assert 'trechos que encontrei' in result['answer']
    assert 'não consegui confirmar o restante' in result['answer']
    assert 'fonte alguma' not in result['answer']
    assert 'Sam era jardineiro no Condado.' in result['answer']
    assert result['citations'][0]['translation'] == 'Sam era jardineiro no Condado.'


def test_conversational_segments_stream_without_changing_source_translations(sources):
    citations = [
        {'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.',
         'reply': 'Foi Frodo quem levou o anel.'},
        {'source': 0, 'excerpt': 'The group departed together.', 'translation': 'O grupo partiu junto.',
         'reply': 'E o grupo partiu junto.'},
    ]
    payload = {'status': 'answered', 'answer': 'Invented claim.', 'false_premise': False, 'citations': citations}
    previews = []
    observe = citation_previews(sources, previews.append)
    text = json.dumps(payload)
    observe(text[:text.index('},') + 1])
    observe(text)
    result = answer_question('Quem levou o anel e como o grupo partiu?', sources, lambda q, c: payload)
    assert result['answer'] == 'Foi Frodo quem levou o anel. E o grupo partiu junto.'
    assert previews == ['Foi Frodo quem levou o anel.', result['answer']]
    assert result['citations'][0]['translation'] == 'Frodo levou o anel.'
    assert 'reply' not in result['citations'][0]


@pytest.mark.parametrize('reply', [
    None, [], ' ', 'Foi ele.', 'Gandalf ajudou Frodo.', 'Frodo levou 2 anéis.',
    'Frodo não levou o anel.', 'O anel levou Frodo.', 'Frodo levou o anel até Mordor.',
])
def test_risky_or_invalid_segment_uses_translation(sources, reply):
    citation = {'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.', 'reply': reply}
    payload = {'status': 'answered', 'answer': 'Frodo.', 'citations': [citation]}
    result = answer_question('Quem levou o anel?', sources, lambda q, c: payload)
    assert result['answer'] == citation['translation']


def test_segment_cannot_remove_negation():
    source = Source('Example', 123, 'Sam did not carry the ring.')
    citation = {'source': 0, 'excerpt': source.text, 'translation': 'Sam não levou o anel.', 'reply': 'Sam levou o anel.'}
    payload = {'status': 'answered', 'answer': 'Sam.', 'citations': [citation]}
    result = answer_question('Foi Sam?', [source], lambda q, c: payload)
    assert result['answer'] == citation['translation']


@pytest.mark.parametrize('translation,reply', [
    ('Lina foi levada ao castelo, onde foi recebida pela rainha.', 'Lina foi recebida pela rainha.'),
    ('Lina conseguiu encontrar a chave.', 'Foi Lina quem encontrou a chave.'),
    ('Lina, que era a guia, abriu o portão. O grupo entrou.', 'Lina abriu o portão.'),
])
def test_short_reply_preserves_the_full_translation(sources, translation, reply):
    citation = {'source': 0, 'excerpt': sources[0].text, 'translation': translation, 'reply': reply}
    payload = {'status': 'answered', 'answer': 'Ignored.', 'citations': [citation]}
    result = answer_question('O que aconteceu?', sources, lambda q, c: payload)
    assert result['answer'] == reply
    assert result['citations'][0]['translation'] == translation


@pytest.mark.parametrize('translation,reply', [
    ('Lina foi avisada. Ana foi ao castelo, onde foi presa.', 'Lina foi presa.'),
    ('Lina foi avisada e Ana foi ao castelo, onde foi presa.', 'Lina foi presa.'),
    ('Lina tentou encontrar a chave.', 'Lina encontrou a chave.'),
    ('Lina abriu o portão. Talvez o grupo tenha entrado.', 'O grupo entrou.'),
])
def test_short_reply_cannot_switch_actors_or_invent_success(sources, translation, reply):
    citation = {'source': 0, 'excerpt': sources[0].text, 'translation': translation, 'reply': reply}
    payload = {'status': 'answered', 'answer': 'Ignored.', 'citations': [citation]}
    result = answer_question('O que aconteceu?', sources, lambda q, c: payload)
    assert result['answer'] == translation


@pytest.mark.parametrize('status', ['answered', 'insufficient'])
def test_corrections_and_partial_answers_keep_full_evidence(sources, status):
    citation = {'source': 0, 'excerpt': 'Frodo carried the ring.', 'translation': 'Frodo levou o anel.',
                'reply': 'Foi Frodo quem levou o anel.'}
    payload = {'status': status, 'answer': 'Ignored.', 'false_premise': status == 'answered', 'citations': [citation]}
    result = answer_question('Foi Sam?', sources, lambda q, c: payload)
    assert citation['translation'] in result['answer']
    assert citation['reply'] not in result['answer']
