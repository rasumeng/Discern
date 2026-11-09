"""Deterministic, offline Scripture retrieval for Discern."""

from .api import get_passage_context, lookup_reference, search_scripture
from .errors import (
    AmbiguousBookError,
    InvalidArgumentError,
    InvalidQueryError,
    InvalidReferenceError,
    ReferenceOutOfRangeError,
    RetrievalError,
    SearchIndexError,
    TranslationNotFoundError,
    UnknownBookError,
    UnsupportedReferenceError,
)
from .models import (
    Passage,
    PassageContext,
    SearchResult,
    Translation,
    Verse,
)
from .references import Reference, parse_reference

__all__ = [
    "AmbiguousBookError",
    "InvalidArgumentError",
    "InvalidQueryError",
    "InvalidReferenceError",
    "Passage",
    "PassageContext",
    "Reference",
    "ReferenceOutOfRangeError",
    "RetrievalError",
    "SearchIndexError",
    "SearchResult",
    "Translation",
    "TranslationNotFoundError",
    "UnknownBookError",
    "UnsupportedReferenceError",
    "Verse",
    "get_passage_context",
    "lookup_reference",
    "parse_reference",
    "search_scripture",
]
