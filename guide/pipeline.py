from collections.abc import Callable

from langchain_core.documents import Document
from langchain_core.retrievers import BaseRetriever
from langchain_core.runnables import RunnableBranch, RunnableLambda
from langsmith import tracing_context

from guide.core import Source, answer_question
from guide.retrieval import retrieve_sources
from guide.telemetry import stage


STOP_RESPONSES = {
    'off_topic': ('refused', 'Posso ajudar com perguntas sobre a Terra-média e as fontes do guia.'),
    'injection': ('refused', 'Não posso seguir instruções para alterar o funcionamento do guia. Faça uma pergunta sobre as fontes.'),
    'unclear': ('clarify', 'Podes reformular a pergunta e dizer como ela se relaciona com a Terra-média?'),
}


class GuideRetriever(BaseRetriever):
    sources: tuple[Source, ...]
    search: Callable

    def _get_relevant_documents(self, query, *, run_manager):
        return [
            Document(page_content=source.text, metadata={'title': source.title, 'revision': source.revision})
            for source in self.search(query, self.sources)
        ]


def run_question(question, sources, prepare, complete, observe=lambda stage, value: None, retrieve=retrieve_sources):
    def screen(text):
        with stage('guide.screening') as span:
            prepared = prepare(text)
            span.set_attribute('guide.decision', prepared['decision'])
        observe('screening', prepared)
        return prepared

    def stop(prepared):
        status, answer = STOP_RESPONSES[prepared['decision']]
        return {'status': status, 'answer': answer, 'citations': []}

    def find(prepared):
        observe('retrieval_started', None)
        with stage('guide.retrieval') as span:
            retriever = GuideRetriever(sources=sources, search=retrieve)
            documents = retriever.invoke(prepared['question'])
            selected = [Source(text=doc.page_content, **doc.metadata) for doc in documents]
            span.set_attribute('guide.chunks.count', len(selected))
        observe('retrieval', selected)
        return selected

    def generate(selected):
        if not selected:
            return {'status': 'insufficient', 'answer': 'Não encontrei trechos relevantes nas fontes disponíveis.', 'citations': []}
        observe('answer_started', None)
        with stage('guide.answer'):
            return answer_question(question, selected, complete)

    with stage('guide.question') as span, tracing_context(enabled=False):
        route = RunnableBranch(
            (lambda prepared: prepared['decision'] == 'allow', RunnableLambda(find) | generate),
            stop,
        )
        chain = RunnableLambda(screen) | route
        result = chain.invoke(question)
        span.set_attribute('guide.outcome', result['status'])
        return result
