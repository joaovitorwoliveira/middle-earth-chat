import asyncio
import hashlib
import json
import sqlite3
from functools import lru_cache
from http.client import HTTPException
from pathlib import Path
from threading import Event

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from pydantic import ValidationError
from starlette.concurrency import run_in_threadpool

from guide.api.schemas import Question
from guide.api.service import LimitReached, answer_demo_question
from guide.config import load_settings
from guide.rate_limit import VisitorRateLimit, resolve_visitor_ip, visitor_limit_message


router = APIRouter()
STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
VERSIONED_ASSETS = ("guide.css", "examples.js", "chat.js")


def asset_version(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def build_index_html(static_dir: Path = STATIC_DIR) -> str:
    html = (static_dir / "index.html").read_text(encoding="utf-8")
    for filename in VERSIONED_ASSETS:
        version = asset_version(static_dir / filename)
        html = html.replace(f'"/static/{filename}"', f'"/static/{filename}?v={version}"')
    return html


@lru_cache(maxsize=1)
def cached_index_html() -> str:
    return build_index_html(STATIC_DIR)


@router.get("/", include_in_schema=False)
def index():
    return HTMLResponse(
        cached_index_html(),
        headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"},
    )


def generate_answer(question, settings, emit=None):
    try:
        result = answer_demo_question(question.question, settings, history=question.history,
                                      history_truncated=question.history_truncated, emit=emit)
        return 200, result
    except LimitReached:
        return 429, {"error": "O limite de uso da demo foi atingido."}
    except (ValueError, KeyError, IndexError, TypeError, OSError, HTTPException, sqlite3.Error):
        return 503, {"error": "Não foi possível gerar uma resposta verificável agora."}


async def answer_events(question, settings):
    loop = asyncio.get_running_loop()
    events = asyncio.Queue()
    closed = Event()

    def emit(kind, data):
        if closed.is_set():
            raise ConnectionAbortedError()
        loop.call_soon_threadsafe(events.put_nowait, (kind, data))

    worker = asyncio.create_task(run_in_threadpool(generate_answer, question, settings, emit))
    worker.add_done_callback(lambda task: events.put_nowait(None))
    try:
        while True:
            try:
                event = await asyncio.wait_for(events.get(), timeout=10)
            except TimeoutError:
                yield ": keep-alive\n\n"
                continue
            if event is None:
                status, data = worker.result()
                kind = 'final' if status == 200 else 'error'
            else:
                kind, data = event
            payload = json.dumps({"type": kind, "data": data}, ensure_ascii=False)
            yield f"data: {payload}\n\n"
            if event is None:
                return
    finally:
        closed.set()
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)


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
    settings = load_settings()
    if settings is None:
        return JSONResponse(status_code=503, content={"error": "A demo ainda não está configurada para gerar respostas."})
    if settings.visitor_limit is not None:
        visitor_ip = resolve_visitor_ip(
            request.client.host if request.client else None,
            request.headers.get("cf-connecting-ip"),
            settings.trust_cloudflare_header,
        )
        try:
            decision = await run_in_threadpool(
                VisitorRateLimit(
                    settings.budget_path,
                    settings.visitor_limit,
                    settings.visitor_window_seconds,
                    salt=settings.rate_limit_salt,
                ).consume,
                visitor_ip,
            )
        except (OSError, sqlite3.Error):
            return JSONResponse(status_code=503, content={"error": "Não foi possível gerar uma resposta verificável agora."})
        if not decision.allowed:
            return JSONResponse(
                status_code=429,
                content={"error": visitor_limit_message(settings.visitor_limit, settings.visitor_window_seconds)},
                headers={"Retry-After": str(decision.retry_after)},
            )
    accepted = request.headers.get("accept", "").lower().split(",")
    if any(item.strip() == "text/event-stream" for item in accepted):
        return StreamingResponse(answer_events(question, settings), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-store, no-transform", "X-Accel-Buffering": "no"})
    status, result = await run_in_threadpool(generate_answer, question, settings)
    return JSONResponse(result, status_code=status)
