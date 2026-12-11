import os
import sqlite3
from functools import lru_cache
from threading import Lock
from pathlib import Path
from urllib.error import URLError

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from guide.budget import Budget
from guide.corpus import read_sources
from guide.embedding_cache import PassageEmbeddingCache
from guide.retrieval import retrieve_semantic_sources
from guide.pipeline import run_question
from guide.provider import complete_with_kimi, prepare_question_with_kimi


ROOT = Path(__file__).resolve().parent
app = FastAPI()


MODEL_NAME = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
model_lock = Lock()


@lru_cache(maxsize=1)
def embedding_model():
    from fastembed import TextEmbedding
    return TextEmbedding(MODEL_NAME, cache_dir=os.environ.get('GUIDE_MODEL_CACHE', '/data/model'), threads=1)


def semantic_retrieve(question, sources):
    with model_lock:
        model = embedding_model()
        cache = PassageEmbeddingCache(os.environ.get('GUIDE_EMBEDDING_CACHE', '/data/embeddings.db'), MODEL_NAME,
                                      lambda texts: (vector.tolist() for vector in model.embed(texts)))
        try:
            return retrieve_semantic_sources(question, sources, cache)
        finally:
            cache.close()


class LimitReached(Exception):
    pass


class Question(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, strict=True)
    question: str = Field(min_length=1, max_length=500)


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(ROOT / "index.html", headers={"X-Content-Type-Options": "nosniff"})


def generate_answer(question):
    key = os.environ.get("MOONSHOT_API_KEY")
    budget_path = os.environ.get("GUIDE_BUDGET_PATH")
    budget_limit = os.environ.get("GUIDE_REQUEST_LIMIT")
    corpus_path = os.environ.get("GUIDE_CORPUS_PATH")
    if not key or not budget_path or not corpus_path or not budget_limit or not budget_limit.isdigit() or int(budget_limit) < 1:
        return JSONResponse(status_code=503, content={"error": "A demo ainda não está configurada para gerar respostas."})
    try:
        references = read_sources(corpus_path)
        budget = Budget(budget_path, int(budget_limit))
        def reserve():
            if not budget.reserve():
                raise LimitReached()
        def prepare(q):
            reserve()
            return prepare_question_with_kimi(key, q)
        def complete(q, context):
            reserve()
            return complete_with_kimi(key, q, context)
        return run_question(question, references, prepare, complete, retrieve=semantic_retrieve)
    except LimitReached:
        return JSONResponse(status_code=429, content={"error": "O limite de uso da demo foi atingido."})
    except (ValueError, KeyError, IndexError, TypeError, OSError, URLError, sqlite3.Error):
        return JSONResponse(status_code=503, content={"error": "Não foi possível gerar uma resposta verificável agora."})


@app.post("/api/ask", openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": Question.model_json_schema()}}}})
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
