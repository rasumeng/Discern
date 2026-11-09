"""Scripture reference parsing and book-name resolution.

The alias map is intentionally explicit: a short form either resolves to
exactly one book or is listed as ambiguous and rejected. Nothing is
guessed from the text.
"""

import difflib
import re
from dataclasses import dataclass

from .errors import (
    AmbiguousBookError,
    InvalidReferenceError,
    ReferenceOutOfRangeError,
    UnknownBookError,
    UnsupportedReferenceError,
)
from .repository import resolve_translation

# Common English/USFM abbreviations keyed by canonical USFM book code.
# Canonical DB names and USFM codes are added automatically at parse time.
BOOK_ALIASES = {
    "GEN": ("gen", "ge", "gn"),
    "EXO": ("exo", "ex", "exod"),
    "LEV": ("lev", "lv"),
    "NUM": ("num", "nm", "nu"),
    "DEU": ("deu", "dt", "deut"),
    "JOS": ("jos", "josh"),
    "JDG": ("jdg", "judg", "jdgs"),
    "RUT": ("rut", "ru"),
    "1SA": ("1sa", "1sam", "1sm", "first samuel", "i samuel"),
    "2SA": ("2sa", "2sam", "2sm", "second samuel", "ii samuel"),
    "1KI": ("1ki", "1kg", "1kgs", "first kings", "i kings"),
    "2KI": ("2ki", "2kg", "2kgs", "second kings", "ii kings"),
    "1CH": ("1ch", "1chr", "first chronicles", "i chronicles"),
    "2CH": ("2ch", "2chr", "second chronicles", "ii chronicles"),
    "EZR": ("ezr",),
    "NEH": ("neh",),
    "EST": ("est",),
    "JOB": ("jb",),
    "PSA": ("psalm", "psalms", "psa", "ps", "pss"),
    "PRO": ("pro", "prov", "prv", "pr"),
    "ECC": ("ecc", "eccl", "ec"),
    "SNG": (
        "sng",
        "sos",
        "song",
        "song of songs",
        "song of solomon",
        "canticles",
    ),
    "ISA": ("isa", "is"),
    "JER": ("jer", "je"),
    "LAM": ("lam", "la"),
    "EZK": ("ezk", "eze", "ezek"),
    "DAN": ("dan", "dn"),
    "HOS": ("hos", "ho"),
    "JOL": ("jol", "jl"),
    "AMO": ("amo", "am"),
    "OBA": ("oba", "ob"),
    "JON": ("jon", "jnh"),
    "MIC": ("mic", "mi"),
    "NAM": ("nam", "nah", "na"),
    "HAB": ("hab",),
    "ZEP": ("zep", "zeph", "zp"),
    "HAG": ("hag",),
    "ZEC": ("zec", "zech", "zc"),
    "MAL": ("mal", "ml"),
    "MAT": ("matt", "mat", "mt"),
    "MRK": ("mrk", "mk", "mr", "mark"),
    "LUK": ("luk", "lk", "lu"),
    "JHN": ("jhn", "jn", "joh"),
    "ACT": ("act", "ac"),
    "ROM": ("rom", "ro", "rm"),
    "1CO": (
        "1co",
        "1cor",
        "1corinthians",
        "first corinthians",
        "i corinthians",
    ),
    "2CO": (
        "2co",
        "2cor",
        "2corinthians",
        "second corinthians",
        "ii corinthians",
    ),
    "GAL": ("gal", "ga"),
    "EPH": ("eph", "ep"),
    "PHP": ("php", "phil", "pp"),
    "COL": ("col", "co"),
    "1TH": (
        "1th",
        "1thess",
        "1thes",
        "first thessalonians",
        "i thessalonians",
    ),
    "2TH": (
        "2th",
        "2thess",
        "2thes",
        "second thessalonians",
        "ii thessalonians",
    ),
    "1TI": ("1ti", "1tim", "first timothy", "i timothy"),
    "2TI": ("2ti", "2tim", "second timothy", "ii timothy"),
    "TIT": ("tit", "ti"),
    "PHM": ("phm", "phlm", "pm"),
    "HEB": ("heb",),
    "JAS": ("jas", "jm"),
    "1PE": ("1pe", "1pet", "1pt", "first peter", "i peter"),
    "2PE": ("2pe", "2pet", "2pt", "second peter", "ii peter"),
    "1JN": ("1jn", "1jo", "1jhn", "first john", "i john"),
    "2JN": ("2jn", "2jo", "2jhn", "second john", "ii john"),
    "3JN": ("3jn", "3jo", "3jhn", "third john", "iii john"),
    "JUD": ("jud", "jude"),
    "REV": ("rev", "re", "apocalypse"),
}

# Forms that genuinely point at more than one book. They are rejected
# rather than resolved by preference.
AMBIGUOUS_ALIASES = {
    "j": (
        "JOB",
        "JOL",
        "JON",
        "JHN",
        "JOS",
        "JDG",
        "JER",
        "JAS",
        "JUD",
    ),
    "jo": ("JOB", "JOL", "JON", "JHN", "JOS"),
    "ju": ("JDG", "JUD"),
    "ph": ("PHP", "PHM"),
    "ez": ("EZR", "EZK"),
    "ha": ("HAB", "HAG"),
}

_DASHES = dict.fromkeys(
    map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe58\ufe63\uff0d"),
    "-",
)

_REFERENCE_RE = re.compile(
    r"""
    ^
    (?P<book>.*?)
    \s*
    (?P<chapter>\d+)
    (?:
        \s*:\s*
        (?P<verse>\d+)
        (?:\s*-\s*(?P<end>\d+))?
    )?
    $
    """,
    re.VERBOSE,
)


@dataclass(frozen=True)
class Reference:
    input: str
    book_id: int
    book: str
    usfm_code: str
    chapter: int
    start_verse: int | None
    end_verse: int | None

    @property
    def is_chapter(self):
        return self.start_verse is None

    @property
    def canonical(self):
        if self.is_chapter:
            return f"{self.book} {self.chapter}"
        if self.end_verse == self.start_verse:
            return f"{self.book} {self.chapter}:{self.start_verse}"
        return (
            f"{self.book} {self.chapter}:"
            f"{self.start_verse}-{self.end_verse}"
        )


def _normalize_reference_text(value):
    return re.sub(r"\s+", " ", value.translate(_DASHES)).strip()


def _normalize_book_key(value):
    text = str(value).casefold().strip()
    text = text.replace("\u2019", "'").replace("\u2018", "'")
    text = text.replace(".", "")
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r"^(first|1st)(?=[a-z])", "1 ", text)
    text = re.sub(r"^(second|2nd)(?=[a-z])", "2 ", text)
    text = re.sub(r"^(third|3rd)(?=[a-z])", "3 ", text)
    text = re.sub(r"^(first|1st)\s+", "1 ", text)
    text = re.sub(r"^(second|2nd)\s+", "2 ", text)
    text = re.sub(r"^(third|3rd)\s+", "3 ", text)
    text = re.sub(r"^(i{1,3})\s+", lambda m: f"{len(m.group(1))} ", text)
    return text.replace(" ", "")


def _build_book_tables(rows):
    alias_index = {}
    names = {}
    for row in rows:
        code = row["usfm_code"]
        name = row["name"]
        names[code] = name
        aliases = {name, code, *BOOK_ALIASES.get(code, ())}
        for alias in aliases:
            key = _normalize_book_key(alias)
            if not key:
                continue
            if key in AMBIGUOUS_ALIASES:
                raise RuntimeError(
                    f"Book alias {alias!r} collides with ambiguous aliases"
                )
            existing = alias_index.get(key)
            if existing is not None and existing != code:
                raise RuntimeError(
                    f"Book alias {alias!r} maps to both "
                    f"{existing} and {code}"
                )
            alias_index[key] = code
    return alias_index, names


def _suggest(book_key, alias_index, names, limit=3):
    matches = difflib.get_close_matches(
        book_key, list(alias_index), n=limit, cutoff=0.6
    )
    suggestions = []
    for match in matches:
        name = names.get(alias_index[match], alias_index[match])
        if name not in suggestions:
            suggestions.append(name)
    return suggestions


def parse_reference(reference, conn, translation="WEBP"):
    """Parse and validate a reference against the database.

    Returns a Reference. Raises an InvalidReferenceError subclass for
    unsupported forms, unknown or ambiguous books, and out-of-range
    chapters/verses. Cross-chapter ranges and reference lists are
    explicitly rejected in v1.
    """
    if not isinstance(reference, str):
        raise InvalidReferenceError(
            f"Reference must be a string, got {type(reference).__name__}"
        )

    text = _normalize_reference_text(reference)
    if not text:
        raise InvalidReferenceError("Reference is empty")

    if "," in text or ";" in text:
        raise UnsupportedReferenceError(
            f"{reference!r}: reference lists are not supported in v1"
        )
    if text.count(":") > 1:
        raise UnsupportedReferenceError(
            f"{reference!r}: cross-chapter ranges are not supported in v1"
        )

    match = _REFERENCE_RE.fullmatch(text)
    if match is None:
        raise InvalidReferenceError(
            f"Could not parse reference: {reference!r}"
        )

    book_part = (match["book"] or "").strip()
    if not book_part:
        raise UnknownBookError("<empty>")

    rows = conn.execute(
        "SELECT id, name, usfm_code FROM books ORDER BY book_order"
    ).fetchall()
    alias_index, names = _build_book_tables(rows)
    book_key = _normalize_book_key(book_part)

    if book_key in AMBIGUOUS_ALIASES:
        candidates = [
            names.get(code, code) for code in AMBIGUOUS_ALIASES[book_key]
        ]
        raise AmbiguousBookError(book_part, candidates)

    code = alias_index.get(book_key)
    if code is None:
        raise UnknownBookError(
            book_part, _suggest(book_key, alias_index, names)
        )

    book_row = next(
        (row for row in rows if row["usfm_code"] == code), None
    )
    if book_row is None:
        raise UnknownBookError(book_part)

    translation_row = resolve_translation(conn, translation)
    stats = conn.execute(
        "SELECT COUNT(DISTINCT chapter) AS chapter_count,"
        "       MAX(chapter) AS max_chapter"
        " FROM verses"
        " WHERE book_id = ? AND translation_id = ?",
        (book_row["id"], translation_row.id),
    ).fetchone()

    if stats["max_chapter"] is None:
        raise ReferenceOutOfRangeError(
            reference,
            f"no {translation_row.abbreviation} verses for {book_row['name']}",
        )

    number = int(match["chapter"])
    if number < 1:
        raise ReferenceOutOfRangeError(
            reference, "chapter and verse numbers start at 1"
        )

    has_colon = ":" in text
    chapter = number
    start_verse = None
    end_verse = None

    if not has_colon and stats["chapter_count"] == 1:
        chapter = 1
        if number == 1:
            start_verse = None
            end_verse = None
        else:
            start_verse = number
            end_verse = number
    else:
        if number > stats["max_chapter"]:
            raise ReferenceOutOfRangeError(
                reference,
                f"{book_row['name']} has chapters 1-{stats['max_chapter']}",
            )
        chapter = number
        if has_colon:
            start_verse = int(match["verse"])
            end_verse = (
                int(match["end"])
                if match["end"] is not None
                else start_verse
            )

    if start_verse is not None:
        max_verse = conn.execute(
            "SELECT MAX(verse) FROM verses"
            " WHERE book_id = ? AND translation_id = ? AND chapter = ?",
            (book_row["id"], translation_row.id, chapter),
        ).fetchone()[0]

        if max_verse is None:
            raise ReferenceOutOfRangeError(
                reference, f"chapter {chapter} does not exist"
            )
        if start_verse < 1 or end_verse < 1:
            raise ReferenceOutOfRangeError(
                reference, "verse numbers start at 1"
            )
        if end_verse < start_verse:
            raise ReferenceOutOfRangeError(
                reference,
                f"range end {end_verse} is before start {start_verse}",
            )
        if start_verse > max_verse or end_verse > max_verse:
            raise ReferenceOutOfRangeError(
                reference,
                f"{book_row['name']} {chapter} has verses 1-{max_verse}",
            )

    return Reference(
        input=reference.strip(),
        book_id=book_row["id"],
        book=book_row["name"],
        usfm_code=book_row["usfm_code"],
        chapter=chapter,
        start_verse=start_verse,
        end_verse=end_verse,
    )
