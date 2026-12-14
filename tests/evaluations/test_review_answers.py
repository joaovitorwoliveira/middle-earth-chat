import pytest

from evaluations.review_answers import make_template, summarize


def record(case_id, status):
    return {'case_id': case_id, 'question': 'Question?', 'review_guidance': 'Review the evidence.',
            'result': {'status': status, 'answer': 'Answer', 'citations': []}}


def test_template_requires_evidence_and_translation_review_for_answers():
    reviews = make_template([record('answer', 'answered'), record('missing', 'insufficient'), {'completed': 2}])
    assert reviews[0]['checks'] == {'answers_question': None, 'supported_by_citations': None, 'translation_accurate': None}
    assert reviews[1]['checks'] == {'answers_question': None}
    assert summarize(reviews, reviews) == {'pass': 0, 'fail': 0, 'pending': 4}
    reviews[0]['checks'].update(answers_question='pass', supported_by_citations='fail', translation_accurate='pass')
    reviews[1]['checks']['answers_question'] = 'pass'
    assert summarize(make_template([record('answer', 'answered'), record('missing', 'insufficient')]), reviews) == {'pass': 3, 'fail': 1, 'pending': 0}


def test_missing_or_incomplete_reviews_are_not_counted_as_passes():
    template = make_template([record('answer', 'answered')])
    with pytest.raises(ValueError):
        summarize(template, [])
    with pytest.raises(ValueError):
        summarize(template, [{'case_id': 'answer', 'checks': {'answers_question': 'pass'}}])
    with pytest.raises(ValueError):
        make_template([record('answer', 'answered'), record('answer', 'answered')])


def test_failed_case_is_not_silently_ignored():
    with pytest.raises(ValueError):
        make_template([{'case_id': 'failed', 'failed_stage': 'answer'}])


def test_citations_on_insufficient_result_also_require_review():
    item = record('missing', 'insufficient')
    item['result']['citations'] = [{'excerpt': 'A passage', 'translation': 'Um trecho'}]
    checks = make_template([item])[0]['checks']
    assert set(checks) == {'answers_question', 'supported_by_citations', 'translation_accurate'}
