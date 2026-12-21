import json
import sys
from types import SimpleNamespace

import pytest

from guide.retrieval.chunks import split_sources
from guide.sources import Source
from evaluations import evaluate_retrieval
from evaluations.evaluate_retrieval import evaluate
from guide.retrieval.hybrid import english_lexical_search, hybrid_search, lexical_search, retrieve_sources, semantic_search


@pytest.fixture
def sources():
    return [Source('Example', 1, 'Frodo carried the ring. ' * 25 + 'Bilbo offered to carry it. ' * 25)]


@pytest.fixture
def chunks(sources):
    return split_sources(sources)


def test_lexical_returns_relevant_chunk_and_no_results_without_matches(chunks):
    assert lexical_search('Frodo', chunks)[0] == chunks[0].id
    assert lexical_search('unrelated', chunks) == []


def test_english_lexical_finds_word_variants_and_ignores_common_words():
    documents = split_sources([Source('Relevant', 1, 'Bilbo volunteered to carry the Ring.'),
                               Source('Other', 1, 'The wizard carried a staff.')])
    assert english_lexical_search('Who volunteers?', documents) == [documents[0].id]
    assert english_lexical_search('Who is the?', documents) == []


def test_retrieval_returns_bounded_source_passages():
    sources = [Source(f'Source {i}', i, f'Bilbo offered the ring {i}.') for i in range(12)]
    selected = retrieve_sources('Who offered the ring?', sources)
    assert len(selected) == 10
    assert all(source in sources for source in selected)
    assert retrieve_sources('Unknown zebras', sources) == []


def test_evaluation_reports_english_search_when_translation_is_supplied(sources, chunks):
    case = {'id': 'case', 'question': 'Quem?', 'english_question': 'Who carried the ring?',
            'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 1}}
    result = next(evaluate([case], sources, lambda texts: [[1, 0] for _ in texts], 1))
    assert result['results']['english_lexical']['hit']
    assert {'english_lexical', 'english_semantic', 'english_hybrid', 'english_weighted_hybrid'} <= result['results'].keys()


def test_english_hybrid_combines_complementary_rankings():
    sources = [Source('Example', 7, 'Frodo carried the ring. ' * 25), Source('Other', 8, 'Bilbo volunteered to carry it.')]
    chunks = split_sources(sources)
    case = {'id': 'case', 'question': 'irrelevant', 'english_question': 'Who volunteered?',
            'expected_chunk_ids': [chunks[-1].id], 'expected_source_revisions': {'Example': 7, 'Other': 8}}
    def embed(texts):
        return [[1, 0] if index == 0 or 'Bilbo' in text else [0, 1] for index, text in enumerate(texts)]
    result = next(evaluate([case], sources, embed, 1))
    assert result['results']['english_lexical']['chunk_ids'] == [chunks[-1].id]
    assert result['results']['english_hybrid']['hit']


def test_cli_reports_english_comparison_by_case_group(sources, chunks, tmp_path, monkeypatch, capsys):
    cases = [{'id': 'new-case', 'question': 'Frodo', 'english_question': 'Frodo', 'evaluation_group': 'new',
              'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 1}}]
    path = tmp_path / 'cases.json'
    path.write_text(json.dumps(cases), encoding='utf-8')
    class Model:
        def __init__(self, *args, **kwargs):
            pass
        def embed(self, texts):
            class Vector:
                def tolist(self):
                    return [1, 0]
            return [Vector() for _ in texts]
    monkeypatch.setitem(sys.modules, 'fastembed', SimpleNamespace(TextEmbedding=Model))
    monkeypatch.setattr(evaluate_retrieval, 'read_sources', lambda path: sources)
    monkeypatch.setattr(sys, 'argv', ['evaluate_retrieval', '--corpus', 'unused', '--k', '3', '--cases', str(path)])
    evaluate_retrieval.main()
    records = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert records[0]['evaluation_group'] == 'new'
    assert records[-1]['english_comparison']['new']['evaluated'] == 1
    assert records[-1]['english_comparison']['new']['hits']['english_lexical'] == 1
    assert records[-1]['english_comparison']['existing']['evaluated'] == 0


def test_semantic_and_fusion_rank_by_expected_evidence(chunks):
    chunks = chunks[:2]
    def embed(texts):
        return [[1, 0] if index == 0 or 'Bilbo' in text else [0, 1] for index, text in enumerate(texts)]
    semantic = semantic_search('question', chunks, embed)
    assert semantic[0] == chunks[1].id
    assert hybrid_search([chunks[1].id], semantic)[0] == chunks[1].id


def test_evaluation_reports_hit_and_miss_and_skips_unlabelled(sources, chunks):
    case = {'id': 'case', 'question': 'Frodo', 'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 1}}
    def embed(texts):
        return [[1, 0] if index == 0 or 'Bilbo' in text else [0, 1] for index, text in enumerate(texts)]
    records = list(evaluate([case, {'id': 'unlabelled'}], sources, embed, 1))
    assert len(records) == 1
    assert records[0]['results']['lexical']['hit']
    assert not records[0]['results']['semantic']['hit']
    assert records[0]['results']['lexical']['first_expected_rank'] == 1
    assert records[0]['results']['semantic']['first_expected_rank'] == 3


def test_evaluation_reports_missing_lexical_evidence_as_null(sources, chunks):
    case = {'id': 'case', 'question': 'unrelated', 'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 1}}
    result = next(evaluate([case], sources, lambda texts: [[1, 0] for _ in texts], 1))
    assert result['results']['lexical']['first_expected_rank'] is None


def test_mismatched_revisions_are_rejected_before_embedding(sources, chunks):
    case = {'id': 'case', 'question': 'Frodo', 'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 2}}
    def embed(texts):
        pytest.fail('Embedding must not run')
    with pytest.raises(ValueError):
        list(evaluate([case], sources, embed, 1))


def test_evaluation_accepts_additional_unreferenced_source(sources, chunks):
    case = {'id': 'case', 'question': 'Frodo', 'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 1}}
    expanded = list(sources) + [Source('Additional', 2, 'Unrelated material.')]
    result = next(evaluate([case], expanded, lambda texts: [[1, 0] for _ in texts], 10))
    assert result['results']['lexical']['hit']


def test_zero_vectors_are_rejected(chunks):
    with pytest.raises(ValueError):
        semantic_search('question', chunks[:1], lambda texts: [[0, 0] if index == 0 else [1, 0] for index, _ in enumerate(texts)])


def test_semantic_search_finds_relevant_passage_at_end_of_chunk():
    sources = [Source('First', 1, 'irrelevant ' * 45 + 'unique-evidence'), Source('Second', 1, 'distractor')]
    chunks = split_sources(sources)
    def embed(texts):
        vectors = []
        for index, text in enumerate(texts):
            if index == 0 or 'unique-evidence' in text[:220]:
                vectors.append([1, 0])
            elif 'distractor' in text:
                vectors.append([0.5, 0.5])
            else:
                vectors.append([0, 1])
        return vectors
    assert semantic_search('question', chunks, embed)[0] == chunks[0].id


def test_semantic_retrieval_returns_most_relevant_passage():
    from guide.retrieval.hybrid import retrieve_semantic_sources
    sources = [Source('Unrelated', 1, 'A wizard carried a staff.'), Source('Relevant', 2, 'Aule made the dwarves.')]
    def embed(texts):
        return [[1, 0] if index == 0 or 'Aule' in text else [0, 1] for index, text in enumerate(texts)]
    result = retrieve_semantic_sources('Who created the dwarves?', sources, embed, limit=1)
    assert result[0].title == 'Relevant'


def test_hybrid_retrieval_can_recover_lexical_evidence_missed_by_embeddings():
    from guide.retrieval.hybrid import retrieve_hybrid_sources
    sources = [Source('Sam', 1, 'Samwise Gamgee was Frodo\'s gardener in the Shire.'),
               Source('Other', 1, 'A distant realm contained many gardens and beautiful gates.')]
    def embed(texts):
        return [[1, 0] if index == 0 or 'distant realm' in text else [0, 1] for index, text in enumerate(texts)]
    result = retrieve_hybrid_sources('What was Samwise Gamgee occupation and the garden gate color?', sources, embed, limit=1)
    assert result[0].title == 'Sam'


def test_hybrid_passage_includes_context_across_chunk_boundary():
    from guide.retrieval.hybrid import retrieve_hybrid_sources
    source = Source('Example', 1, 'a ' * 290 + 'Fëanor named Melkor ' + 'Morgoth, dark enemy of the world.')
    def embed(texts):
        return [[1, 0] for _ in texts]
    passage = retrieve_hybrid_sources('Who did Fëanor name Morgoth?', [source], embed, limit=1)[0]
    assert 'Fëanor named Melkor Morgoth' in passage.text
    assert passage.text in source.text
