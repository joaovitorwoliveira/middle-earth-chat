import argparse
import json
import os
import sys
from decimal import Decimal
from pathlib import Path

from guide.core import answer_question
from guide.chunks import split_sources
from guide.corpus import read_sources
from guide.provider import complete_with_kimi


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
    parser.add_argument("--confirm-paid", action="store_true")
    args = parser.parse_args()
    if not args.confirm_paid:
        parser.error("Pass --confirm-paid to explicitly run paid requests")
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    by_id = {case["id"]: case for case in cases}
    if len(set(args.case)) != len(args.case) or any(case_id not in by_id for case_id in args.case):
        parser.error("Case IDs must be unique and present in guide/evaluation_cases.json")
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
        if case.get("expected_source_revisions") != revisions or not set(case.get("expected_chunk_ids", [])) <= available_ids:
            parser.error("Case references do not match the corpus revisions or chunks")
    totals = []
    citation_checks = []
    for case_id in args.case:
        case = by_id[case_id]
        question = case["question"]
        usage = []
        try:
            result = answer_question(question, sources, lambda q, c: complete_with_kimi(api_key, q, c, usage.append))
            cost = estimated_cost(usage[0]) if usage else None
            totals.append(cost)
            cited_ids = cited_chunk_ids(result["citations"], sources, chunks)
            expected_ids = case.get("expected_chunk_ids")
            citation_match = bool(set(cited_ids) & set(expected_ids)) if expected_ids is not None else None
            if citation_match is not None:
                citation_checks.append(citation_match)
            print(json.dumps({"case_id": case_id, "question": question, "source_revisions": source_revisions, "review_guidance": case["review_guidance"], "result": result, "cited_chunk_ids": cited_ids, "expected_chunk_ids": expected_ids, "citation_match": citation_match, "usage": usage[0] if usage else None, "estimated_usd": str(cost) if cost is not None else None, "manual_review_required": True}, ensure_ascii=False), flush=True)
        except (ValueError, KeyError, OSError, TypeError) as error:
            print(json.dumps({"case_id": case_id, "question": question, "error_type": type(error).__name__, "usage": usage[0] if usage else None}, ensure_ascii=False), flush=True)
            return 1
    total = str(sum(totals, Decimal(0))) if all(cost is not None for cost in totals) else None
    print(json.dumps({"completed": len(args.case), "estimated_usd": total, "note": "Execution completed; answers require manual review. Estimated cost excludes taxes; verify provider billing."}), flush=True)
    return 0 if all(citation_checks) else 1


if __name__ == "__main__":
    sys.exit(main())
