"""SQLite access for deterministic Scripture retrieval.

Every query is parameterized. The connection is opened per public call;
callers may also pass an existing connection to the parser.
"""

import sqlite3
from contextlib import contextmanager

from database import DB_PATH

from .errors import (
    ReferenceOutOfRangeError,
    TranslationNotFoundError,
)
from .models import Passage, PassageContext, Translation, Verse

_VERSE_SELECT = """
    SELECT
        v.id AS verse_id,
        b.id AS book_id,
        b.name AS book,
        b.usfm_code AS usfm_code,
        v.chapter AS chapter,
        v.verse AS verse,
        v.text AS text,
        t.abbreviation AS translation
    FROM verses AS v
    JOIN books AS b ON b.id = v.book_id
    JOIN translations AS t ON t.id = v.translation_id
"""


def connect(db_path=DB_PATH):
    connection = sqlite3.connect(str(db_path))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


@contextmanager
def connection(db_path=DB_PATH):
    conn = connect(db_path)
    try:
        yield conn
    finally:
        conn.close()


def resolve_translation(conn, abbreviation):
    row = conn.execute(
        "SELECT id, name, abbreviation FROM translations"
        " WHERE abbreviation = ?",
        (abbreviation,),
    ).fetchone()
    if row is None:
        raise TranslationNotFoundError(abbreviation)
    return Translation(
        id=row["id"], name=row["name"], abbreviation=row["abbreviation"]
    )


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


def fetch_passage(conn, reference, translation):
    """Fetch the exact verses named by a parsed Reference."""
    if reference.is_chapter:
        rows = conn.execute(
            _VERSE_SELECT
            + """
            WHERE v.book_id = ?
              AND v.translation_id = ?
              AND v.chapter = ?
            ORDER BY v.verse
            """,
            (reference.book_id, translation.id, reference.chapter),
        ).fetchall()
        expected = None
    else:
        rows = conn.execute(
            _VERSE_SELECT
            + """
            WHERE v.book_id = ?
              AND v.translation_id = ?
              AND v.chapter = ?
              AND v.verse BETWEEN ? AND ?
            ORDER BY v.verse
            """,
            (
                reference.book_id,
                translation.id,
                reference.chapter,
                reference.start_verse,
                reference.end_verse,
            ),
        ).fetchall()
        expected = reference.end_verse - reference.start_verse + 1

    verses = tuple(_verse(row) for row in rows)

    if expected is not None and len(verses) != expected:
        raise ReferenceOutOfRangeError(
            reference.canonical,
            f"expected {expected} verses, found {len(verses)}",
        )
    if not verses:
        raise ReferenceOutOfRangeError(
            reference.canonical, "no verses found in this translation"
        )

    return Passage(
        reference=reference.canonical,
        translation=translation.abbreviation,
        verses=verses,
    )


def fetch_context(conn, reference, translation, before, after):
    """Fetch matched verses plus same-chapter surrounding verses."""
    matched = fetch_passage(conn, reference, translation)
    reference_verses = matched.verses

    before_rows = []
    after_rows = []

    if not reference.is_chapter:
        if before:
            rows = conn.execute(
                _VERSE_SELECT
                + """
                WHERE v.book_id = ?
                  AND v.translation_id = ?
                  AND v.chapter = ?
                  AND v.verse < ?
                ORDER BY v.verse DESC
                LIMIT ?
                """,
                (
                    reference.book_id,
                    translation.id,
                    reference.chapter,
                    reference.start_verse,
                    before,
                ),
            ).fetchall()
            before_rows = list(reversed(rows))

        if after:
            rows = conn.execute(
                _VERSE_SELECT
                + """
                WHERE v.book_id = ?
                  AND v.translation_id = ?
                  AND v.chapter = ?
                  AND v.verse > ?
                ORDER BY v.verse ASC
                LIMIT ?
                """,
                (
                    reference.book_id,
                    translation.id,
                    reference.chapter,
                    reference.end_verse,
                    after,
                ),
            ).fetchall()
            after_rows = rows

    return PassageContext(
        reference=reference.canonical,
        translation=translation.abbreviation,
        matched=reference_verses,
        before=tuple(_verse(row) for row in before_rows),
        after=tuple(_verse(row) for row in after_rows),
    )
