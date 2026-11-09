"""
Independent validation of the WEBP ingest in SQLite.

This script does NOT use usfm_grammar or the verse transformer. It
re-derives every verse's text from the raw USFM with plain regex line
processing and compares it to the database, on top of count, order,
and emptiness checks. A mismatch means the import lost or changed
Scripture in some way the count checks cannot see.

Usage:
    .venv\\Scripts\\python.exe validate_ingest.py
"""

import re
import sqlite3
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

from database import DB_PATH
from import_bible import discover_books
from ingest_webp import (
    EXPECTED_BOOKS,
    EXPECTED_CHAPTERS,
    EXPECTED_VERSES,
    count_source_markers,
    TRANSLATION_ABBREV,
)

# Lines that are editorial structure and must not contribute to verse
# text in the naive pass. Footnotes are stripped inline by regex.
_HEADING_LINE = re.compile(
    r"^\s*\\(?:"
    r"s[0-9x]?\b|sx\b|ms[0-9]?\b|mt[0-9]?\b|cl\b|sp\b|h\b|toc[0-9]\b|"
    r"ide\b|imt[0-9]?\b|rem\b|b\b|d\b|q2?\s*$)"
)
_INLINE_NOTE = re.compile(r"\\[fx]\s.*?\\[fx]\*", re.S)
_ATTRIBUTE = re.compile(r'\|strong="[^"]*"')
_CLOSING_MARKER = re.compile(r"\\\+?[a-zA-Z0-9\-]+\*")
_OPENING_MARKER = re.compile(r"\\\+?[a-zA-Z0-9\-]+\s*")


def _clean_inline(body):
    body = _INLINE_NOTE.sub(" ", body)
    body = _ATTRIBUTE.sub("", body)
    body = _CLOSING_MARKER.sub("", body)
    body = _OPENING_MARKER.sub("", body)
    body = body.replace("\\", "")
    # ASCII spaces left by footnote removal before punctuation are noise;
    # NBSP (\xa0) is deliberate source spacing and becomes a plain space.
    body = re.sub(r"[ \t]+([,.;:!?\)\]”’»])", r"\1", body)
    body = body.replace("\xa0", " ")
    body = " ".join(body.split())
    return body


def naive_book_verses(usfm_text):
    """{(chapter, verse): cleaned text} derived without usfm-grammar."""
    result = {}
    current_chapter = None
    # try targets: '\\v N' lines; continuation text folded into verse `N`
    verse = None
    for line in usfm_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        chapter_match = re.match(r"^\\c\s+(\d+)\s*$", stripped)
        if chapter_match:
            current_chapter = int(chapter_match.group(1))
            verse = None
            continue
        if _HEADING_LINE.match(stripped):
            continue
        verse_match = re.match(r"^\\v\s+(\d+(?:-\d+)?)\b(.*)$", stripped)
        if verse_match:
            number = verse_match.group(1)
            if "-" in number:
                raise ValueError(f"bridge verses unsupported: {number}")
            body = verse_match.group(2)
            verse = (current_chapter, int(number))
            result[verse] = _clean_inline(body)
            continue
        if verse is not None:
            result[verse] = " ".join([result[verse],
                                     _clean_inline(stripped)]).strip()
    return result


def main():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    translation = conn.execute(
        "SELECT id FROM translations WHERE abbreviation = ?",
        (TRANSLATION_ABBREV,),
    ).fetchone()
    if translation is None:
        sys.exit(f"No translation {TRANSLATION_ABBREV} in database")
    translation_id = translation[0]

    failures = []
    total_chapters = 0
    total_verses = 0
    total_books = 0
    text_mismatches = 0

    for file_number, code, path in discover_books():
        total_books += 1
        raw = path.read_text(encoding="utf-8")
        src_ch, src_v, bridges = count_source_markers(raw)

        book_id = conn.execute(
            "SELECT id FROM books WHERE usfm_code = ?", (code,)
        ).fetchone()
        if book_id is None:
            failures.append(f"{code}: missing book row")
            continue
        book_id = book_id[0]

        db_rows = conn.execute(
            "SELECT chapter, verse, text FROM verses"
            " WHERE translation_id = ? AND book_id = ?"
            " ORDER BY chapter, verse",
            (translation_id, book_id),
        ).fetchall()

        db_count = len(db_rows)
        db_chapters = len({r["chapter"] for r in db_rows}) if db_rows else 0
        total_chapters += db_chapters
        total_verses += db_count

        if src_ch != db_chapters or src_v != db_count:
            failures.append(
                f"{code}: source {src_ch}ch/{src_v}v"
                f" vs db {db_chapters}ch/{db_count}v")
        if bridges:
            failures.append(f"{code}: unsupported bridge verses in source")
        references = [(r["chapter"], r["verse"]) for r in db_rows]
        if references != sorted(set(references)):
            failures.append(f"{code}: db references not unique/ordered")

        naive = naive_book_verses(raw)
        naive_keys = [k for k in naive if naive[k] != ""]
        db_keys = [(r["chapter"], r["verse"]) for r in db_rows]

        for row in db_rows:
            key = (row["chapter"], row["verse"])
            expected = naive.get(key, "")
            got = " ".join((row["text"] or "").split())
            if got != expected:
                text_mismatches += 1
                if text_mismatches <= 10:
                    failures.append(
                        f"{code} {key}: text differs\n"
                        f"    naive: {expected[:120]!r}\n"
                        f"       db: {got[:120]!r}"
                    )

        # naive text found where DB has nothing at all
        ghost_keys = [k for k in naive_keys if k not in db_keys]
        if ghost_keys:
            failures.append(f"{code}: verses in source missing from DB: "
                            f"{ghost_keys[:5]}")

        empties = [
            f"{code} {row['chapter']}:{row['verse']}"
            for row in db_rows if row["text"] == ""
        ]
        status = "OK"
        if empties:
            status = f"OK (footnote-only: {', '.join(empties)})"
        print(f"{code:>4}: {db_chapters:>3} ch, {db_count:>5} v  [{status}]")

    conn.close()

    print("\n=== SUMMARY ===")
    print(f"books:    {total_books} / {EXPECTED_BOOKS}")
    print(f"chapters: {total_chapters} / {EXPECTED_CHAPTERS}")
    print(f"verses:   {total_verses} / {EXPECTED_VERSES}")
    print(f"text mismatches vs naive extraction: {text_mismatches}")
    if failures:
        print("\nFAILURES:")
        for failure in failures[:30]:
            print(" ", failure)
        sys.exit(1)
    print("\nAll validation checks passed.")


if __name__ == "__main__":
    main()
