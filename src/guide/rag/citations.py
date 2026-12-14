import json
import re


def validate_response(payload, sources):
    if not isinstance(payload, dict) or payload.get("status") not in {"answered", "clarify", "insufficient"}:
        raise ValueError("Invalid response status")
    answer = payload.get("answer")
    if not isinstance(answer, str) or not answer.strip():
        raise ValueError("Missing answer")
    false_premise = payload.get("false_premise", False)
    if type(false_premise) is not bool:
        raise ValueError("Invalid false premise marker")
    citations = payload.get("citations", [])
    if not isinstance(citations, list):
        raise ValueError("Invalid citations")
    verified = []
    for citation in citations:
        if not isinstance(citation, dict):
            raise ValueError("Invalid citation")
        index, excerpt, translation = citation.get("source"), citation.get("excerpt"), citation.get("translation")
        if type(index) is not int or not 0 <= index < len(sources):
            raise ValueError("Unknown source")
        if not isinstance(excerpt, str) or len(excerpt.strip()) < 12 or excerpt not in sources[index].text:
            raise ValueError("Excerpt not found in source")
        if not isinstance(translation, str) or not translation.strip():
            raise ValueError("Missing translation")
        verified.append({"title": sources[index].title, "url": sources[index].url, "excerpt": excerpt, "translation": translation})
    if payload["status"] == "answered" and not verified:
        raise ValueError("An answer requires evidence")
    if payload["status"] == "answered":
        answer = " ".join(citation["translation"].strip() for citation in verified)
        if false_premise:
            answer = "A premissa da pergunta não corresponde às fontes consultadas. " + answer
    if payload["status"] == "insufficient":
        answer = "Não encontrei nos trechos consultados informações suficientes para responder a toda a pergunta."
        if verified:
            answer += " Encontrei estes trechos relacionados: " + " ".join(citation["translation"].strip() for citation in verified)
            answer += " Esses trechos não comprovam ausência de informação."
    return {"status": payload["status"], "answer": answer.strip(), "citations": verified}


def citation_previews(sources, publish):
    position = 0

    def on_content(text):
        nonlocal position
        for match in re.finditer(r'}', text[position:]):
            prefix = text[:position + match.end()]
            try:
                payload = json.loads(prefix + ']}')
            except json.JSONDecodeError:
                continue
            if not isinstance(payload, dict) or payload.get('status') != 'answered':
                continue
            if 'false_premise' not in payload or 'answer' not in payload or not payload.get('citations'):
                continue
            verified = validate_response(payload, sources)
            publish(verified['answer'])
        position = len(text)

    return on_content
