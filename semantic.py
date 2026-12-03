"""Verse embeddings via local Ollama, plus semantic and hybrid retrieval.

Build once:  python semantic.py build
"""

from __future__ import annotations

import argparse
import json
import math
import os
import urllib.request
from array import array
from operator import mul

from database import DB_PATH
from retrieval.models import SearchResult
from retrieval.repository import connection, resolve_translation
from retrieval.search import _verse

EMBED_MODEL = "nomic-embed-text:v1.5"
RRF_K = 60
_cache = {}


def ollama_embed(texts, model=EMBED_MODEL):
    from conversation import DEFAULT_ENDPOINT, ModelUnavailableError, _validate_endpoint

    endpoint = _validate_endpoint(os.environ.get("DISCERN_OLLAMA_ENDPOINT", DEFAULT_ENDPOINT))
    request = urllib.request.Request(
        f"{endpoint}/api/embed",
        data=json.dumps({"model": model, "input": texts}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(request, timeout=300) as response:
            return json.loads(response.read())["embeddings"]
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        raise ModelUnavailableError(f"Embedding failed with {model}: {exc}") from exc


def _normalized(vector):
    norm = math.sqrt(sum(x * x for x in vector)) or 1.0
    return array("f", (x / norm for x in vector))


def _ensure_table(conn):
    conn.execute(
        """CREATE TABLE IF NOT EXISTS verse_embeddings (
            verse_id INTEGER PRIMARY KEY REFERENCES verses(id),
            model TEXT NOT NULL,
            vector BLOB NOT NULL)"""
    )


def build_index(db_path=DB_PATH, translation="WEBP", model=EMBED_MODEL, batch=64, embed=None):
    """Embed every non-empty verse lacking a vector for this model. Resumable."""
    embed = embed or (lambda texts: ollama_embed(texts, model))
    with connection(db_path) as conn:
        _ensure_table(conn)
        tid = resolve_translation(conn, translation).id
        rows = conn.execute(
            """SELECT v.id, b.name, v.chapter, v.verse, v.text FROM verses v
               JOIN books b ON b.id = v.book_id
               LEFT JOIN verse_embeddings e ON e.verse_id = v.id AND e.model = ?
               WHERE v.translation_id = ? AND v.text <> '' AND e.verse_id IS NULL
               ORDER BY v.id""",
            (model, tid),
        ).fetchall()
        for start in range(0, len(rows), batch):
            chunk = rows[start:start + batch]
            # nomic models expect task prefixes; the reference adds book/chapter context.
            vectors = embed([f"search_document: {r[1]} {r[2]}:{r[3]} {r[4]}" for r in chunk])
            conn.executemany(
                "INSERT OR REPLACE INTO verse_embeddings VALUES (?, ?, ?)",
                [(r[0], model, _normalized(v).tobytes()) for r, v in zip(chunk, vectors)],
            )
            conn.commit()
            print(f"embedded {min(start + batch, len(rows))}/{len(rows)}", flush=True)
    _cache.clear()
    return len(rows)


def _load(db_path, translation, model):
    key = (str(db_path), translation, model)
    if key not in _cache:
        with connection(db_path) as conn:
            _ensure_table(conn)
            tid = resolve_translation(conn, translation).id
            rows = conn.execute(
                """SELECT e.verse_id, e.vector FROM verse_embeddings e
                   JOIN verses v ON v.id = e.verse_id
                   WHERE e.model = ? AND v.translation_id = ?""",
                (model, tid),
            ).fetchall()
        _cache[key] = [(row[0], array("f", row[1])) for row in rows]
    return _cache[key]


def has_index(db_path=DB_PATH, translation="WEBP", model=EMBED_MODEL):
    return bool(_load(db_path, translation, model))


def semantic_search(question, limit=10, translation="WEBP", db_path=DB_PATH,
                    model=EMBED_MODEL, embed=None):
    """Rank verses by cosine similarity; rank field is negated score (lower is better)."""
    vectors = _load(db_path, translation, model)
    if not vectors:
        return []
    embed = embed or (lambda texts: ollama_embed(texts, model))
    query = _normalized(embed([f"search_query: {question}"])[0])
    # shortcut: pure-Python brute force (~1-2s over 31k verses); move to numpy/sqlite-vec if latency matters.
    scored = sorted(((sum(map(mul, query, v)), vid) for vid, v in vectors), reverse=True)[:limit]
    with connection(db_path) as conn:
        results = []
        for score, vid in scored:
            row = conn.execute(
                """SELECT v.id AS verse_id, b.id AS book_id, b.name AS book, b.usfm_code AS usfm_code,
                          v.chapter, v.verse, v.text, t.abbreviation AS translation
                   FROM verses v JOIN books b ON b.id = v.book_id
                   JOIN translations t ON t.id = v.translation_id WHERE v.id = ?""",
                (vid,),
            ).fetchone()
            results.append(SearchResult(verse=_verse(row), rank=-score))
    return results


def hybrid_search(question, limit=10, translation="WEBP", db_path=DB_PATH, embed=None):
    """Reciprocal-rank fusion of semantic results and the lexical fallback."""
    from conversation import _lexical_retrieve

    pool = max(limit * 3, 20)
    lists = [
        semantic_search(question, pool, translation, db_path, embed=embed),
        _lexical_retrieve(question, limit=pool, translation=translation, db_path=db_path),
    ]
    fused = {}
    for results in lists:
        for position, result in enumerate(results, 1):
            score, _ = fused.get(result.verse.verse_id, (0.0, result))
            fused[result.verse.verse_id] = (score + 1 / (RRF_K + position), result)
    ranked = sorted(fused.values(), key=lambda pair: -pair[0])[:limit]
    return [SearchResult(verse=result.verse, rank=-score) for score, result in ranked]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["build"])
    parser.add_argument("--db", default=DB_PATH)
    parser.add_argument("--translation", default="WEBP")
    args = parser.parse_args()
    print(f"done: {build_index(args.db, args.translation)} verses embedded")
