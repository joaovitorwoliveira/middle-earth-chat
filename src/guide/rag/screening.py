from guide.llm.kimi import request_kimi
from guide.llm.prompts import CONVERSATION_SCREENING_PROMPT, SCREENING_PROMPT


STOP_RESPONSES = {
    'off_topic': ('refused', 'Posso ajudar com perguntas sobre a Terra-média e as fontes do guia.'),
    'injection': ('refused', 'Não posso seguir instruções para alterar o funcionamento do guia. Faça uma pergunta sobre as fontes.'),
    'unclear': ('clarify', 'Podes reformular a pergunta e dizer como ela se relaciona com a Terra-média?'),
}


def prepare_question_with_kimi(api_key, question, on_usage=None, *, history=None):
    if history:
        result = request_kimi(api_key, CONVERSATION_SCREENING_PROMPT, {'question': question, 'history': history}, 600, on_usage)
    else:
        result = request_kimi(api_key, SCREENING_PROMPT, {'question': question}, 600, on_usage)
    decision = result.get('decision')
    if decision != 'allow' and decision not in STOP_RESPONSES:
        raise ValueError('Invalid screening decision')
    translated = result.get('question')
    if decision == 'allow':
        if not isinstance(translated, str) or not 1 <= len(translated.strip()) <= 2000:
            raise ValueError('Invalid translated question')
        prepared = {'decision': decision, 'question': translated.strip()}
        if history:
            resolved = result.get('resolved_question')
            if not isinstance(resolved, str) or not 1 <= len(resolved.strip()) <= 500:
                raise ValueError('Invalid resolved question')
            prepared['resolved_question'] = resolved.strip()
        return prepared
    if translated is not None:
        raise ValueError('Unexpected translation for rejected input')
    return {'decision': decision, 'question': None}


def stop_response(prepared):
    status, answer = STOP_RESPONSES[prepared['decision']]
    return {'status': status, 'answer': answer, 'citations': []}
