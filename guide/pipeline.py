from guide.core import answer_question
from guide.retrieval import retrieve_sources


def run_question(question, sources, prepare, complete, observe=lambda stage, value: None):
    prepared = prepare(question)
    observe('screening', prepared)
    if prepared['decision'] == 'off_topic':
        return {'status': 'refused', 'answer': 'Posso ajudar com perguntas sobre a Terra-média e as fontes do guia.', 'citations': []}
    if prepared['decision'] == 'injection':
        return {'status': 'refused', 'answer': 'Não posso seguir instruções para alterar o funcionamento do guia. Faça uma pergunta sobre as fontes.', 'citations': []}
    if prepared['decision'] == 'unclear':
        return {'status': 'clarify', 'answer': 'Podes reformular a pergunta e dizer como ela se relaciona com a Terra-média?', 'citations': []}
    observe('retrieval_started', None)
    selected = retrieve_sources(prepared['question'], sources)
    observe('retrieval', selected)
    if not selected:
        return {'status': 'insufficient', 'answer': 'Não encontrei trechos relevantes nas fontes disponíveis.', 'citations': []}
    observe('answer_started', None)
    return answer_question(question, selected, complete)
