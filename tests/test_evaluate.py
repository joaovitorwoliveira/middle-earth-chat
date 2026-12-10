import contextlib
import io
import json
import unittest
from unittest.mock import patch

from guide import evaluate


class EvaluationTests(unittest.TestCase):
    def test_selected_case_reports_answer_for_manual_review(self):
        response = {"status": "answered", "answer": "Frodo.", "citations": []}
        output = io.StringIO()
        args = ["evaluate", "--corpus", "unused", "--case", "frodo-bearer", "--confirm-paid"]
        with patch("sys.argv", args), patch.dict("os.environ", {"MOONSHOT_API_KEY": "fake"}), patch("guide.evaluate.read_sources", return_value=[]), patch("guide.evaluate.answer_question", return_value=response), contextlib.redirect_stdout(output):
            self.assertEqual(evaluate.main(), 0)
        records = [json.loads(line) for line in output.getvalue().splitlines()]
        self.assertEqual(records[0]["case_id"], "frodo-bearer")
        self.assertTrue(records[0]["manual_review_required"])
        self.assertNotIn("passed", records[0])
        self.assertEqual(records[1]["completed"], 1)

    def test_unknown_case_is_rejected_before_loading_corpus(self):
        args = ["evaluate", "--corpus", "unused", "--case", "missing", "--confirm-paid"]
        with patch("sys.argv", args), patch("guide.evaluate.read_sources") as read, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                evaluate.main()
        read.assert_not_called()

    def test_confirmation_is_required_before_loading_corpus(self):
        args = ["evaluate", "--corpus", "unused", "--case", "frodo-bearer"]
        with patch("sys.argv", args), patch("guide.evaluate.read_sources") as read, contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                evaluate.main()
        read.assert_not_called()


if __name__ == "__main__":
    unittest.main()
