import pytest

from guide.chunks import split_sources
from guide.core import Source
from guide.evaluate_retrieval import evaluate


@pytest.mark.parametrize('expected_indexes, hit', [([1, 2], True), ([0, 2], False)])
def test_any_recorded_evidence_can_satisfy_retrieval(expected_indexes, hit):
    source = Source('Example', 7, 'apple ' * 100 + 'pear ' * 120 + 'plum ' * 120)
    chunks = split_sources([source])
    assert len(chunks) >= 3
    case = {'id': 'fruit', 'question': 'pear', 'expected_chunk_ids': [chunks[index].id for index in expected_indexes], 'expected_source_revisions': {'Example': 7}}
    vectors = [[1, 0]] + [[1, 0] if index == 1 else [0, 1] for index in range(len(chunks))]
    result = next(evaluate([case], [source], lambda texts: vectors, 1))
    assert result['results']['semantic']['hit'] is hit
