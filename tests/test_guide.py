import concurrent.futures
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from guide.budget import Budget
from guide.core import Source, answer_question
from guide.corpus import import_sources, read_sources
from guide.server import Handler


class GuideTests(unittest.TestCase):
    def setUp(self):
        self.sources = [Source("Example", 123, "Frodo carried the ring. The group departed together.")]

    def test_answer_contains_verified_source_and_translation(self):
        def complete(question, context):
            self.assertEqual(question, "Quem levou o anel?")
            return {"status": "answered", "answer": "Frodo.", "citations": [{"source": 0, "excerpt": "Frodo carried the ring.", "translation": "Frodo levou o anel."}]}

        result = answer_question("Quem levou o anel?", self.sources, complete)
        self.assertEqual(result["answer"], "Frodo.")
        self.assertEqual(result["citations"][0]["excerpt"], "Frodo carried the ring.")
        self.assertIn("oldid=123", result["citations"][0]["url"])

    def test_invented_excerpt_is_rejected(self):
        response = {"status": "answered", "answer": "Frodo.", "citations": [{"source": 0, "excerpt": "Frodo invented this sentence.", "translation": "Tradução."}]}
        with self.assertRaises(ValueError):
            answer_question("Quem?", self.sources, lambda q, c: response)

    def test_unsupported_and_ambiguous_questions_can_return_no_citations(self):
        for status in ("insufficient", "clarify"):
            result = answer_question("Pergunta?", self.sources, lambda q, c: {"status": status, "answer": "Não sei.", "citations": []})
            self.assertEqual(result["status"], status)
            self.assertEqual(result["citations"], [])

    def test_answer_without_evidence_is_rejected(self):
        with self.assertRaises(ValueError):
            answer_question("Pergunta?", self.sources, lambda q, c: {"status": "answered", "answer": "Resposta.", "citations": []})

    def test_empty_question_never_reaches_provider(self):
        with self.assertRaises(ValueError):
            answer_question("  ", self.sources, lambda q, c: self.fail("Provider was called"))

    def test_budget_is_persistent_and_concurrent_requests_cannot_exceed_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            budget = Budget(Path(directory) / "budget.db", 4)
            with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
                results = list(pool.map(lambda _: budget.reserve(), range(12)))
            self.assertEqual(sum(results), 4)
            self.assertFalse(Budget(Path(directory) / "budget.db", 4).reserve())

    def test_import_and_read_local_corpus(self):
        fixture = [{"title": "The Council of Elrond", "revision": 123, "text": "Example council text."}, {"title": "Fellowship of the Ring", "revision": 456, "text": "Example fellowship text."}]
        with tempfile.TemporaryDirectory() as directory:
            input_path, database_path = Path(directory) / "input.json", Path(directory) / "corpus.db"
            input_path.write_text(json.dumps(fixture), encoding="utf-8")
            import_sources(input_path, database_path)
            sources = read_sources(database_path)
        self.assertEqual({source.title for source in sources}, {item["title"] for item in fixture})
        self.assertEqual({source.revision for source in sources}, {123, 456})

    def test_incomplete_corpus_is_not_imported(self):
        with tempfile.TemporaryDirectory() as directory:
            input_path, database_path = Path(directory) / "input.json", Path(directory) / "corpus.db"
            input_path.write_text("[]", encoding="utf-8")
            with self.assertRaises(ValueError):
                import_sources(input_path, database_path)
            self.assertFalse(database_path.exists())


class ServerTests(unittest.TestCase):
    def setUp(self):
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()

    def request(self, method, path, body=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)
        connection.request(method, path, body, {"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read()
        connection.close()
        return response.status, data

    def test_page_is_available(self):
        status, data = self.request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn("Guia da Terra-média", data.decode())

    def test_api_requires_explicit_budget_configuration(self):
        with patch.dict("os.environ", {}, clear=True):
            status, data = self.request("POST", "/api/ask", json.dumps({"question": "Quem?"}))
        self.assertEqual(status, 503)
        self.assertIn("configurada", json.loads(data)["error"])

    def test_invalid_question_is_rejected_without_api(self):
        status, _ = self.request("POST", "/api/ask", json.dumps({"question": ""}))
        self.assertEqual(status, 400)

    def test_valid_question_returns_verified_citation(self):
        source = Source("Example", 123, "Frodo carried the ring.")
        response = {"status": "answered", "answer": "Frodo.", "citations": [{"source": 0, "excerpt": "Frodo carried the ring.", "translation": "Frodo levou o anel."}]}
        with tempfile.TemporaryDirectory() as directory:
            environment = {"MOONSHOT_API_KEY": "test-key", "GUIDE_BUDGET_PATH": str(Path(directory) / "budget.db"), "GUIDE_CORPUS_PATH": str(Path(directory) / "corpus.db"), "GUIDE_REQUEST_LIMIT": "1"}
            with patch.dict("os.environ", environment, clear=True), patch("guide.server.read_sources", return_value=(source,)), patch("guide.server.complete_with_kimi", return_value=response):
                status, data = self.request("POST", "/api/ask", json.dumps({"question": "Quem levou o anel?"}))
                second_status, _ = self.request("POST", "/api/ask", json.dumps({"question": "E depois?"}))
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(data)["citations"][0]["translation"], "Frodo levou o anel.")
        self.assertEqual(second_status, 429)


if __name__ == "__main__":
    unittest.main()
