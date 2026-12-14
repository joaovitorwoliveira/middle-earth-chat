import argparse
import json
from pathlib import Path

from evaluations import CASES_DIR
from guide.retrieval.chunks import split_sources
from guide.retrieval.embeddings import MODEL_NAME
from guide.retrieval.hybrid import LEXICAL_RANK_WEIGHT, english_lexical_search, hybrid_search, lexical_search, semantic_search
from guide.storage.corpus import read_sources
from guide.storage.embedding_cache import PassageEmbeddingCache


def evaluate(cases, sources, embed, k):
    if k < 1:
        raise ValueError('k must be positive')
    chunks = split_sources(sources)
    available = {chunk.id for chunk in chunks}
    revisions = {source.title: source.revision for source in sources}
    eligible = [case for case in cases if case.get('expected_chunk_ids')]
    if not eligible:
        raise ValueError('No cases with expected chunks')
    for case in eligible:
        expected_revisions = case.get('expected_source_revisions')
        if not isinstance(expected_revisions, dict) or not expected_revisions or any(revisions.get(title) != revision for title, revision in expected_revisions.items()) or not set(case['expected_chunk_ids']) <= available:
            raise ValueError('Case references do not match corpus revisions or chunks')
    for case in eligible:
        lexical = lexical_search(case['question'], chunks)
        semantic = semantic_search(case['question'], chunks, embed)
        rankings = {'lexical': lexical, 'semantic': semantic, 'hybrid': hybrid_search(lexical, semantic)}
        if case.get('english_question'):
            english_lexical = english_lexical_search(case['english_question'], chunks)
            english_semantic = semantic_search(case['english_question'], chunks, embed)
            rankings.update({'english_lexical': english_lexical, 'english_semantic': english_semantic,
                             'english_hybrid': hybrid_search(english_lexical, english_semantic),
                             'english_weighted_hybrid': hybrid_search(english_lexical, english_semantic, lexical_weight=LEXICAL_RANK_WEIGHT)})
        expected = set(case['expected_chunk_ids'])
        yield {'case_id': case['id'], 'evaluation_group': case.get('evaluation_group', 'existing'), 'expected_chunk_ids': case['expected_chunk_ids'], 'k': k,
               'results': {name: {'chunk_ids': ranking[:k], 'hit': bool(expected.intersection(ranking[:k])),
                                  'first_expected_rank': next((rank for rank, chunk_id in enumerate(ranking, 1) if chunk_id in expected), None)}
                           for name, ranking in rankings.items()}}


def main():
    parser = argparse.ArgumentParser(description='Compare retrieval methods without paid API calls')
    parser.add_argument('--corpus', required=True)
    parser.add_argument('--k', type=int, default=5)
    parser.add_argument('--model-cache', default=None)
    parser.add_argument('--cases', default=CASES_DIR / 'evaluation_cases.json')
    parser.add_argument('--embedding-cache', default=None, help='Optional SQLite cache for source passage embeddings')
    args = parser.parse_args()
    if args.k < 1:
        parser.error('k must be positive')
    from fastembed import TextEmbedding
    model = TextEmbedding(MODEL_NAME, cache_dir=args.model_cache)
    embed = lambda texts: (vector.tolist() for vector in model.embed(texts))
    cache = PassageEmbeddingCache(args.embedding_cache, MODEL_NAME, embed) if args.embedding_cache else None
    cases = json.loads(Path(args.cases).read_text(encoding='utf-8'))
    try:
        records = list(evaluate(cases, read_sources(args.corpus), cache or embed, args.k))
    except ValueError as error:
        parser.error(str(error))
    finally:
        if cache:
            cache.close()
    for record in records:
        print(json.dumps(record, ensure_ascii=False))
    print(json.dumps({'evaluated': len(records), 'excluded_without_expected_chunks': len(cases) - len(records),
                      'hits': {name: sum(record['results'][name]['hit'] for record in records) for name in ('lexical', 'semantic', 'hybrid')},
                      'english_lexical': {'evaluated': sum('english_lexical' in record['results'] for record in records),
                                          'hits': sum(record['results']['english_lexical']['hit'] for record in records if 'english_lexical' in record['results'])},
                      'english_comparison': {group: {'evaluated': sum(record['evaluation_group'] == group and 'english_lexical' in record['results'] for record in records),
                                                     'hits': {method: sum(record['results'][method]['hit'] for record in records if record['evaluation_group'] == group and method in record['results'])
                                                              for method in ('english_lexical', 'english_semantic', 'english_hybrid', 'english_weighted_hybrid')}}
                                             for group in ('existing', 'new')}}))


if __name__ == '__main__':
    main()
