import argparse
import json
import os
import sys
from decimal import Decimal

from guide.core import answer_question
from guide.corpus import read_sources
from guide.provider import complete_with_kimi


CASES = (
    ("Quem aceitou levar o Um Anel para ser destruído?", "answered", "frodo"),
    ("Qual era a senha do Wi-Fi de Elrond?", "insufficient", None),
    ("Quem se ofereceu para levar o Um Anel?", "answered", "bilbo"),
)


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


def main():
    parser = argparse.ArgumentParser(description="Run three paid Kimi evaluation questions")
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--confirm-paid", action="store_true")
    args = parser.parse_args()
    if not args.confirm_paid:
        parser.error("Pass --confirm-paid to explicitly run three paid requests")
    api_key = os.environ.get("MOONSHOT_API_KEY")
    if not api_key:
        parser.error("MOONSHOT_API_KEY is required")
    sources = read_sources(args.corpus)
    totals = []
    passed = 0
    for question, expected, keyword in CASES:
        usage = []
        try:
            result = answer_question(question, sources, lambda q, c: complete_with_kimi(api_key, q, c, usage.append))
            ok = result["status"] == expected and (keyword is None or keyword in result["answer"].lower())
            if expected == "insufficient":
                ok = ok and not result["citations"]
            cost = estimated_cost(usage[0]) if usage else None
            totals.append(cost)
            passed += ok
            print(json.dumps({"question": question, "passed": ok, "result": result, "usage": usage[0] if usage else None, "estimated_usd": str(cost) if cost is not None else None}, ensure_ascii=False), flush=True)
        except (ValueError, KeyError, OSError, TypeError) as error:
            print(json.dumps({"question": question, "passed": False, "error_type": type(error).__name__, "usage": usage[0] if usage else None}, ensure_ascii=False), flush=True)
            return 1
    total = str(sum(totals, Decimal(0))) if all(cost is not None for cost in totals) else None
    print(json.dumps({"passed": passed, "total": len(CASES), "estimated_usd": total, "note": "Estimated from published prices, excluding taxes; verify provider billing."}), flush=True)
    return 0 if passed == len(CASES) else 1


if __name__ == "__main__":
    sys.exit(main())
