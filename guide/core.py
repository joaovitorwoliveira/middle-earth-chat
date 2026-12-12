from dataclasses import dataclass
from urllib.parse import quote


@dataclass(frozen=True)
class Source:
    title: str
    revision: int
    text: str

    @property
    def url(self):
        return f"https://tolkiengateway.net/w/index.php?title={quote(self.title.replace(' ', '_'), safe='')}&oldid={self.revision}"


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


def answer_question(question, sources, complete):
    if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
        raise ValueError("Question must contain 1 to 500 characters")
    context = [{"source": index, "title": source.title, "text": source.text} for index, source in enumerate(sources)]
    result = complete(question.strip(), context)
    return validate_response(result, sources)
