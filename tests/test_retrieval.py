import pytest

from guide.chunks import split_sources
from guide.core import Source
from guide.evaluate_retrieval import evaluate
from guide.retrieval import hybrid_search, lexical_search, semantic_search


@pytest.fixture
def sources():
    return [Source('Example', 1, 'Frodo carried the ring. ' * 25 + 'Bilbo offered to carry it. ' * 25)]


@pytest.fixture
def chunks(sources):
    return split_sources(sources)


def test_lexical_returns_relevant_chunk_and_no_results_without_matches(chunks):
    assert lexical_search('Frodo', chunks)[0] == chunks[0].id
    assert lexical_search('unrelated', chunks) == []


def test_semantic_and_fusion_rank_by_expected_evidence(chunks):
    chunks = chunks[:2]
    vectors = [[1, 0], [0, 1], [1, 0]]
    semantic = semantic_search('question', chunks, lambda texts: vectors)
    assert semantic[0] == chunks[1].id
    assert hybrid_search([chunks[1].id], semantic)[0] == chunks[1].id


def test_evaluation_reports_hit_and_miss_and_skips_unlabelled(sources, chunks):
    case = {'id': 'case', 'question': 'Frodo', 'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 1}}
    vectors = [[1, 0]] + [[1, 0] if i == 1 else [0, 1] for i in range(len(chunks))]
    records = list(evaluate([case, {'id': 'unlabelled'}], sources, lambda texts: vectors, 1))
    assert len(records) == 1
    assert records[0]['results']['lexical']['hit']
    assert not records[0]['results']['semantic']['hit']


def test_mismatched_revisions_are_rejected_before_embedding(sources, chunks):
    case = {'id': 'case', 'question': 'Frodo', 'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 2}}
    def embed(texts):
        pytest.fail('Embedding must not run')
    with pytest.raises(ValueError):
        list(evaluate([case], sources, embed, 1))


def test_zero_vectors_are_rejected(chunks):
    with pytest.raises(ValueError):
        semantic_search('question', chunks[:1], lambda texts: [[0, 0], [1, 0]])
