from collections.abc import Sequence

from guide.api.schemas import ConversationTurn
from guide.budget import Budget
from guide.config import Settings
from guide.rag.answer import complete_with_kimi, review_with_kimi
from guide.rag.citations import citation_previews
from guide.rag.pipeline import run_question
from guide.rag.screening import prepare_question_with_kimi
from guide.retrieval.embeddings import hybrid_retrieve
from guide.storage.corpus import read_sources


class LimitReached(Exception):
    pass


def answer_demo_question(question: str, settings: Settings, *, history: Sequence[ConversationTurn] = (),
                         history_truncated: bool = False, emit=None):
    sources = read_sources(settings.corpus_path)
    budget = Budget(settings.budget_path, settings.request_limit)
    on_content = None

    def observe(stage, value):
        nonlocal on_content
        if emit is None:
            return
        if stage == 'retrieval_started':
            emit('stage', 'retrieval')
        elif stage == 'retrieval':
            on_content = citation_previews(value, lambda text: emit('preview', text))
        elif stage == 'answer_started':
            emit('stage', 'answer')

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
        if on_content is not None:
            return complete_with_kimi(settings.api_key, text, context, on_content=on_content)
        return complete_with_kimi(settings.api_key, text, context)

    def review(pairs):
        if not budget.reserve():
            return set()
        return review_with_kimi(settings.api_key, pairs)

    if emit is not None:
        emit('stage', 'screening')
    return run_question(question, sources, prepare, complete, observe=observe, retrieve=hybrid_retrieve,
                        history_truncated=history_truncated, review=review)
