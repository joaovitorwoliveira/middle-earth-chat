from langchain_core.runnables import RunnableBranch, RunnableLambda
from langsmith import tracing_context

from guide.observability.telemetry import stage
from guide.rag.answer import answer_question
from guide.rag.screening import expired_question, stop_response
from guide.retrieval.hybrid import retrieve_sources
from guide.retrieval.retriever import GuideRetriever
from guide.sources import Source


def run_question(question, sources, prepare, complete, observe=lambda stage, value: None, retrieve=retrieve_sources,
                 *, history_truncated=False, review=None):
    def screen(text):
        with stage('guide.screening') as span:
            prepared = expired_question(text) if history_truncated else None
            if prepared is None:
                prepared = prepare(text)
            span.set_attribute('guide.decision', prepared['decision'])
        observe('screening', prepared)
        return prepared

    def find(prepared):
        observe('retrieval_started', None)
        with stage('guide.retrieval') as span:
            retriever = GuideRetriever(sources=sources, search=retrieve)
            documents = retriever.invoke(prepared['question'])
            selected = [Source(text=document.page_content, **document.metadata) for document in documents]
            span.set_attribute('guide.chunks.count', len(selected))
        observe('retrieval', selected)
        return selected, prepared.get('resolved_question', question)

    def generate(retrieved):
        selected, resolved_question = retrieved
        if not selected:
            return {'status': 'insufficient', 'answer': 'Não encontrei trechos relevantes nas fontes disponíveis.', 'citations': []}
        observe('answer_started', None)
        with stage('guide.answer'):
            return answer_question(resolved_question, selected, complete, review=review)

    with stage('guide.question') as span, tracing_context(enabled=False):
        route = RunnableBranch(
            (lambda prepared: prepared['decision'] == 'allow', RunnableLambda(find) | generate),
            stop_response,
        )
        chain = RunnableLambda(screen) | route
        result = chain.invoke(question)
        span.set_attribute('guide.outcome', result['status'])
        return result
