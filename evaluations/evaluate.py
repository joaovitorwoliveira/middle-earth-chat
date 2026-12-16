import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

from evaluations import CASES_DIR
from evaluations.cost import estimated_cost
from guide.rag.answer import complete_with_kimi, review_with_kimi
from guide.rag.pipeline import run_question
from guide.rag.screening import prepare_question_with_kimi
from guide.retrieval.chunks import split_sources
from guide.retrieval.embeddings import hybrid_retrieve
from guide.storage.corpus import read_sources


CASES_PATH = CASES_DIR / "evaluation_cases.json"


def cited_chunk_ids(citations, sources, chunks):
    ids = set()
    for citation in citations:
        for source in sources:
            if source.title != citation["title"]:
                continue
            excerpt = citation["excerpt"]
            position = source.text.find(excerpt)
            while position >= 0:
                end = position + len(excerpt)
                ids.update(chunk.id for chunk in chunks if chunk.title == source.title and chunk.start < end and chunk.end > position)
                position = source.text.find(excerpt, position + 1)
    return sorted(ids)


def answer_report(case, result, sources, chunks, stages, usage, cost):
    cited_ids = cited_chunk_ids(result["citations"], sources, chunks)
    expected_ids = case.get("expected_chunk_ids")
    citation_match = retrieval_match = None
    if expected_ids is not None:
        expected = set(expected_ids)
        citation_match = bool(expected.intersection(cited_ids))
        if "retrieval" in stages:
            retrieval_match = bool(expected.intersection(stages["retrieval"]))
    status = case.get("expected_status")
    terms = case.get("expected_answer_any")
    answer_match = None
    if terms is not None:
        answer_match = any(term.casefold() in result["answer"].casefold() for term in terms)
    return {
        "case_id": case["id"],
        "question": case["question"],
        "source_revisions": [{"title": source.title, "revision": source.revision} for source in sources],
        "review_guidance": case["review_guidance"],
        "stages": stages,
        "result": result,
        "cited_chunk_ids": cited_ids,
        "expected_chunk_ids": expected_ids,
        "retrieval_match": retrieval_match,
        "citation_match": citation_match,
        "expected_status": status,
        "status_match": result["status"] == status if status is not None else None,
        "expected_answer_any": terms,
        "answer_match": answer_match,
        "usage": usage,
        "estimated_usd": str(cost) if cost is not None else None,
        "manual_review_required": True,
    }


def evaluate_case(case, sources, chunks, api_key, *, history=(), history_truncated=False):
    question = case["question"]
    usage = []
    stages = {}
    current_stage = 'screening'

    def prepare(q):
        def record(value):
            usage.append({'stage': 'screening', 'usage': value})
        if history:
            return prepare_question_with_kimi(api_key, q, record, history=history)
        return prepare_question_with_kimi(api_key, q, record)

    def complete(q, context):
        return complete_with_kimi(api_key, q, context, lambda value: usage.append({'stage': 'answer', 'usage': value}))

    def review(pairs):
        count = len(usage)
        supported = review_with_kimi(api_key, pairs, lambda value: usage.append({'stage': 'review', 'usage': value}))
        if len(usage) == count:
            usage.append({'stage': 'review', 'usage': None})
        stages['supported_reply_ids'] = sorted(supported)
        return supported

    def observe(stage, value):
        nonlocal current_stage
        current_stage = stage.removesuffix('_started')
        if stage == 'screening':
            stages[stage] = value
        elif stage == 'retrieval':
            ids = (
                chunk.id for source in value for chunk in chunks
                if chunk.title == source.title and chunk.revision == source.revision and chunk.text in source.text
            )
            stages[stage] = list(dict.fromkeys(ids))

    try:
        result = run_question(question, sources, prepare, complete, observe, retrieve=hybrid_retrieve,
                              history_truncated=history_truncated, review=review)
        costs = [estimated_cost(item['usage']) for item in usage]
        cost = sum(costs, Decimal(0)) if costs and all(value is not None for value in costs) else None
        if stages.get('screening', {}).get('history_expired'):
            cost = Decimal(0)
        return answer_report(case, result, sources, chunks, stages, usage, cost), cost
    except (ValueError, KeyError, IndexError, OSError, TypeError) as error:
        return {
            "case_id": case["id"],
            "question": question,
            "failed_stage": current_stage,
            "error_type": type(error).__name__,
            "stages": stages,
            "usage": usage,
        }, None


def main():
    parser = argparse.ArgumentParser(description="Run selected paid Kimi evaluation questions")
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--case", action="append", required=True, help="Case ID; repeat to select more cases")
    parser.add_argument("--cases", default=CASES_PATH, help="Evaluation case JSON file")
    parser.add_argument("--confirm-paid", action="store_true")
    args = parser.parse_args()
    if not args.confirm_paid:
        parser.error("Pass --confirm-paid to explicitly run paid requests")
    cases = json.loads(Path(args.cases).read_text(encoding="utf-8"))
    by_id = {case["id"]: case for case in cases}
    if len(set(args.case)) != len(args.case) or any(case_id not in by_id for case_id in args.case):
        parser.error("Case IDs must be unique and present in the selected case file")
    api_key = os.environ.get("MOONSHOT_API_KEY")
    if not api_key:
        parser.error("MOONSHOT_API_KEY is required")
    sources = read_sources(args.corpus)
    revisions = {source.title: source.revision for source in sources}
    chunks = split_sources(sources)
    available_ids = {chunk.id for chunk in chunks}
    for case_id in args.case:
        case = by_id[case_id]
        expected_revisions = case.get("expected_source_revisions")
        if (not isinstance(expected_revisions, dict)
                or not expected_revisions
                or any(revisions.get(title) != revision for title, revision in expected_revisions.items())
                or not set(case.get("expected_chunk_ids", [])) <= available_ids):
            parser.error("Case references do not match the corpus revisions or chunks")
    totals = []
    checks = []
    for case_id in args.case:
        record, cost = evaluate_case(by_id[case_id], sources, chunks, api_key)
        print(json.dumps(record, ensure_ascii=False), flush=True)
        if "failed_stage" in record:
            return 1
        totals.append(cost)
        checks.extend(record[key] for key in ("citation_match", "status_match", "answer_match")
                      if record[key] is not None)
    total = str(sum(totals, Decimal(0))) if all(cost is not None for cost in totals) else None
    print(json.dumps({"completed": len(args.case), "estimated_usd": total, "note": "Execution completed; answers require manual review. Estimated cost excludes taxes; verify provider billing."}), flush=True)
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
