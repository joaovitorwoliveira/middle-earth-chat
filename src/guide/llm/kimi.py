import json
from urllib.request import Request, urlopen

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, convert_to_openai_messages
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.outputs import ChatGeneration, ChatResult
from langsmith import tracing_context
from pydantic import Field, SecretStr

from guide.llm.parsers import KimiObject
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
