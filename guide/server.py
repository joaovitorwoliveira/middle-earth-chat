import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError

from guide.budget import Budget
from guide.core import answer_question
from guide.corpus import read_sources
from guide.provider import complete_with_kimi


ROOT = Path(__file__).resolve().parent
class Handler(BaseHTTPRequestHandler):
    def send_data(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(data)

    def send_json(self, status, payload):
        self.send_data(status, json.dumps(payload, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        if self.path != "/":
            self.send_error(404)
            return
        self.send_data(200, (ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")

    def do_POST(self):
        if self.path != "/api/ask":
            self.send_error(404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if self.headers.get_content_type() != "application/json" or not 0 < size <= 4096:
                raise ValueError("Invalid request size")
            payload = json.loads(self.rfile.read(size))
            question = payload.get("question") if isinstance(payload, dict) else None
            if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
                raise ValueError("Invalid question")
        except (ValueError, json.JSONDecodeError):
            self.send_json(400, {"error": "Escreva uma pergunta de até 500 caracteres."})
            return
        key = os.environ.get("MOONSHOT_API_KEY")
        budget_path = os.environ.get("GUIDE_BUDGET_PATH")
        budget_limit = os.environ.get("GUIDE_REQUEST_LIMIT")
        corpus_path = os.environ.get("GUIDE_CORPUS_PATH")
        if not key or not budget_path or not corpus_path or not budget_limit or not budget_limit.isdigit() or int(budget_limit) < 1:
            self.send_json(503, {"error": "A demo ainda não está configurada para gerar respostas."})
            return
        try:
            references = read_sources(corpus_path)
            if not Budget(budget_path, int(budget_limit)).reserve():
                self.send_json(429, {"error": "O limite de uso da demo foi atingido."})
                return
            result = answer_question(question, references, lambda q, c: complete_with_kimi(key, q, c))
            self.send_json(200, result)
        except (ValueError, KeyError, OSError, URLError, sqlite3.Error):
            self.send_json(503, {"error": "Não foi possível gerar uma resposta verificável agora."})


def main():
    port = int(os.environ.get("PORT", "8000"))
    ThreadingHTTPServer(("127.0.0.1", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
