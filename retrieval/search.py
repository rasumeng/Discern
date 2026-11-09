"""Safe full-text search over the FTS5 Scripture index."""

from .errors import (
    InvalidArgumentError,
    InvalidQueryError,
    SearchIndexError,
)
from .models import SearchResult, Verse
from .repository import resolve_translation
from .schema import search_index_status

MAX_QUERY_LENGTH = 500
MIN_LIMIT = 1
MAX_LIMIT = 100
DEFAULT_LIMIT = 10


def _validate_limit(limit):
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise InvalidArgumentError("limit must be an integer")
    if limit < MIN_LIMIT or limit > MAX_LIMIT:
        raise InvalidArgumentError(
            f"limit must be between {MIN_LIMIT} and {MAX_LIMIT}"
        )
    return limit


def _scan_terms(query):
    """Split user text into word chunks and quoted phrase chunks.

    Quotes switch phrase mode. An unclosed quote is treated as a phrase
    that runs to the end of the input, which keeps malformed input safe.
    """
    terms = []
    buffer = []
    in_quote = False

    def flush(kind):
        chunk = "".join(buffer).strip()
        buffer.clear()
        if chunk:
            terms.append((kind, chunk))

    for char in query:
        if char == '"':
            if in_quote:
                flush("phrase")
                in_quote = False
            else:
                flush("word")
                in_quote = True
        elif char.isspace() and not in_quote:
            flush("word")
        else:
            buffer.append(char)

    flush("phrase" if in_quote else "word")
    return terms


def compile_fts_query(query):
    """Compile user input into quoted FTS5 terms.

    Bare chunks are joined with AND. Quoted chunks remain phrases.
    Operators, parentheses, wildcards, and punctuation never reach FTS5
    as syntax because every chunk is wrapped in double quotes.
    """
    if not isinstance(query, str):
        raise InvalidQueryError("Search query must be a string")
    if "\x00" in query:
        raise InvalidQueryError("Search query contains a NUL character")
    if len(query) > MAX_QUERY_LENGTH:
        raise InvalidQueryError(
            f"Search query is longer than {MAX_QUERY_LENGTH} characters"
        )

    compiled = []
    for kind, chunk in _scan_terms(query):
        chunk = chunk.replace('"', "")
        if not any(char.isalnum() for char in chunk):
            continue
        compiled.append(f'"{chunk}"')

    if not compiled:
        raise InvalidQueryError("Search query contains no searchable words")

    return " AND ".join(compiled)


def _verse(row):
    return Verse(
        verse_id=row["verse_id"],
        book_id=row["book_id"],
        book=row["book"],
        usfm_code=row["usfm_code"],
        chapter=row["chapter"],
        verse=row["verse"],
        text=row["text"],
        translation=row["translation"],
    )


def _require_consistent_index(conn, translation_row):
    status = search_index_status(conn)
    if not status["fts_table"]:
        raise SearchIndexError(
            "Scripture search index is missing; run: "
            "python retrieval_cli.py index init"
        )
    if not status["counts_match"]:
        raise SearchIndexError(
            "Scripture search index row counts are stale; run: "
            "python retrieval_cli.py index rebuild"
        )
    scoped = next(
        (
            row
            for row in status["per_translation"]
            if row["abbreviation"] == translation_row.abbreviation
        ),
        None,
    )
    if scoped is None or scoped["content_rows"] != scoped["indexed_rows"]:
        raise SearchIndexError(
            f"Search index is not synchronized for "
            f"{translation_row.abbreviation}; run: "
            "python retrieval_cli.py index rebuild"
        )


def search(conn, query, limit=DEFAULT_LIMIT, translation="WEBP"):
    limit = _validate_limit(limit)
    translation_row = resolve_translation(conn, translation)
    match_expression = compile_fts_query(query)
    _require_consistent_index(conn, translation_row)

    rows = conn.execute(
        """
        SELECT
            v.id AS verse_id,
            b.id AS book_id,
            b.name AS book,
            b.usfm_code AS usfm_code,
            v.chapter AS chapter,
            v.verse AS verse,
            v.text AS text,
            t.abbreviation AS translation,
            bm25(verses_fts) AS rank
        FROM verses_fts
        JOIN verses AS v ON v.id = verses_fts.rowid
        JOIN books AS b ON b.id = v.book_id
        JOIN translations AS t ON t.id = v.translation_id
        WHERE verses_fts MATCH ?
          AND v.translation_id = ?
          AND v.text <> ''
        ORDER BY rank ASC, b.book_order ASC, v.chapter ASC, v.verse ASC
        LIMIT ?
        """,
        (match_expression, translation_row.id, limit),
    ).fetchall()

    return [
        SearchResult(verse=_verse(row), rank=float(row["rank"]))
        for row in rows
    ]
