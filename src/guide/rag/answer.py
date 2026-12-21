from http.client import HTTPException

from guide.llm.kimi import request_kimi
from guide.llm.prompts import REVIEW_PROMPT, SYSTEM_PROMPT
from guide.observability.telemetry import stage
from guide.rag.citations import validate_response


def answer_question(question, sources, complete, *, review=None):
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise ValueError("Question must contain 1 to 500 characters")
    context = [{"source": index, "title": source.title, "text": source.text} for index, source in enumerate(sources)]
    result = complete(question.strip(), context)
    return validate_response(result, sources, review=review)


def complete_with_kimi(api_key, question, context, on_usage=None, *, on_content=None):
    data = {'question': question, 'sources': context}
    if on_content is None:
        return request_kimi(api_key, SYSTEM_PROMPT, data, 1200, on_usage)
    prompt = SYSTEM_PROMPT + " Emit fields in this order: status, answer, false_premise, citations."
    return request_kimi(api_key, prompt, data, 1200, on_usage, on_content=on_content)


def review_with_kimi(api_key, pairs, on_usage=None):
    try:
        with stage('guide.review'):
            result = request_kimi(api_key, REVIEW_PROMPT, pairs, 900, on_usage)
            ids = result.get('supported')
            if not isinstance(ids, list) or any(type(i) is not int for i in ids):
                raise ValueError('Invalid review')
            supported = set(ids)
            if len(ids) != len(supported) or not supported.issubset(pair['id'] for pair in pairs):
                raise ValueError('Invalid citation IDs')
            return supported
    except (ValueError, KeyError, IndexError, TypeError, OSError, HTTPException):
        return set()
