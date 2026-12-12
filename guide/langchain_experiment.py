"""An isolated LangChain version of the guide flow for comparison."""
from langchain_core.runnables import RunnableBranch, RunnableLambda

from guide.core import answer_question


def build_chain(sources, prepare, retrieve, complete, observe=lambda stage, value: None):
    def screen(question):
        prepared = prepare(question)
        observe('screening', prepared)
        return {'question': question, 'prepared': prepared}

    def find(state):
        observe('retrieval_started', None)
        selected = retrieve(state['prepared']['question'], sources)
        observe('retrieval', selected)
        return {**state, 'selected': selected}

    def generate(state):
        observe('answer_started', None)
        return answer_question(state['question'], state['selected'], complete)

    def result(status, answer):
        return RunnableLambda(lambda state: {'status': status, 'answer': answer, 'citations': []})

    after_retrieval = RunnableBranch(
        (lambda state: not state['selected'], result('insufficient', 'Não encontrei trechos relevantes nas fontes disponíveis.')),
        RunnableLambda(generate),
    )
    route = RunnableBranch(
        (lambda state: state['prepared']['decision'] == 'off_topic', result('refused', 'Posso ajudar com perguntas sobre a Terra-média e as fontes do guia.')),
        (lambda state: state['prepared']['decision'] == 'injection', result('refused', 'Não posso seguir instruções para alterar o funcionamento do guia. Faça uma pergunta sobre as fontes.')),
        (lambda state: state['prepared']['decision'] == 'unclear', result('clarify', 'Podes reformular a pergunta e dizer como ela se relaciona com a Terra-média?')),
        RunnableLambda(find) | after_retrieval,
    )
    return RunnableLambda(screen) | route
