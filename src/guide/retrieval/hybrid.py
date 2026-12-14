import math
import re
from collections import Counter

from langchain_text_splitters import RecursiveCharacterTextSplitter
from snowballstemmer import stemmer

from guide.retrieval.chunks import split_sources
from guide.sources import Source


ENGLISH_STOP_WORDS = frozenset('a an and are as at be by did do for from had has he her his in into is it its of on or that the their them there they this through to was were what where which who whom why with would'.split())
ENGLISH_STEMMER = stemmer('english')
LEXICAL_RANK_WEIGHT = 3
CONTEXT_OVERLAP_CHARS = 160


def terms(text):
    return re.findall(r"[^\W_]+", text.casefold())


def lexical_search(question, chunks):
    return rank_lexical(question, chunks, terms)


def english_lexical_search(question, chunks):
    def english_terms(text):
        return ENGLISH_STEMMER.stemWords([term for term in terms(text) if term not in ENGLISH_STOP_WORDS])
    return rank_lexical(question, chunks, english_terms)


def retrieve_sources(question, sources, limit=10):
    chunks = split_sources(sources)
    by_id = {chunk.id: chunk for chunk in chunks}
    return [Source(by_id[chunk_id].title, by_id[chunk_id].revision, by_id[chunk_id].text)
            for chunk_id in english_lexical_search(question, chunks)[:limit]]


def retrieve_semantic_sources(question, sources, embed, limit=10):
    chunks = split_sources(sources)
    by_id = {chunk.id: chunk for chunk in chunks}
    return [Source(by_id[chunk_id].title, by_id[chunk_id].revision, by_id[chunk_id].text)
            for chunk_id in semantic_search(question, chunks, embed)[:limit]]


def retrieve_hybrid_sources(question, sources, embed, limit=10):
    chunks = split_sources(sources)
    by_id = {chunk.id: chunk for chunk in chunks}
    lexical = english_lexical_search(question, chunks)
    semantic = semantic_search(question, chunks, embed)
    ranking = hybrid_search(lexical, semantic, lexical_weight=LEXICAL_RANK_WEIGHT)
    originals = {(source.title, source.revision): source for source in sources}
    selected = []
    for chunk_id in ranking[:limit]:
        chunk = by_id[chunk_id]
        source = originals[(chunk.title, chunk.revision)]
        start = max(0, chunk.start - CONTEXT_OVERLAP_CHARS)
        end = min(len(source.text), chunk.end + CONTEXT_OVERLAP_CHARS)
        selected.append(Source(chunk.title, chunk.revision, source.text[start:end]))
    return selected


def rank_lexical(question, chunks, tokenize):
    documents = [Counter(tokenize(chunk.text)) for chunk in chunks]
    lengths = [sum(document.values()) for document in documents]
    average = sum(lengths) / len(lengths) if lengths else 0
    scores = [0.0] * len(chunks)
    for term in set(tokenize(question)):
        frequency = sum(term in document for document in documents)
        if not frequency:
            continue
        inverse = math.log(1 + (len(chunks) - frequency + 0.5) / (frequency + 0.5))
        for index, document in enumerate(documents):
            count = document[term]
            if count:
                scores[index] += inverse * count * 2.2 / (count + 1.2 * (0.25 + 0.75 * lengths[index] / average))
    return [chunks[i].id for i in sorted(range(len(chunks)), key=lambda i: (-scores[i], chunks[i].id)) if scores[i] > 0]


def semantic_search(question, chunks, embed):
    if not chunks:
        return []
    splitter = RecursiveCharacterTextSplitter(chunk_size=220, chunk_overlap=40)
    pieces = [(chunk.id, text) for chunk in chunks for text in splitter.split_text(chunk.text)]
    vectors = list(embed([question] + [text for _, text in pieces]))
    if len(vectors) != len(pieces) + 1 or not vectors[0]:
        raise ValueError('Invalid embedding count or dimensions')
    query = vectors[0]
    if any(len(vector) != len(query) for vector in vectors):
        raise ValueError('Inconsistent embedding dimensions')
    def norm(vector):
        return math.sqrt(sum(float(value) ** 2 for value in vector))
    query_norm = norm(query)
    if not query_norm:
        raise ValueError('Empty query embedding')
    scores = {}
    for (chunk_id, _), vector in zip(pieces, vectors[1:]):
        magnitude = norm(vector)
        if not magnitude:
            raise ValueError('Empty document embedding')
        score = sum(float(a) * float(b) for a, b in zip(query, vector)) / (query_norm * magnitude)
        if not math.isfinite(score):
            raise ValueError('Non-finite embedding')
        scores[chunk_id] = max(scores.get(chunk_id, -1.0), score)
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))


def hybrid_search(lexical, semantic, constant=60, lexical_weight=1):
    scores = {}
    for ranking, weight in ((lexical, lexical_weight), (semantic, 1)):
        for rank, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] = scores.get(chunk_id, 0) + weight / (constant + rank)
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))
