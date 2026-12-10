import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from guide import evaluate
from guide.core import Source
from guide.chunks import split_sources


class EvaluationTests(unittest.TestCase):
    def test_selected_case_reports_answer_for_manual_review(self):
        source = Source("Example", 123, "Frodo carried the ring.")
        chunk_id = split_sources([source])[0].id
        response = {"status": "answered", "answer": "Frodo.", "citations": [{"title": "Example", "excerpt": "Frodo carried the ring."}]}
        output = io.StringIO()
        args = ["evaluate", "--corpus", "unused", "--case", "frodo-bearer", "--confirm-paid"]
        case = {"id": "frodo-bearer", "question": "Quem?", "review_guidance": "Review.", "expected_source_revisions": {"Example": 123}, "expected_chunk_ids": [chunk_id]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.json"
            path.write_text(json.dumps([case]), encoding="utf-8")
            with patch.object(evaluate, "CASES_PATH", path), patch("sys.argv", args), patch.dict("os.environ", {"MOONSHOT_API_KEY": "fake"}), patch("guide.evaluate.read_sources", return_value=[source]), patch("guide.evaluate.answer_question", return_value=response), contextlib.redirect_stdout(output):
                self.assertEqual(evaluate.main(), 0)
        records = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(records[0]["case_id"], "frodo-bearer")
        self.assertTrue(records[0]["manual_review_required"])
        self.assertTrue(records[0]["citation_match"])
        self.assertNotIn("passed", records[0])
        self.assertEqual(records[1]["completed"], 1)

    def test_wrong_citation_fails_the_objective_check(self):
        source = Source("Example", 123, "Frodo " * 100 + "Bilbo " * 100)
        chunks = split_sources([source])
        case = {"id": "case", "question": "Quem?", "review_guidance": "Review.", "expected_source_revisions": {"Example": 123}, "expected_chunk_ids": [chunks[0].id]}
        response = {"status": "answered", "answer": "Frodo.", "citations": [{"title": "Example", "excerpt": chunks[1].text}]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "cases.json"
            path.write_text(json.dumps([case]), encoding="utf-8")
            args = ["evaluate", "--corpus", "unused", "--case", "case", "--confirm-paid"]
            with patch.object(evaluate, "CASES_PATH", path), patch("sys.argv", args), patch.dict("os.environ", {"MOONSHOT_API_KEY": "fake"}), patch("guide.evaluate.read_sources", return_value=[source]), patch("guide.evaluate.answer_question", return_value=response), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(evaluate.main(), 1)

    def test_chunks_are_reproducible_and_revision_sensitive(self):
        source = Source("Example", 123, "Frodo carried the ring. " * 50)
        first = split_sources([source])
        self.assertEqual(first, split_sources([source]))
        self.assertEqual("".join(chunk.text for chunk in first), source.text)
        self.assertNotEqual(first[0].id, split_sources([Source("Example", 124, source.text)])[0].id)

    def test_citation_can_span_chunk_boundaries(self):
        source = Source("Example", 123, "Frodo " * 100 + "Bilbo " * 100)
        chunks = split_sources([source])
        boundary = chunks[0].end
        excerpt = source.text[boundary - 20:boundary + 20]
        ids = evaluate.cited_chunk_ids([{"title": source.title, "excerpt": excerpt}], [source], chunks)
        self.assertIn(chunks[0].id, ids)
        self.assertIn(chunks[1].id, ids)

    def test_unknown_case_is_rejected_before_loading_corpus(self):
        args = ["evaluate", "--corpus", "unused", "--case", "missing", "--confirm-paid"]
        with patch("sys.argv", args), patch("guide.evaluate.read_sources") as read, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                evaluate.main()
        read.assert_not_called()

    def test_mismatched_corpus_is_rejected_before_calling_provider(self):
        args = ["evaluate", "--corpus", "unused", "--case", "frodo-bearer", "--confirm-paid"]
        with patch("sys.argv", args), patch.dict("os.environ", {"MOONSHOT_API_KEY": "fake"}), patch("guide.evaluate.read_sources", return_value=[Source("Example", 1, "Some other text.")]), patch("guide.evaluate.complete_with_kimi") as provider, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                evaluate.main()
        provider.assert_not_called()

    def test_confirmation_is_required_before_loading_corpus(self):
        args = ["evaluate", "--corpus", "unused", "--case", "frodo-bearer"]
        with patch("sys.argv", args), patch("guide.evaluate.read_sources") as read, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                evaluate.main()
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
