import hashlib
from dataclasses import dataclass


@dataclass(frozen=True)
class Chunk:
    id: str
    title: str
    revision: int
    text: str
    start: int
    end: int


def split_sources(sources, max_chars=600):
    if max_chars < 32:
        raise ValueError("Chunk size is too small")
    chunks = []
    for source in sources:
        start = 0
        while start < len(source.text):
            end = min(start + max_chars, len(source.text))
            if end < len(source.text):
                boundary = max(source.text.rfind("\n", start + 1, end), source.text.rfind(" ", start + 1, end))
                if boundary > start:
                    end = boundary + 1
            text = source.text[start:end]
            if text.strip():
                key = f"{source.title}\0{source.revision}\0{start}\0{end}\0{text}".encode()
                chunks.append(Chunk(hashlib.sha256(key).hexdigest(), source.title, source.revision, text, start, end))
            start = end
    return chunks
