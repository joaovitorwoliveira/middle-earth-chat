from collections.abc import Sequence

from guide.api.schemas import ConversationTurn
from guide.budget import Budget
from guide.config import Settings
from guide.rag.answer import complete_with_kimi
from guide.rag.pipeline import run_question
from guide.rag.screening import prepare_question_with_kimi
from guide.retrieval.embeddings import hybrid_retrieve
from guide.storage.corpus import read_sources


class LimitReached(Exception):
    pass


def answer_demo_question(question: str, settings: Settings, *, history: Sequence[ConversationTurn] = (),
                         history_truncated: bool = False):
    sources = read_sources(settings.corpus_path)
    budget = Budget(settings.budget_path, settings.request_limit)

    def reserve():
        if not budget.reserve():
            raise LimitReached()

    def prepare(text):
        reserve()
        if history:
            return prepare_question_with_kimi(settings.api_key, text, history=[turn.model_dump() for turn in history])
        return prepare_question_with_kimi(settings.api_key, text)

    def complete(text, context):
        reserve()
        return complete_with_kimi(settings.api_key, text, context)

    return run_question(question, sources, prepare, complete, retrieve=hybrid_retrieve,
                        history_truncated=history_truncated)
