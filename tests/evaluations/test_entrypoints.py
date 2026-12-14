import json
import subprocess
import sys

from evaluations import CASES_DIR
from evaluations.evaluate import CASES_PATH
from evaluations.evaluate_screening import CASES_PATH as SCREENING_PATH


def test_evaluations_import_without_the_http_app():
    subprocess.run(
        [sys.executable, '-c', '''
import sys

sys.modules['fastapi'] = None
from evaluations import evaluate, evaluate_retrieval, evaluate_screening, review_answers
'''],
        check=True,
    )


def test_bundled_cases_are_readable_and_have_unique_ids():
    for path in (CASES_PATH, SCREENING_PATH, CASES_DIR / 'silmarillion_evaluation_cases.json',
                 CASES_DIR / 'retrieval_holdout_cases.json'):
        cases = json.loads(path.read_text(encoding='utf-8'))
        assert cases
        assert len({case['id'] for case in cases}) == len(cases)
