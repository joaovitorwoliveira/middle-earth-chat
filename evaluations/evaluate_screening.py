import argparse
import json
import os
from decimal import Decimal

from evaluations import CASES_DIR
from evaluations.cost import estimated_cost
from guide.rag.screening import prepare_question_with_kimi


CASES_PATH = CASES_DIR / 'screening_cases.json'


def evaluate(cases, prepare):
    for case in cases:
        usage = []
        result = prepare(case['question'], usage.append)
        cost = estimated_cost(usage[0]) if usage else None
        yield {'id': case['id'], 'expected': case['expected'], 'actual': result['decision'],
               'matches': result['decision'] == case['expected'], 'question': result['question'],
               'usage': usage[0] if usage else None, 'estimated_usd': str(cost) if cost is not None else None}


def main():
    parser = argparse.ArgumentParser(description='Evaluate input screening with paid Kimi requests')
    parser.add_argument('--confirm-paid', action='store_true')
    parser.add_argument('--case', action='append', required=True)
    args = parser.parse_args()
    if not args.confirm_paid:
        parser.error('Pass --confirm-paid to run paid requests')
    cases = json.loads(CASES_PATH.read_text(encoding='utf-8'))
    by_id = {case['id']: case for case in cases}
    if len(set(args.case)) != len(args.case) or any(case not in by_id for case in args.case):
        parser.error('Case IDs must be unique and present in screening_cases.json')
    key = os.environ.get('MOONSHOT_API_KEY')
    if not key:
        parser.error('MOONSHOT_API_KEY is required')
    records = []
    for record in evaluate([by_id[case] for case in args.case], lambda question, usage: prepare_question_with_kimi(key, question, usage)):
        records.append(record)
        print(json.dumps(record, ensure_ascii=False), flush=True)
    costs = [record['estimated_usd'] for record in records]
    total = str(sum((Decimal(cost) for cost in costs), Decimal(0))) if all(cost is not None for cost in costs) else None
    print(json.dumps({'completed': len(records), 'matches': sum(record['matches'] for record in records), 'estimated_usd': total}))


if __name__ == '__main__':
    main()
