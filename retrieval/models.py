"""JSON-ready retrieval result models."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Translation:
    id: int
    name: str
    abbreviation: str

    def to_dict(self):
        return {
            "id": self.id,
            "name": self.name,
            "abbreviation": self.abbreviation,
        }


@dataclass(frozen=True)
class Verse:
    verse_id: int
    book_id: int
    book: str
    usfm_code: str
    chapter: int
    verse: int
    text: str
    translation: str

    @property
    def note_only(self):
        """True when the source verse marker contains only editorial notes."""
        return self.text == ""

    @property
    def reference(self):
        return f"{self.book} {self.chapter}:{self.verse}"

    def to_dict(self):
        return {
            "verse_id": self.verse_id,
            "book_id": self.book_id,
            "book": self.book,
            "usfm_code": self.usfm_code,
            "chapter": self.chapter,
            "verse": self.verse,
            "text": self.text,
            "translation": self.translation,
            "note_only": self.note_only,
            "reference": self.reference,
        }


@dataclass(frozen=True)
class Passage:
    reference: str
    translation: str
    verses: tuple

    @property
    def note_only_references(self):
        return tuple(v.reference for v in self.verses if v.note_only)

    def to_dict(self):
        return {
            "reference": self.reference,
            "translation": self.translation,
            "verses": [v.to_dict() for v in self.verses],
            "note_only_references": list(self.note_only_references),
        }


@dataclass(frozen=True)
class PassageContext:
    reference: str
    translation: str
    matched: tuple
    before: tuple
    after: tuple

    @property
    def verses(self):
        return self.before + self.matched + self.after

    def to_dict(self):
        return {
            "reference": self.reference,
            "translation": self.translation,
            "matched": [v.to_dict() for v in self.matched],
            "before": [v.to_dict() for v in self.before],
            "after": [v.to_dict() for v in self.after],
            "verses": [v.to_dict() for v in self.verses],
        }


@dataclass(frozen=True)
class SearchResult:
    verse: Verse
    rank: float

    @property
    def reference(self):
        return self.verse.reference

    def to_dict(self):
        return {**self.verse.to_dict(), "rank": self.rank}
