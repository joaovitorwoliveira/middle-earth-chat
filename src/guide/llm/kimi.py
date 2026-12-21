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


def read_stream(response, on_content):
    content = ''
    usage = None
    stopped = False
    for line in response:
        line = line.strip()
        if not line or line.startswith(b':'):
            continue
        if not line.startswith(b'data:'):
            raise ValueError('Invalid Kimi stream event')
        data = line[5:].strip()
        if data == b'[DONE]':
            if not stopped:
                break
            return content, usage
        event = json.loads(data)
        if not isinstance(event, dict) or 'error' in event or not isinstance(event.get('choices'), list):
            raise ValueError('Invalid Kimi stream response')
        if event.get('usage') is not None:
            usage = event['usage']
        choices = event['choices']
        if not choices:
            continue
        if stopped or len(choices) != 1 or not isinstance(choices[0], dict):
            raise ValueError('Unexpected Kimi stream choice')
        choice = choices[0]
        delta = choice.get('delta')
        if not isinstance(delta, dict) or choice.get('finish_reason') not in (None, 'stop'):
            raise ValueError('Invalid or truncated Kimi response')
        stopped = choice.get('finish_reason') == 'stop'
        fragment = delta.get('content')
        if fragment is not None and not isinstance(fragment, str):
            raise ValueError('Expected text in Kimi stream')
        if fragment:
            content += fragment
            on_content(content)
    raise ValueError('Incomplete Kimi stream')


class KimiChat(BaseChatModel):
    api_key: SecretStr = Field(exclude=True, repr=False)
    max_completion_tokens: int

    @property
    def _llm_type(self):
        return 'kimi-k3.1-pro'

    def _generate(self, messages, stop=None, run_manager=None, on_content=None, **kwargs):
        payload = {
            'model': self._llm_type,
            'reasoning_effort': 'low',
            'messages': convert_to_openai_messages(messages),
            'response_format': {'type': 'json_object'},
            'max_completion_tokens': self.max_completion_tokens,
        }
        if on_content is not None:
            payload.update(stream=True, stream_options={'include_usage': True})
        request = Request(
            'https://api.moonshot.ai/v1/chat/completions',
            data=json.dumps(payload).encode(),
            headers={'Authorization': f'Bearer {self.api_key.get_secret_value()}', 'Content-Type': 'application/json'},
            method='POST',
        )
        with urlopen(request, timeout=90) as response:
            if on_content is not None:
                content, usage = read_stream(response, on_content)
            else:
                result = json.load(response)
                content = result['choices'][0]['message']['content']
                usage = result.get('usage')
        if not isinstance(content, str):
            raise ValueError('Expected JSON text from Kimi')
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=content))],
                          llm_output={'usage': usage})


def request_kimi(api_key, instructions, data, limit, on_usage, *, on_content=None):
    prompt = ChatPromptTemplate.from_messages([('system', instructions), ('human', '{payload}')])
    model = KimiChat(api_key=api_key, max_completion_tokens=limit, cache=False,
                     callbacks=[RecordUsage(on_usage)] if on_usage is not None else [])
    chain = prompt | model.bind(on_content=on_content) | KimiObject()
    with tracing_context(enabled=False):
        return chain.invoke({'payload': json.dumps(data, ensure_ascii=False)})
