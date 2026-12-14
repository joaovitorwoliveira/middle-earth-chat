import sqlite3
from pathlib import Path
from urllib.error import URLError

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from guide.budget import Budget
from guide.config import load_settings
from guide.rag.pipeline import run_question
from guide.retrieval.embeddings import hybrid_retrieve
from guide.storage.corpus import read_sources
from guide.api.schemas import Question
from guide.llm.kimi import complete_with_kimi, prepare_question_with_kimi


router = APIRouter()
STATIC_INDEX = Path(__file__).resolve().parents[1] / "static" / "index.html"


class LimitReached(Exception):
    pass


@router.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_INDEX, headers={"X-Content-Type-Options": "nosniff"})


def generate_answer(question):
    settings = load_settings()
    if not settings.ready:
        return JSONResponse(status_code=503, content={"error": "A demo ainda não está configurada para gerar respostas."})
    try:
        references = read_sources(settings.corpus_path)
        budget = Budget(settings.budget_path, settings.request_limit)

        def reserve():
            if not budget.reserve():
                raise LimitReached()

        def prepare(q):
            reserve()
            return prepare_question_with_kimi(settings.api_key, q)

        def complete(q, context):
            reserve()
            return complete_with_kimi(settings.api_key, q, context)

        return run_question(question, references, prepare, complete, retrieve=hybrid_retrieve)
    except LimitReached:
        return JSONResponse(status_code=429, content={"error": "O limite de uso da demo foi atingido."})
    except (ValueError, KeyError, IndexError, TypeError, OSError, URLError, sqlite3.Error):
        return JSONResponse(status_code=503, content={"error": "Não foi possível gerar uma resposta verificável agora."})


@router.post("/api/ask", openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": Question.model_json_schema()}}}})
async def ask(request: Request):
    try:
        if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
            raise ValueError("Invalid content type")
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > 4096:
                raise ValueError("Request too large")
        question = Question.model_validate_json(bytes(body)).question
    except (ValueError, ValidationError):
        return JSONResponse(status_code=400, content={"error": "Escreva uma pergunta de até 500 caracteres."})
    return await run_in_threadpool(generate_answer, question)
