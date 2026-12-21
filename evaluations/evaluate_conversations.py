import argparse
import json
import os
import sys
from collections import deque
from decimal import Decimal
from pathlib import Path
from time import perf_counter

from evaluations import CASES_DIR
from evaluations.evaluate import evaluate_case
from guide.api.schemas import HISTORY_MAX_ANSWER_CHARS, HISTORY_MAX_TURNS, Question
from guide.retrieval.chunks import split_sources
from guide.storage.corpus import read_sources


CASES_PATH = CASES_DIR / 'conversation_cases.json'


def validate_cases(cases, sources, chunks):
    revisions = {source.title: source.revision for source in sources}
    chunk_ids = {chunk.id for chunk in chunks}
    for case in cases:
        required = case['expected_source_revisions']
        if not required or any(revisions.get(title) != revision for title, revision in required.items()):
            raise ValueError(f"{case['id']} references a different corpus revision")
        if len(case['turns']) < 2:
            raise ValueError(f"{case['id']} must have at least two turns")
        for turn in case['turns']:
            Question(question=turn['question'])
            if not set(turn.get('expected_chunk_ids', ())) <= chunk_ids:
                raise ValueError(f"{case['id']} references missing chunks")


def turn_checks(turn, record):
    if 'failed_stage' in record:
        return {'execution': False}
    screening = record['stages']['screening']
    result = record['result']
    checks = {
        'screening': screening['decision'] == turn['expected_decision'],
        'status': record['status_match'],
    }
    if 'expected_query_terms' in turn:
        query = (screening['question'] or '').casefold()
        resolved = screening.get('resolved_question', '').casefold()
        checks['resolved_question'] = bool(resolved) and all(
            any(term.casefold() in query and term.casefold() in resolved for term in alternatives)
            for alternatives in turn['expected_query_terms']
        )
    for key in ('retrieval_match', 'citation_match', 'answer_match'):
        if record[key] is not None:
            checks[key] = record[key]
    if turn['expected_decision'] != 'allow':
        checks['stopped_before_retrieval'] = 'retrieval' not in record['stages'] and not result['citations']
    return checks


def evaluate_conversation(case, sources, chunks, api_key):
    history = deque(maxlen=HISTORY_MAX_TURNS)
    history_truncated = False
    for index, turn in enumerate(case['turns'], 1):
        if turn.get('reset'):
            history.clear()
            history_truncated = False
        case_id = f"{case['id']}:{index}"
        started = perf_counter()
        record, _ = evaluate_case({**turn, 'id': case_id}, sources, chunks, api_key,
                                  history=list(history), history_truncated=history_truncated)
        checks = turn_checks(turn, record)
        yield {
            **record, 'conversation_id': case['id'], 'turn': index,
            'history_questions': [item['question'] for item in history],
            'history_truncated': history_truncated,
            'checks': checks, 'passed': all(checks.values()), 'elapsed_ms': round((perf_counter() - started) * 1000),
        }
        if 'failed_stage' in record:
            return
        if record['result']['status'] == 'answered':
            history_truncated = history_truncated or len(history) == HISTORY_MAX_TURNS
            history.append({'question': turn['question'], 'answer': record['result']['answer'][:HISTORY_MAX_ANSWER_CHARS]})


def main():
    parser = argparse.ArgumentParser(description='Evaluate selected conversations with the Kimi API')
    parser.add_argument('--corpus', required=True)
    parser.add_argument('--cases', type=Path, default=CASES_PATH)
    parser.add_argument('--case', action='append', help='Conversation ID; repeat to select more cases')
    parser.add_argument('--confirm-paid', action='store_true')
    args = parser.parse_args()
    if not args.confirm_paid:
        parser.error('Pass --confirm-paid to explicitly run paid requests')
    api_key = os.environ.get('MOONSHOT_API_KEY')
    if not api_key:
        parser.error('MOONSHOT_API_KEY is required')
    cases = json.loads(args.cases.read_text(encoding='utf-8'))
    by_id = {case['id']: case for case in cases}
    ids = args.case if args.case is not None else list(by_id)
    if len(by_id) != len(cases) or not ids or len(set(ids)) != len(ids) or not set(ids) <= by_id.keys():
        parser.error('Conversation IDs must be unique and present in the case file')
    selected = [by_id[case_id] for case_id in ids]
    sources = read_sources(args.corpus)
    chunks = split_sources(sources)
    try:
        validate_cases(selected, sources, chunks)
    except ValueError as error:
        parser.error(str(error))
    records = []
    for case in selected:
        for record in evaluate_conversation(case, sources, chunks, api_key):
            print(json.dumps(record, ensure_ascii=False), flush=True)
            records.append(record)
    planned = sum(len(case['turns']) for case in selected)
    passed = sum(record['passed'] for record in records)
    costs = [record.get('estimated_usd') for record in records]
    print(json.dumps({
        'planned_turns': planned, 'completed_turns': sum('result' in record for record in records),
        'passed_turns': passed, 'requests_with_usage': sum(len(record['usage']) for record in records),
        'estimated_usd': str(sum(map(Decimal, costs), Decimal(0))) if all(cost is not None for cost in costs) else None,
    }), flush=True)
    return 0 if passed == planned else 1


if __name__ == '__main__':
    sys.exit(main())
