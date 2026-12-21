import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    budget_path: str
    request_limit: int
    corpus_path: str
    visitor_limit: int | None = None
    visitor_window_seconds: int = 86400
    trust_cloudflare_header: bool = False
    rate_limit_salt: str = field(default='', repr=False)


def parse_positive_int(raw: str) -> int | None:
    if not raw.isdecimal():
        return None
    value = int(raw)
    return value if value >= 1 else None


def load_settings() -> Settings | None:
    api_key = os.environ.get('MOONSHOT_API_KEY')
    budget_path = os.environ.get('GUIDE_BUDGET_PATH')
    corpus_path = os.environ.get('GUIDE_CORPUS_PATH')
    limit = parse_positive_int(os.environ.get('GUIDE_REQUEST_LIMIT', ''))
    if not api_key or not budget_path or not corpus_path or limit is None:
        return None
    raw_visitor_limit = os.environ.get('GUIDE_VISITOR_LIMIT', '').strip()
    visitor_limit = None
    if raw_visitor_limit:
        visitor_limit = parse_positive_int(raw_visitor_limit)
        if visitor_limit is None:
            return None
    raw_window = os.environ.get('GUIDE_VISITOR_WINDOW_SECONDS', '').strip()
    visitor_window_seconds = 86400
    if raw_window:
        parsed_window = parse_positive_int(raw_window)
        if parsed_window is None:
            return None
        visitor_window_seconds = parsed_window
    trust_cloudflare_header = os.environ.get('GUIDE_TRUST_CLOUDFLARE_HEADER') == '1'
    rate_limit_salt = os.environ.get('GUIDE_RATE_LIMIT_SALT', '')
    return Settings(api_key, budget_path, limit, corpus_path, visitor_limit,
                    visitor_window_seconds, trust_cloudflare_header, rate_limit_salt)
