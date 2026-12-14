import json

from langchain_core.output_parsers import BaseOutputParser


class KimiObject(BaseOutputParser[dict]):
    def parse(self, text):
        value = json.loads(text)
        if not isinstance(value, dict):
            raise ValueError('Expected a JSON object from Kimi')
        return value
