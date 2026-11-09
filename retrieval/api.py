"""Public retrieval API.

These functions return structured dataclasses and never call a language
model, embedding service, or external source.
"""

from database import DB_PATH

from .errors import InvalidArgumentError
from .references import Reference, parse_reference
from .repository import connection, fetch_context, fetch_passage, resolve_translation
from .search import search


def _validate_window(value, name):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise InvalidArgumentError(f"{name} must be a non-negative integer")
    return value


def lookup_reference(reference, translation="WEBP", db_path=DB_PATH):
    """Return a single verse, same-chapter range, or whole chapter."""
    with connection(db_path) as conn:
        translation_row = resolve_translation(conn, translation)
        parsed = (
            reference
            if isinstance(reference, Reference)
            else parse_reference(reference, conn, translation=translation)
        )
        return fetch_passage(conn, parsed, translation_row)


def get_passage_context(
    reference, before=2, after=2, translation="WEBP", db_path=DB_PATH
):
    """Return matched verses plus same-chapter surrounding verses."""
    before = _validate_window(before, "before")
    after = _validate_window(after, "after")

    with connection(db_path) as conn:
        translation_row = resolve_translation(conn, translation)
        parsed = (
            reference
            if isinstance(reference, Reference)
            else parse_reference(reference, conn, translation=translation)
        )
        return fetch_context(
            conn, parsed, translation_row, before=before, after=after
        )


def search_scripture(query, limit=10, translation="WEBP", db_path=DB_PATH):
    """Full-text search scoped to one translation ID."""
    with connection(db_path) as conn:
        return search(conn, query, limit=limit, translation=translation)
