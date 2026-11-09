"""Typed retrieval errors.

Every invalid reference, missing verse, bad query, or index problem is
reported through one of these instead of returning a fabricated result.
"""


class RetrievalError(Exception):
    """Base class for all retrieval failures."""


class InvalidArgumentError(RetrievalError, ValueError):
    """A function argument is out of the supported range."""


class InvalidReferenceError(RetrievalError, ValueError):
    """A Scripture reference could not be parsed or resolved."""


class UnsupportedReferenceError(InvalidReferenceError):
    """A valid-looking reference form that v1 does not support."""


class UnknownBookError(InvalidReferenceError):
    def __init__(self, alias, suggestions=()):
        self.alias = alias
        self.suggestions = tuple(suggestions)
        message = f"Unknown book: {alias!r}"
        if self.suggestions:
            message += f". Did you mean: {', '.join(self.suggestions)}?"
        super().__init__(message)


class AmbiguousBookError(InvalidReferenceError):
    def __init__(self, alias, candidates):
        self.alias = alias
        self.candidates = tuple(candidates)
        super().__init__(
            f"Book abbreviation {alias!r} is ambiguous: "
            f"{', '.join(self.candidates)}"
        )


class ReferenceOutOfRangeError(InvalidReferenceError):
    def __init__(self, reference, reason):
        self.reference = reference
        self.reason = reason
        super().__init__(f"{reference}: {reason}")


class TranslationNotFoundError(RetrievalError):
    def __init__(self, abbreviation):
        self.abbreviation = abbreviation
        super().__init__(f"Translation not found: {abbreviation!r}")


class InvalidQueryError(RetrievalError, ValueError):
    """A search query is empty or has no searchable terms."""


class SearchIndexError(RetrievalError):
    """The FTS5 search index is missing or inconsistent."""
