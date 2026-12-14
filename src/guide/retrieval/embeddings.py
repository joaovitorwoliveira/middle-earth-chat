import os
from functools import lru_cache
from threading import Lock

from guide.retrieval.hybrid import retrieve_hybrid_sources
from guide.storage.embedding_cache import PassageEmbeddingCache


MODEL_NAME = 'sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2'
model_lock = Lock()


@lru_cache(maxsize=1)
def embedding_model():
    from fastembed import TextEmbedding
    return TextEmbedding(MODEL_NAME, cache_dir=os.environ.get('GUIDE_MODEL_CACHE', '/data/model'), threads=1)


def hybrid_retrieve(question, sources):
    with model_lock:
        model = embedding_model()
        cache = PassageEmbeddingCache(os.environ.get('GUIDE_EMBEDDING_CACHE', '/data/embeddings.db'), MODEL_NAME,
                                      lambda texts: (vector.tolist() for vector in model.embed(texts)))
        try:
            return retrieve_hybrid_sources(question, sources, cache)
        finally:
            cache.close()
