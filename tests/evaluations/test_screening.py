from evaluations.cost import estimated_cost
from evaluations.evaluate_screening import evaluate as evaluate_screening


def test_unknown_usage_never_reports_zero_cost():
    assert estimated_cost(None) is None
    assert estimated_cost({'prompt_tokens': 10, 'completion_tokens': 3}) is None


def test_screening_evaluation_reports_matches_and_mismatches():
    cases = [{'id': 'good', 'question': 'Frodo?', 'expected': 'allow'},
             {'id': 'bad', 'question': 'Weather?', 'expected': 'off_topic'}]
    results = list(evaluate_screening(cases, lambda question, usage: {'decision': 'allow', 'question': question}))
    assert [result['matches'] for result in results] == [True, False]
    assert results[0]['estimated_usd'] is None
