"""Persistent embeddings for source passages used by the retrieval experiment."""
import hashlib
import json
import math
import sqlite3


class PassageEmbeddingCache:
    def __init__(self, path, model_name, embed):
        self.connection = sqlite3.connect(path)
        self.connection.execute('CREATE TABLE IF NOT EXISTS embeddings (model TEXT NOT NULL, digest TEXT NOT NULL, vector TEXT NOT NULL, PRIMARY KEY (model, digest))')
        self.model_name = model_name
        self.embed = embed

    def close(self):
        self.connection.close()

    def __call__(self, texts):
        # The first text is the question; only the source passages are persisted.
        question, *passages = texts
        keys = [hashlib.sha256(text.encode('utf-8')).hexdigest() for text in passages]
        found = dict(self.connection.execute('SELECT digest, vector FROM embeddings WHERE model = ?', (self.model_name,)))
        missing = {}
        for key, passage in zip(keys, passages):
            if key not in found:
                missing[key] = passage
        generated = list(self.embed([question, *missing.values()]))
        if len(generated) != len(missing) + 1:
            raise ValueError('Invalid embedding count')
        vectors = [[float(value) for value in vector] for vector in generated]
        dimension = len(vectors[0])
        if not dimension or any(len(vector) != dimension or not all(math.isfinite(value) for value in vector) or not any(vector) for vector in vectors):
            raise ValueError('Invalid embeddings')
        with self.connection:
            self.connection.executemany('INSERT OR REPLACE INTO embeddings (model, digest, vector) VALUES (?, ?, ?)',
                                        [(self.model_name, key, json.dumps(vector)) for key, vector in zip(missing, vectors[1:])])
        found.update({key: json.dumps(vector) for key, vector in zip(missing, vectors[1:])})
        return [vectors[0], *(json.loads(found[key]) for key in keys)]
