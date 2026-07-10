"""ragidx: keyword index over local notes with top-k lookup."""

from __future__ import annotations

import math
import re
import sqlite3
import sys
from pathlib import Path

TOKEN_RE = re.compile(r"[a-z0-9][a-z0-9_'-]*")
TEXT_SUFFIXES = {".md", ".markdown", ".txt", ".rst", ".json"}
STOPWORDS = frozenset(
    "a an and are as at be but by for from if in into is it of on or that the "
    "this to we you".split()
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    doc_id INTEGER PRIMARY KEY,
    path TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS terms (
    term TEXT NOT NULL,
    doc_id INTEGER NOT NULL,
    tf INTEGER NOT NULL,
    PRIMARY KEY (term, doc_id)
);
CREATE INDEX IF NOT EXISTS idx_terms_term ON terms(term);
"""


def tokenize(text: str) -> list[str]:
    """Lowercase, split on punctuation, drop stopwords and single chars."""
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOPWORDS and len(t) > 1]


def count_terms(tokens: list[str]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for token in tokens:
        counts[token] = counts.get(token, 0) + 1
    return counts


def title_for(path: Path, text: str) -> str:
    """First heading, else first non-empty line, else the file stem."""
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            return stripped.lstrip("#").strip() or path.stem
        if stripped:
            return stripped[:80]
    return path.stem


def iter_notes(root: Path):
    root = Path(root)
    if root.is_file():
        yield root
        return
    for path in sorted(root.rglob("*")):
        if path.is_file() and path.suffix.lower() in TEXT_SUFFIXES:
            yield path


def connect(db_path: Path) -> sqlite3.Connection:
    db = Path(db_path)
    if db.parent != Path("."):
        db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db))
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def clear(conn: sqlite3.Connection) -> None:
    conn.executescript("DELETE FROM terms; DELETE FROM documents;")


def put_document(conn: sqlite3.Connection, path: str, title: str, counts: dict[str, int]) -> int:
    row = conn.execute("SELECT doc_id FROM documents WHERE path = ?", (path,)).fetchone()
    if row is None:
        cur = conn.execute("INSERT INTO documents(path, title) VALUES (?, ?)", (path, title))
        doc_id = int(cur.lastrowid)
    else:
        doc_id = int(row["doc_id"])
        conn.execute("DELETE FROM terms WHERE doc_id = ?", (doc_id,))
        conn.execute("UPDATE documents SET title = ? WHERE doc_id = ?", (title, doc_id))
    conn.executemany(
        "INSERT INTO terms(term, doc_id, tf) VALUES (?, ?, ?)",
        [(term, doc_id, tf) for term, tf in sorted(counts.items())],
    )
    return doc_id


def build(conn: sqlite3.Connection, root: Path) -> int:
    """Replace the stored index with the notes found under root."""
    clear(conn)
    seen = 0
    for path in iter_notes(root):
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError as exc:
            print(f"skip {path}: {exc}", file=sys.stderr)
            continue
        tokens = tokenize(text)
        if not tokens:
            continue
        put_document(conn, path.as_posix(), title_for(path, text), count_terms(tokens))
        seen += 1
    conn.commit()
    return seen


def stats(conn: sqlite3.Connection) -> dict[str, int]:
    docs = conn.execute("SELECT COUNT(*) AS n FROM documents").fetchone()["n"]
    terms = conn.execute("SELECT COUNT(DISTINCT term) AS n FROM terms").fetchone()["n"]
    return {"documents": int(docs), "terms": int(terms)}
