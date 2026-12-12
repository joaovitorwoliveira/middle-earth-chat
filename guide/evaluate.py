import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

from guide.chunks import split_sources
from guide.corpus import read_sources
from guide.pipeline import run_question
from guide.provider import complete_with_kimi, prepare_question_with_kimi
from guide.server import hybrid_retrieve


CASES_PATH = Path(__file__).resolve().parent / "evaluation_cases.json"


def estimated_cost(usage):
    if not isinstance(usage, dict):
        return None
    details = usage.get("prompt_tokens_details")
    if not isinstance(details, dict):
        return None
    prompt, output = usage.get("prompt_tokens"), usage.get("completion_tokens")
    cached, written = details.get("cached_tokens", 0), details.get("cache_write_tokens", 0)
    if any(type(value) is not int or value < 0 for value in (prompt, output, cached, written)) or cached + written > prompt:
        return None
    return (Decimal(prompt - cached) * 2 + Decimal(cached) * Decimal("0.2") + Decimal(output) * 10) / 1000000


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


def main():
    parser = argparse.ArgumentParser(description="Run selected paid Kimi evaluation questions")
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--case", action="append", required=True, help="Case ID; repeat to select more cases")
    parser.add_argument("--cases", default=CASES_PATH, help="Evaluation case JSON file")
    parser.add_argument("--confirm-paid", action="store_true")
    parser.add_argument("--langchain", action="store_true", help="Run the separate LangChain experiment")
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
    source_revisions = [{"title": source.title, "revision": source.revision} for source in sources]
    revisions = {source.title: source.revision for source in sources}
    chunks = split_sources(sources)
    available_ids = {chunk.id for chunk in chunks}
    for case_id in args.case:
        case = by_id[case_id]
        expected_revisions = case.get("expected_source_revisions")
        if not isinstance(expected_revisions, dict) or not expected_revisions or any(revisions.get(title) != revision for title, revision in expected_revisions.items()) or not set(case.get("expected_chunk_ids", [])) <= available_ids:
            parser.error("Case references do not match the corpus revisions or chunks")
    totals = []
    checks = []
    for case_id in args.case:
        case = by_id[case_id]
        question = case["question"]
        usage = []
        stages = {}
        current_stage = ['screening']
        def prepare(q):
            current_stage[0] = 'screening'
            return prepare_question_with_kimi(api_key, q, lambda value: usage.append({'stage': 'screening', 'usage': value}))
        def complete(q, context):
            current_stage[0] = 'answer'
            return complete_with_kimi(api_key, q, context, lambda value: usage.append({'stage': 'answer', 'usage': value}))
        def observe(stage, value):
            current_stage[0] = stage.removesuffix('_started')
            if stage == 'screening':
                stages[stage] = value
            elif stage == 'retrieval':
                stages[stage] = list(dict.fromkeys(chunk.id for source in value for chunk in chunks
                                 if chunk.title == source.title and chunk.revision == source.revision and chunk.text in source.text))
        try:
            if args.langchain:
                from guide.langchain_experiment import build_chain
                result = build_chain(sources, prepare, hybrid_retrieve, complete, observe).invoke(question)
            else:
                result = run_question(question, sources, prepare, complete, observe, retrieve=hybrid_retrieve)
            costs = [estimated_cost(item['usage']) for item in usage]
            cost = sum(costs, Decimal(0)) if costs and all(value is not None for value in costs) else None
            totals.append(cost)
            cited_ids = cited_chunk_ids(result["citations"], sources, chunks)
            expected_ids = case.get("expected_chunk_ids")
            citation_match = bool(set(cited_ids) & set(expected_ids)) if expected_ids is not None else None
            retrieval_match = bool(set(stages['retrieval']) & set(expected_ids)) if expected_ids is not None and 'retrieval' in stages else None
            expected_status = case.get('expected_status')
            status_match = result['status'] == expected_status if expected_status is not None else None
            answer_terms = case.get('expected_answer_any')
            answer_match = any(term.casefold() in result['answer'].casefold() for term in answer_terms) if answer_terms is not None else None
            checks.extend(value for value in (citation_match, status_match, answer_match) if value is not None)
            print(json.dumps({"case_id": case_id, "question": question, "source_revisions": source_revisions, "review_guidance": case["review_guidance"], "stages": stages, "result": result, "cited_chunk_ids": cited_ids, "expected_chunk_ids": expected_ids, "retrieval_match": retrieval_match, "citation_match": citation_match, "expected_status": expected_status, "status_match": status_match, "expected_answer_any": answer_terms, "answer_match": answer_match, "usage": usage, "estimated_usd": str(cost) if cost is not None else None, "manual_review_required": True}, ensure_ascii=False), flush=True)
        except (ValueError, KeyError, IndexError, OSError, TypeError) as error:
            print(json.dumps({"case_id": case_id, "question": question, "failed_stage": current_stage[0], "error_type": type(error).__name__, "stages": stages, "usage": usage}, ensure_ascii=False), flush=True)
            return 1
    total = str(sum(totals, Decimal(0))) if all(cost is not None for cost in totals) else None
    print(json.dumps({"completed": len(args.case), "estimated_usd": total, "note": "Execution completed; answers require manual review. Estimated cost excludes taxes; verify provider billing."}), flush=True)
    return 0 if all(checks) else 1


if __name__ == "__main__":
    sys.exit(main())
