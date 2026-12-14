from guide.rag.citations import validate_response


def answer_question(question, sources, complete):
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise ValueError("Question must contain 1 to 500 characters")
    context = [{"source": index, "title": source.title, "text": source.text} for index, source in enumerate(sources)]
    result = complete(question.strip(), context)
    return validate_response(result, sources)
