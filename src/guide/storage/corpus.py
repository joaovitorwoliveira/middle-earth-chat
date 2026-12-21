import argparse
import json
import sqlite3
from pathlib import Path

from guide.sources import Source


TITLES = {"The Council of Elrond", "Fellowship of the Ring"}


def import_sources(input_path, database_path, *, add_only=False):
    data = json.loads(Path(input_path).read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("Expected a non-empty source list")
    sources = []
    for item in data:
        if not isinstance(item, dict):
            raise ValueError("Invalid source")
        title, revision, text = item.get("title"), item.get("revision"), item.get("text")
        if not isinstance(title, str) or not title.strip() or title != title.strip() or len(title) > 250 or type(revision) is not int or revision < 1:
            raise ValueError("Invalid source title or revision")
        if not isinstance(text, str) or not text.strip() or len(text) > 60000:
            raise ValueError("Invalid source text")
        sources.append(Source(title, revision, text.strip()))
    titles = {source.title for source in sources}
    if add_only:
        if len(titles) != len(sources):
            raise ValueError("Expected distinct source pages")
        _add_sources(sources, database_path)
        return
    if len(titles) != len(sources) or not TITLES <= titles:
        raise ValueError("Expected distinct source pages including the original two")
    with sqlite3.connect(database_path) as connection:
        connection.execute("CREATE TABLE IF NOT EXISTS sources (title TEXT PRIMARY KEY, revision INTEGER NOT NULL, text TEXT NOT NULL)")
        connection.executemany("INSERT INTO sources (title, revision, text) VALUES (?, ?, ?) ON CONFLICT(title) DO UPDATE SET revision=excluded.revision, text=excluded.text", [(source.title, source.revision, source.text) for source in sources])


def _add_sources(sources, database_path):
    path = Path(database_path).resolve()
    if not path.is_file():
        raise ValueError("Source database does not exist")
    with sqlite3.connect(f"{path.as_uri()}?mode=rw", uri=True) as connection:
        connection.execute("BEGIN IMMEDIATE")
        existing = {row[0]: Source(*row) for row in connection.execute("SELECT title, revision, text FROM sources")}
        if not TITLES <= existing.keys():
            raise ValueError("Source database is incomplete")
        new_rows = []
        for source in sources:
            if source.title not in existing:
                new_rows.append((source.title, source.revision, source.text))
            elif existing[source.title] != source:
                raise ValueError(f"Source already exists with different data: {source.title}")
        connection.executemany("INSERT INTO sources (title, revision, text) VALUES (?, ?, ?)", new_rows)


def read_sources(database_path):
    path = Path(database_path)
    if not path.is_file():
        raise ValueError("Source database does not exist")
    with sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True) as connection:
        rows = connection.execute("SELECT title, revision, text FROM sources ORDER BY title").fetchall()
    sources = tuple(Source(*row) for row in rows)
    if not TITLES <= {source.title for source in sources}:
        raise ValueError("Source database is incomplete")
    return sources


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Import source pages into a local corpus.")
    parser.add_argument("input", metavar="INPUT.json")
    parser.add_argument("database", metavar="DATABASE.db")
    parser.add_argument("--add-only", action="store_true", help="Add pages without replacing existing sources.")
    args = parser.parse_args()
    import_sources(args.input, args.database, add_only=args.add_only)
