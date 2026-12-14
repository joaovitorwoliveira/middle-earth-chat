from decimal import Decimal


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
