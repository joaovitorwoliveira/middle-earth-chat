import unittest

from guide.chunks import split_sources
from guide.core import Source
from guide.evaluate_retrieval import evaluate
from guide.retrieval import hybrid_search, lexical_search, semantic_search


class RetrievalTests(unittest.TestCase):
    def setUp(self):
        self.sources = [Source('Example', 1, 'Frodo carried the ring. ' * 25 + 'Bilbo offered to carry it. ' * 25)]
        self.chunks = split_sources(self.sources)

    def test_lexical_returns_relevant_chunk_and_no_results_without_matches(self):
        self.assertEqual(lexical_search('Frodo', self.chunks)[0], self.chunks[0].id)
        self.assertEqual(lexical_search('unrelated', self.chunks), [])

    def test_semantic_and_fusion_rank_by_expected_evidence(self):
        chunks = self.chunks[:2]
        vectors = [[1, 0], [0, 1], [1, 0]]
        semantic = semantic_search('question', chunks, lambda texts: vectors)
        self.assertEqual(semantic[0], chunks[1].id)
        self.assertEqual(hybrid_search([chunks[1].id], semantic)[0], chunks[1].id)

    def test_evaluation_reports_hit_and_miss_and_skips_unlabelled(self):
        chunks = self.chunks
        case = {'id': 'case', 'question': 'Frodo', 'expected_chunk_ids': [chunks[0].id], 'expected_source_revisions': {'Example': 1}}
        vectors = [[1, 0]] + [[1, 0] if i == 1 else [0, 1] for i in range(len(chunks))]
        records = list(evaluate([case, {'id': 'unlabelled'}], self.sources, lambda texts: vectors, 1))
        self.assertEqual(len(records), 1)
        self.assertTrue(records[0]['results']['lexical']['hit'])
        self.assertFalse(records[0]['results']['semantic']['hit'])

    def test_mismatched_revisions_are_rejected_before_embedding(self):
        case = {'id': 'case', 'question': 'Frodo', 'expected_chunk_ids': [self.chunks[0].id], 'expected_source_revisions': {'Example': 2}}
        with self.assertRaises(ValueError):
            list(evaluate([case], self.sources, lambda texts: self.fail('Embedding must not run'), 1))

    def test_zero_vectors_are_rejected(self):
        with self.assertRaises(ValueError):
            semantic_search('question', self.chunks[:1], lambda texts: [[0, 0], [1, 0]])


if __name__ == '__main__':
    unittest.main()
