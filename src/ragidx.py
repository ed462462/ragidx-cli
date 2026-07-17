"""ragidx: keyword index over local notes with top-k lookup."""

from __future__ import annotations

import argparse
import json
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


def search(conn: sqlite3.Connection, query: str, limit: int = 5) -> list[dict]:
    """Score documents by (1 + log tf) * idf summed over the query terms."""
    tokens = tokenize(query)
    if not tokens:
        return []
    total = max(stats(conn)["documents"], 1)
    scores: dict[int, float] = {}
    meta: dict[int, tuple[str, str]] = {}
    for token in tokens:
        rows = conn.execute(
            "SELECT t.doc_id, t.tf, d.path, d.title FROM terms t "
            "JOIN documents d ON d.doc_id = t.doc_id WHERE t.term = ?",
            (token,),
        ).fetchall()
        if not rows:
            continue
        idf = math.log(1 + total / len(rows))
        for row in rows:
            doc_id = int(row["doc_id"])
            meta[doc_id] = (row["path"], row["title"])
            scores[doc_id] = scores.get(doc_id, 0.0) + (1 + math.log(row["tf"])) * idf
    ranked = sorted(scores.items(), key=lambda item: (-item[1], meta[item[0]][0]))
    results = []
    for doc_id, score in ranked[:limit]:
        path, title = meta[doc_id]
        results.append({"path": path, "title": title, "score": round(score, 4)})
    return results


def format_text(results: list[dict]) -> str:
    if not results:
        return "no matches"
    return "\n".join(
        f"{rank}. {item['path']}  {item['score']:.4f}  {item['title']}"
        for rank, item in enumerate(results, start=1)
    )


def cmd_build(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        count = build(conn, args.root)
        info = stats(conn)
    finally:
        conn.close()
    print(f"indexed {count} documents into {args.db} ({info['terms']} terms)")
    return 0


def cmd_search(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        results = search(conn, args.query, limit=args.top)
    finally:
        conn.close()
    if args.json:
        print(json.dumps(results, indent=2))
    else:
        print(format_text(results))
    return 0 if results else 1


def cmd_stats(args: argparse.Namespace) -> int:
    conn = connect(args.db)
    try:
        info = stats(conn)
    finally:
        conn.close()
    print(json.dumps(info, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ragidx", description="keyword index for local notes")
    sub = parser.add_subparsers(dest="command", required=True)

    p_build = sub.add_parser("build", help="rebuild the index from a notes directory")
    p_build.add_argument("root", type=Path)
    p_build.add_argument("--db", type=Path, default=Path("idx.db"))
    p_build.set_defaults(func=cmd_build)

    p_search = sub.add_parser("search", help="top-k lookup for a keyword query")
    p_search.add_argument("query")
    p_search.add_argument("--db", type=Path, default=Path("idx.db"))
    p_search.add_argument("--top", type=int, default=5)
    p_search.add_argument("--json", action="store_true")
    p_search.set_defaults(func=cmd_search)

    p_stats = sub.add_parser("stats", help="show index size")
    p_stats.add_argument("--db", type=Path, default=Path("idx.db"))
    p_stats.set_defaults(func=cmd_stats)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if getattr(args, "top", 1) < 1:
        parser.error("--top must be at least 1")
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
