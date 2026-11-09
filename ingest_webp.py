"""
Import the 66 WEBP books into the Discern SQLite database.

Usage:
    .venv\\Scripts\\python.exe ingest_webp.py            # full import
    .venv\\Scripts\\python.exe ingest_webp.py --dry-run  # parse+validate, no writes

Behavior:
- Parses every discovered WEBP USFM file through the compatibility layer
  (usfm_compat.normalize_for_parser) and the USJ verse extractor
  (usj_transformer.collect_verses).
- The books table is upserted from the file metadata (usfm_code is the
  natural key); the WEBP translation row is ensured but never overwritten
  if it already exists.
- Verses are replaced per translation in a SINGLE transaction
  (DELETE + INSERT for all 66 books), committed only when every book
  parses, every count matches the source markers, and every reference
  set is ordered and unique. A failed book aborts the whole import with
  the previous data untouched, so the import is idempotent and rerunnable.
- Verse text is never silently dropped: unsupported structures raise,
  and footnote-only verse markers are kept as empty text and reported.
"""

import argparse
import re
import sqlite3
import sys

from database import DB_PATH, create_database
from import_bible import discover_books, inspect_book_metadata, normalize_book
from usfm_compat import normalize_for_parser
from usfm_grammar import USFMParser
from usj_transformer import collect_verses

TRANSLATION_NAME = "World English Bible Protestant Edition"
TRANSLATION_ABBREV = "WEBP"
EXPECTED_BOOKS = 66
EXPECTED_CHAPTERS = 1_189
EXPECTED_VERSES = 31_103


def count_source_markers(usfm_text):
    chapters = re.findall(r"(?m)^\\c\s+(\d+)", usfm_text)
    verses = re.findall(r"(?m)^\\v\s+(\d+(?:-\d+)?)", usfm_text)
    return len(chapters), len(verses), [c for c in verses if "-" in c]


def extract_book(path):
    """Parse one book and return validated verses plus audit details."""
    raw = path.read_text(encoding="utf-8")
    src_chapters, src_verses, bridges = count_source_markers(raw)

    if bridges:
        raise ValueError(f"{path.name}: unsupported verse ranges {bridges[:3]}")

    normalized, changes = normalize_for_parser(raw)

    parser = USFMParser(usfm_string=normalized)
    if parser.errors:
        raise ValueError(f"{path.name}: parser errors {parser.errors[:3]}")

    usj = parser.to_usj()
    verses = collect_verses(usj)

    chapters = {v["chapter"] for v in verses}
    references = [(v["chapter"], v["verse"]) for v in verses]

    if len(chapters) != src_chapters:
        raise ValueError(
            f"{path.name}: chapter count {len(chapters)} != source {src_chapters}"
        )
    if len(verses) != src_verses:
        raise ValueError(
            f"{path.name}: verse count {len(verses)} != source {src_verses}"
        )
    if references != sorted(set(references)):
        raise ValueError(f"{path.name}: references not unique and ordered")

    return {
        "changes": changes,
        "verses": verses,
        "note_only": [v["reference"] for v in verses if v["note_only"]],
    }


def ensure_translation(conn):
    row = conn.execute(
        "SELECT id FROM translations WHERE abbreviation = ?",
        (TRANSLATION_ABBREV,),
    ).fetchone()
    if row:
        return row[0]

    cursor = conn.execute(
        "INSERT INTO translations (name, abbreviation) VALUES (?, ?)",
        (TRANSLATION_NAME, TRANSLATION_ABBREV),
    )
    return cursor.lastrowid


def upsert_books(conn, verbose=True):
    """Yield (code, path, book_id) for the 66 biblical books."""
    books = discover_books()
    assert len(books) == EXPECTED_BOOKS, (
        f"Expected {EXPECTED_BOOKS} books, discovered {len(books)}"
    )

    for file_number, code, path in books:
        metadata = inspect_book_metadata(path)
        assert metadata["id"] == code, (
            f"{path.name}: file code {code} != \\id {metadata['id']}"
        )
        book = normalize_book(file_number, metadata)
        testament = "Old" if book["testament"] == "OT" else "New"

        row = conn.execute(
            "SELECT id FROM books WHERE usfm_code = ?", (code,)
        ).fetchone()
        if row is None:
            cursor = conn.execute(
                "INSERT INTO books (name, testament, usfm_code, book_order)"
                " VALUES (?, ?, ?, ?)",
                (book["name"], testament, code, book["order"]),
            )
            book_id = cursor.lastrowid
        else:
            conn.execute(
                "UPDATE books SET name = ?, testament = ?, book_order = ?"
                " WHERE usfm_code = ?",
                (book["name"], testament, book["order"], code),
            )
            book_id = row[0]
        yield code, path, book_id

    total = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
    assert total == EXPECTED_BOOKS, (
        f"Expected {EXPECTED_BOOKS} books in database, found {total}"
    )


def run_import(conn, dry_run=False, verbose=True):
    """Import all books inside one transaction.

    Returns a summary dict. Raises on any validation failure after
    rolling back, so the database is left untouched on failure.
    """
    changes_report = []
    note_only_report = []
    book_counts = {}
    chapter_total = 0
    change_counts = {}

    conn.execute("BEGIN")
    conn.execute("PRAGMA foreign_keys = ON")
    translation_id = ensure_translation(conn)

    for code, path, book_id in upsert_books(conn):
        extracted = extract_book(path)
        verses = extracted["verses"]
        book_counts[code] = len(verses)
        chapter_total += len({v["chapter"] for v in verses})

        if extracted["note_only"]:
            note_only_report.append((code, extracted["note_only"]))
        for change_name, detail in extracted["changes"]:
            if change_name == "no_op":
                continue
            change_counts[(code, change_name)] = (
                change_counts.get((code, change_name), 0) + 1
            )
            changes_report.append((code, change_name, detail))

        if dry_run:
            continue

        conn.execute(
            "DELETE FROM verses WHERE translation_id = ? AND book_id = ?",
            (translation_id, book_id),
        )
        conn.executemany(
            "INSERT INTO verses"
            " (book_id, translation_id, chapter, verse, text)"
            " VALUES (?, ?, ?, ?, ?)",
            [
                (book_id, translation_id, v["chapter"], v["verse"], v["text"])
                for v in verses
            ],
        )
        if verbose:
            print(f"{code}: {len(verses)} verses "
                  f"({verses[0]['reference']}..{verses[-1]['reference']})")

    summary = {
        "books": len(book_counts),
        "verses": sum(book_counts.values()),
        "chapters": chapter_total,
        "translation_id": translation_id,
        "changes": changes_report,
        "change_counts": change_counts,
        "note_only": note_only_report,
        "book_counts": book_counts,
    }

    if not dry_run:
        row = conn.execute(
            "SELECT COUNT(*) FROM verses WHERE translation_id = ?",
            (translation_id,),
        ).fetchone()
        chapter_total = conn.execute(
            "SELECT COALESCE(SUM(chapters), 0) FROM ("
            "  SELECT COUNT(DISTINCT chapter) AS chapters"
            "  FROM verses WHERE translation_id = ? GROUP BY book_id"
            ")",
            (translation_id,),
        ).fetchone()[0]
        summary["verses"] = row[0]
        summary["chapters"] = chapter_total
        conn.execute("COMMIT")
    else:
        conn.execute("ROLLBACK")

    return summary


def main():
    config = argparse.ArgumentParser(description="Import WEBP into SQLite")
    config.add_argument("--dry-run", action="store_true",
                        help="parse and validate without writing verses")
    args = config.parse_args()

    print(f"=== Discern WEBP {'DRY RUN' if args.dry_run else 'IMPORT'} ===")
    create_database()
    conn = sqlite3.connect(DB_PATH)
    try:
        summary = run_import(conn, dry_run=args.dry_run)
    except Exception:
        if conn.in_transaction:
            conn.rollback()
        raise
    finally:
        conn.close()

    if args.dry_run:
        print(f"\nDry run: parsed {summary['books']} books, "
              f"{summary['chapters']} chapters, "
              f"{summary['verses']} verses. Nothing written.")
    else:
        print(f"\nCommitted {summary['books']} books, "
              f"{summary['chapters']} chapters, {summary['verses']} verses.")

    if summary["changes"]:
        print("\nNormalization applied:")
        for (code, change), count in sorted(summary["change_counts"].items()):
            print(f"  {code}: {change} — {count} block(s)")
    else:
        print("\nNormalization applied: none")

    if summary["note_only"]:
        print("\nFootnote-only verse markers (kept as empty text):")
        for code, refs in summary["note_only"]:
            print(f"  {code}: {refs}")


if __name__ == "__main__":
    main()
