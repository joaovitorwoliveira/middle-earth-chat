import sqlite3
from pathlib import Path
from urllib.error import URLError

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from guide.api.schemas import Question
from guide.api.service import LimitReached, answer_demo_question
from guide.config import load_settings


router = APIRouter()
STATIC_INDEX = Path(__file__).resolve().parents[1] / "static" / "index.html"


@router.get("/", include_in_schema=False)
def index():
    return FileResponse(STATIC_INDEX, headers={"X-Content-Type-Options": "nosniff"})


def generate_answer(question):
    settings = load_settings()
    if settings is None:
        return JSONResponse(status_code=503, content={"error": "A demo ainda não está configurada para gerar respostas."})
    try:
        return answer_demo_question(question.question, settings, history=question.history,
                                    history_truncated=question.history_truncated)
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
            if len(body) > 32768:
                raise ValueError("Request too large")
        question = Question.model_validate_json(bytes(body))
    except (ValueError, ValidationError):
        return JSONResponse(status_code=400, content={"error": "Envie uma pergunta de até 500 caracteres e, se houver histórico, até duas trocas anteriores."})
    return await run_in_threadpool(generate_answer, question)
