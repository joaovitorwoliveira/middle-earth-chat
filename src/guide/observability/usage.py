from langchain_core.callbacks import BaseCallbackHandler


class RecordUsage(BaseCallbackHandler):
    raise_error = True

    def __init__(self, record):
        self.record = record

    def on_llm_end(self, response, **kwargs):
        self.record(response.llm_output['usage'])
