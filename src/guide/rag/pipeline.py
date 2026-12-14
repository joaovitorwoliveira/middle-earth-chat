from collections.abc import Callable

from langchain_core.documents import Document
from langchain_core.runnables import RunnableBranch, RunnableLambda
from langsmith import tracing_context

from guide.rag.answer import answer_question
from guide.retrieval.hybrid import retrieve_sources
from guide.retrieval.retriever import GuideRetriever
from guide.sources import Source
from guide.observability.telemetry import stage


STOP_RESPONSES = {
    'off_topic': ('refused', 'Posso ajudar com perguntas sobre a Terra-média e as fontes do guia.'),
    'injection': ('refused', 'Não posso seguir instruções para alterar o funcionamento do guia. Faça uma pergunta sobre as fontes.'),
    'unclear': ('clarify', 'Podes reformular a pergunta e dizer como ela se relaciona com a Terra-média?'),
}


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
            selected = [Source(text=document.page_content, **document.metadata) for document in documents]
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
