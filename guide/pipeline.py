from guide.core import answer_question
from guide.retrieval import retrieve_sources
from guide.telemetry import stage


def run_question(question, sources, prepare, complete, observe=lambda stage, value: None, retrieve=None):
    retrieve = retrieve or retrieve_sources
    with stage('guide.question') as span:
        result = process_question(question, sources, prepare, complete, observe, retrieve)
        span.set_attribute('guide.outcome', result['status'])
        return result


def process_question(question, sources, prepare, complete, observe, retrieve):
    with stage('guide.screening') as span:
        prepared = prepare(question)
        span.set_attribute('guide.decision', prepared['decision'])
    observe('screening', prepared)
    if prepared['decision'] == 'off_topic':
        return {'status': 'refused', 'answer': 'Posso ajudar com perguntas sobre a Terra-média e as fontes do guia.', 'citations': []}
    if prepared['decision'] == 'injection':
        return {'status': 'refused', 'answer': 'Não posso seguir instruções para alterar o funcionamento do guia. Faça uma pergunta sobre as fontes.', 'citations': []}
    if prepared['decision'] == 'unclear':
        return {'status': 'clarify', 'answer': 'Podes reformular a pergunta e dizer como ela se relaciona com a Terra-média?', 'citations': []}
    observe('retrieval_started', None)
    with stage('guide.retrieval') as span:
        selected = retrieve(prepared['question'], sources)
        span.set_attribute('guide.chunks.count', len(selected))
    observe('retrieval', selected)
    if not selected:
        return {'status': 'insufficient', 'answer': 'Não encontrei trechos relevantes nas fontes disponíveis.', 'citations': []}
    observe('answer_started', None)
    with stage('guide.answer'):
        return answer_question(question, selected, complete)
