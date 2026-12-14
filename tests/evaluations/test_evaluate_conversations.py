from decimal import Decimal

import pytest

from evaluations import evaluate_conversations
from guide.retrieval.chunks import split_sources
from guide.sources import Source


def turn(question, decision='allow', status='answered', **extra):
    return {'question': question, 'expected_decision': decision, 'expected_status': status,
            'review_guidance': 'Check the turn.', **extra}


def test_conversations_use_live_answers_and_keep_only_two_answered_turns(monkeypatch):
    seen = []

    def evaluate(case, sources, chunks, api_key, *, history, history_truncated):
        seen.append(history)
        return {
            'result': {'status': case['expected_status'], 'answer': f"Answer to {case['question']}", 'citations': []},
            'stages': {'screening': {'decision': case['expected_decision']}},
            'status_match': True, 'retrieval_match': None, 'citation_match': None, 'answer_match': None,
        }, Decimal(0)

    monkeypatch.setattr(evaluate_conversations, 'evaluate_case', evaluate)
    case = {'id': 'history', 'turns': [
        turn('First'), turn('Unclear', 'unclear', 'clarify'), turn('Second'), turn('Third'),
        turn('Follow-up'), turn('After reset', 'unclear', 'clarify', reset=True),
    ]}
    records = list(evaluate_conversations.evaluate_conversation(case, [], [], 'test-key'))
    assert all(record['passed'] for record in records)
    assert [record['history_questions'] for record in records] == [
        [], ['First'], ['First'], ['First', 'Second'], ['Second', 'Third'], [],
    ]
    assert [record['history_truncated'] for record in records] == [False, False, False, False, True, False]
    assert seen[4] == [
        {'question': 'Second', 'answer': 'Answer to Second'},
        {'question': 'Third', 'answer': 'Answer to Third'},
    ]


def test_follow_up_fails_even_with_expected_answer_if_rewrite_changes_referent():
    expected = turn('E quem o capturou?', expected_query_terms=[['Gollum']])
    report = {
        'stages': {'screening': {'decision': 'allow', 'question': 'Who captured Gollum?',
                                 'resolved_question': 'Quem capturou Frodo?'}},
        'result': {'status': 'answered', 'citations': []}, 'status_match': True,
        'retrieval_match': True, 'citation_match': True, 'answer_match': True,
    }
    assert evaluate_conversations.turn_checks(expected, report)['resolved_question'] is False


def test_missing_corpus_revision_is_rejected_before_evaluation():
    source = Source('Example', 1, 'An example passage.')
    case = {'id': 'wrong-revision', 'expected_source_revisions': {'Example': 2},
            'turns': [turn('First'), turn('Second')]}
    with pytest.raises(ValueError, match='different corpus revision'):
        evaluate_conversations.validate_cases([case], [source], split_sources([source]))
