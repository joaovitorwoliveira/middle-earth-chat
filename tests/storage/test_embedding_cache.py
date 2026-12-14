import sqlite3

import pytest

from guide.storage.embedding_cache import PassageEmbeddingCache


def test_reuses_passages_across_runs_without_storing_questions(tmp_path):
    path = tmp_path / 'vectors.db'
    calls = []
    def embed(texts):
        calls.append(list(texts))
        return [[1.0, float(len(text))] for text in texts]
    first = PassageEmbeddingCache(path, 'model-a', embed)
    expected = first(['private question', 'first passage', 'second passage'])
    first.close()
    second = PassageEmbeddingCache(path, 'model-a', embed)
    actual = second(['another question', 'first passage', 'second passage'])
    assert actual[1:] == expected[1:]
    assert calls[1] == ['another question']
    second(['question', 'first passage', 'changed passage'])
    assert calls[2] == ['question', 'changed passage']
    second.close()
    other = PassageEmbeddingCache(path, 'model-b', embed)
    other(['question', 'first passage'])
    assert calls[3] == ['question', 'first passage']
    other.close()
    with sqlite3.connect(path) as connection:
        saved = str(connection.execute('SELECT * FROM embeddings').fetchall())
    assert 'private question' not in saved
    assert 'first passage' not in saved


def test_invalid_embeddings_are_not_cached(tmp_path):
    path = tmp_path / 'vectors.db'
    cache = PassageEmbeddingCache(path, 'model', lambda texts: [[1, 0], [float('nan'), 1]])
    with pytest.raises(ValueError):
        cache(['question', 'passage'])
    cache.close()
    with sqlite3.connect(path) as connection:
        assert connection.execute('SELECT COUNT(*) FROM embeddings').fetchone()[0] == 0
