import json
from urllib.request import Request, urlopen

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, convert_to_openai_messages
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.outputs import ChatGeneration, ChatResult
from langsmith import tracing_context
from pydantic import Field, SecretStr

from guide.llm.parsers import KimiObject
from guide.llm.prompts import SCREENING_PROMPT, SYSTEM_PROMPT
from guide.observability.usage import RecordUsage


class KimiChat(BaseChatModel):
    api_key: SecretStr = Field(exclude=True, repr=False)
    max_completion_tokens: int

    @property
    def _llm_type(self):
        return 'kimi-k3.1-pro'

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        payload = {
            'model': self._llm_type,
            'reasoning_effort': 'low',
            'messages': convert_to_openai_messages(messages),
            'response_format': {'type': 'json_object'},
            'max_completion_tokens': self.max_completion_tokens,
        }
        request = Request(
            'https://api.moonshot.ai/v1/chat/completions',
            data=json.dumps(payload).encode(),
            headers={'Authorization': f'Bearer {self.api_key.get_secret_value()}', 'Content-Type': 'application/json'},
            method='POST',
        )
        with urlopen(request, timeout=90) as response:
            result = json.load(response)
        content = result['choices'][0]['message']['content']
        if not isinstance(content, str):
            raise ValueError('Expected JSON text from Kimi')
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))],
                          llm_output={'usage': result.get('usage')})


def request_kimi(api_key, instructions, data, limit, on_usage):
    prompt = ChatPromptTemplate.from_messages([('system', instructions), ('human', '{payload}')])
    model = KimiChat(api_key=api_key, max_completion_tokens=limit, cache=False,
                     callbacks=[RecordUsage(on_usage)] if on_usage is not None else [])
    chain = prompt | model | KimiObject()
    with tracing_context(enabled=False):
        return chain.invoke({'payload': json.dumps(data, ensure_ascii=False)})


def prepare_question_with_kimi(api_key, question, on_usage=None):
    result = request_kimi(api_key, SCREENING_PROMPT, {'question': question}, 600, on_usage)
    if result.get('decision') not in {'allow', 'off_topic', 'injection', 'unclear'}:
        raise ValueError('Invalid screening decision')
    decision, translated = result['decision'], result.get('question')
    if decision == 'allow':
        if not isinstance(translated, str) or not 1 <= len(translated.strip()) <= 2000:
            raise ValueError('Invalid translated question')
        return {'decision': decision, 'question': translated.strip()}
    if translated is not None:
        raise ValueError('Unexpected translation for rejected input')
    return {'decision': decision, 'question': None}


def complete_with_kimi(api_key, question, context, on_usage=None):
    return request_kimi(api_key, SYSTEM_PROMPT, {'question': question, 'sources': context}, 1200, on_usage)
