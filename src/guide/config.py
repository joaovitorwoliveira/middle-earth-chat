import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    api_key: str | None = field(repr=False)
    budget_path: str | None
    request_limit: int | None
    corpus_path: str | None

    @property
    def ready(self):
        return bool(self.api_key and self.budget_path and self.corpus_path and self.request_limit)


def load_settings():
    raw_limit = os.environ.get("GUIDE_REQUEST_LIMIT")
    limit = int(raw_limit) if raw_limit and raw_limit.isdigit() and int(raw_limit) >= 1 else None
    return Settings(
        api_key=os.environ.get("MOONSHOT_API_KEY"),
        budget_path=os.environ.get("GUIDE_BUDGET_PATH"),
        request_limit=limit,
        corpus_path=os.environ.get("GUIDE_CORPUS_PATH"),
    )
