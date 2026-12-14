import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    api_key: str = field(repr=False)
    budget_path: str
    request_limit: int
    corpus_path: str


def load_settings() -> Settings | None:
    api_key = os.environ.get('MOONSHOT_API_KEY')
    budget_path = os.environ.get('GUIDE_BUDGET_PATH')
    corpus_path = os.environ.get('GUIDE_CORPUS_PATH')
    raw_limit = os.environ.get('GUIDE_REQUEST_LIMIT', '')
    if not api_key or not budget_path or not corpus_path or not raw_limit.isdecimal():
        return None
    limit = int(raw_limit)
    if limit < 1:
        return None
    return Settings(api_key, budget_path, limit, corpus_path)
