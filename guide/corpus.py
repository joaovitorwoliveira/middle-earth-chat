import json
import sqlite3
import sys
from pathlib import Path

from guide.core import Source


TITLES = {"The Council of Elrond", "Fellowship of the Ring"}


def import_sources(input_path, database_path):
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or len(data) != len(TITLES):
        raise ValueError("Expected the two agreed source pages")
    sources = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Invalid source")
        title, revision, text = item.get("title"), item.get("revision"), item.get("text")
        if title not in TITLES or type(revision) is not int or revision < 1:
            raise ValueError("Invalid source title or revision")
        if not isinstance(text, str) or not text.strip() or len(text) > 60000:
            raise ValueError("Invalid source text")
        sources.append(Source(title, revision, text.strip()))
    if {source.title for source in sources} != TITLES:
        raise ValueError("Expected both distinct source pages")
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS sources (title TEXT PRIMARY KEY, revision INTEGER NOT NULL, text TEXT NOT NULL)")
        connection.executemany("INSERT INTO sources (title, revision, text) VALUES (?, ?, ?) ON CONFLICT(title) DO UPDATE SET revision=excluded.revision, text=excluded.text", [(source.title, source.revision, source.text) for source in sources])


def read_sources(database_path):
    path = Path(database_path)
    if not path.is_file():
        raise ValueError("Source database does not exist")
    with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as connection:
        rows = connection.execute("SELECT title, revision, text FROM sources ORDER BY title").fetchall()
    sources = tuple(Source(*row) for row in rows)
    if {source.title for source in sources} != TITLES:
        raise ValueError("Source database is incomplete")
    return sources


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Usage: python -m guide.corpus INPUT.json DATABASE.db")
    import_sources(sys.argv[1], sys.argv[2])
