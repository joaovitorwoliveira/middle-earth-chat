import argparse
import json
from pathlib import Path


DIMENSIONS = ('answers_question', 'supported_by_citations', 'translation_accurate')


def make_template(records):
    reviews = []
    seen = set()
    for record in records:
        if 'case_id' not in record:
            continue
        case_id = record['case_id']
        if case_id in seen or 'result' not in record:
            raise ValueError('Each case must appear once and contain a result')
        seen.add(case_id)
        result = record['result']
        dimensions = DIMENSIONS if result['status'] == 'answered' or result['citations'] else DIMENSIONS[:1]
        if 'conversation_id' in record:
            dimensions += ('natural_tone',)
            if record['history_questions']:
                dimensions += ('context_preserved',)
        reviews.append({'case_id': case_id, 'question': record['question'],
                        'review_guidance': record['review_guidance'], 'result': result,
                        'checks': {dimension: None for dimension in dimensions}, 'notes': ''})
    if not reviews:
        raise ValueError('No completed cases found')
    return reviews


def summarize(template, reviews):
    expected = {item['case_id']: item for item in template}
    supplied = {}
    for item in reviews:
        case_id = item['case_id']
        if case_id in supplied or case_id not in expected:
            raise ValueError('Review case IDs must be unique and match the report')
        checks = item['checks']
        if set(checks) != set(expected[case_id]['checks']) or any(value not in ('pass', 'fail', None) for value in checks.values()):
            raise ValueError('Each required check must be pass, fail, or null')
        supplied[case_id] = checks
    if set(supplied) != set(expected):
        raise ValueError('Every reported case needs a review')
    counts = {'pass': 0, 'fail': 0, 'pending': 0}
    for checks in supplied.values():
        for value in checks.values():
            counts[value if value is not None else 'pending'] += 1
    return counts


def main():
    parser = argparse.ArgumentParser(description='Prepare or summarize a manual review of real answer evaluation results')
    parser.add_argument('report', help='JSON Lines report produced by evaluations.evaluate')
    parser.add_argument('--reviews', help='Completed JSON review file; omit to create a template')
    args = parser.parse_args()
    try:
        records = [json.loads(line) for line in Path(args.report).read_text(encoding='utf-8').splitlines() if line.strip()]
        template = make_template(records)
        if args.reviews:
            reviews = json.loads(Path(args.reviews).read_text(encoding='utf-8'))
            result = summarize(template, reviews)
        else:
            result = template
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
