"""
Pipeline regression tests for the WEBP ingestion.

These tests parse the real source corpus (read-only), verify the audit
counts and known edge cases, and check that importing twice into a
throwaway database is idempotent.

Run directly (`python test_ingest_pipeline.py`) or with pytest.
"""

import sqlite3
import tempfile
from functools import lru_cache
from pathlib import Path

from database import create_database
from import_bible import discover_books
from ingest_webp import (
    EXPECTED_BOOKS,
    EXPECTED_CHAPTERS,
    EXPECTED_VERSES,
    count_source_markers,
    extract_book,
    run_import,
)

NOTE_ONLY_VERSES = {
    "LUK 17:36",
    "ACT 8:37",
    "ACT 15:34",
    "ACT 24:7",
    "ROM 16:25",
}


@lru_cache(maxsize=1)
def all_books():
    """Parse the entire corpus once; shared by the checks below."""
    books = {}
    for number, code, path in discover_books():
        extracted = extract_book(path)
        books[code] = extracted
    return books


def test_all_66_books_parse():
    books = all_books()
    assert len(books) == EXPECTED_BOOKS == 66
    print("66 books parse test passed!")


def test_totals_match_source_audit():
    books = all_books()
    total_verses = sum(len(b["verses"]) for b in books.values())
    total_chapters = sum(
        len({v["chapter"] for v in b["verses"]}) for b in books.values()
    )
    assert total_verses == EXPECTED_VERSES == 31103
    assert total_chapters == EXPECTED_CHAPTERS == 1189
    print("Audit totals test passed!")


def test_per_book_counts_match_source_markers():
    for number, code, path in discover_books():
        raw = path.read_text(encoding="utf-8")
        src_chapters, src_verses, bridges = count_source_markers(raw)
        assert not bridges, f"{code}: unexpected verse ranges"
        verses = all_books()[code]["verses"]
        assert len({v["chapter"] for v in verses}) == src_chapters, code
        assert len(verses) == src_verses, code
    print("Per-book marker counts test passed!")


def test_references_unique_and_ordered():
    for code, extracted in all_books().items():
        refs = [(v["chapter"], v["verse"]) for v in extracted["verses"]]
        assert refs == sorted(set(refs)), code
    print("Reference ordering test passed!")


def test_only_known_footnote_only_verses_are_empty():
    empty = {
        v["reference"]
        for extracted in all_books().values()
        for v in extracted["verses"]
        if v["text"] == ""
    }
    assert empty == NOTE_ONLY_VERSES, empty
    print("Empty verse inventory test passed!")


def test_psalm_selah_marker_preserved():
    """Regression: usfm-grammar used to fail on \\+w inside \\qs."""

    psalms = all_books()["PSA"]["verses"]
    by_ref = {v["reference"]: v["text"] for v in psalms}

    assert by_ref["PSA 3:2"].endswith("Selah.")
    assert by_ref["PSA 3:4"].endswith("Selah.")
    assert "+w" not in by_ref["PSA 3:2"]
    assert 'strong="' not in by_ref["PSA 3:2"]
    print("Selah regression test passed!")


def test_representative_passages_exact_text():
    """Spot checks across genres, compared to source-derived text."""

    expected = {
        ("GEN", 1, 1): "In the beginning, God created the heavens and the earth.",
        ("PSA", 23, 1): "The LORD is my shepherd; I shall lack nothing.",
        ("PSA", 3, 2): (
            "Many there are who say of my soul, \u201cThere is no help for "
            "him in God.\u201d Selah."
        ),
        ("MAT", 5, 3): (
            "\u201cBlessed are the poor in spirit, for theirs is the "
            "Kingdom of Heaven."
        ),
        ("JHN", 11, 35): "Jesus wept.",
        ("ROM", 8, 28): (
            "We know that all things work together for good for those who "
            "love God, for those who are called according to his purpose."
        ),
        ("REV", 1, 8): (
            "\u201cI am the Alpha and the Omega,\u201d says the Lord God, "
            "\u201cwho is and who was and who is to come, the Almighty.\u201d"
        ),
        ("HAB", 3, 3): (
            "God came from Teman, the Holy One from Mount Paran. Selah. "
            "His glory covered the heavens, and his praise filled the earth."
        ),
    }

    texts = {
        code: {v["reference"]: v["text"] for v in extracted["verses"]}
        for code, extracted in all_books().items()
    }
    for (code, chapter, verse), want in expected.items():
        got = texts[code][f"{code} {chapter}:{verse}"]
        assert got == want, f"{code} {chapter}:{verse}: {got!r}"

    print("Representative passages test passed!")


def test_editorial_content_excluded():
    """Headings and footnote bodies must not appear in verse text."""

    matthew = {v["reference"]: v["text"]
               for v in all_books()["MAT"]["verses"]}
    assert matthew["MAT 1:1"] == (
        "The book of the genealogy of Jesus Christ, the son of David, "
        "the son of Abraham."
    )
    forbidden = ("\\f", "\\x", "Textus Receptus", "Some Greek manuscripts")
    for reference, text in matthew.items():
        for token in forbidden:
            assert token not in text, f"{reference}: leaked {token!r}"

    psalms = {v["reference"]: v["text"]
              for v in all_books()["PSA"]["verses"]}
    # Psalm 119 acrostic letters (BETH, GIMEL, ...) are headings
    assert not psalms["PSA 119:8"].endswith("BETH")
    print("Editorial exclusion test passed!")


def test_import_is_idempotent():
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "test.db"
        create_database(db_path)

        conn = sqlite3.connect(db_path)

        def totals():
            verses = conn.execute("SELECT COUNT(*) FROM verses").fetchone()[0]
            chapters = conn.execute(
                "SELECT COALESCE(SUM(chapters), 0) FROM ("
                "  SELECT COUNT(DISTINCT chapter) AS chapters"
                "  FROM verses GROUP BY book_id)"
            ).fetchone()[0]
            return verses, chapters

        first = run_import(conn, verbose=False)
        counts_one = totals()

        second = run_import(conn, verbose=False)
        counts_two = totals()
        conn.close()

        assert counts_one == (EXPECTED_VERSES, EXPECTED_CHAPTERS), counts_one
        assert counts_one == counts_two
        assert first["book_counts"] == second["book_counts"]
        assert first["verses"] == second["verses"] == EXPECTED_VERSES
        assert first["chapters"] == second["chapters"] == EXPECTED_CHAPTERS

    print("Idempotent import test passed!")


if __name__ == "__main__":
    test_all_66_books_parse()
    test_totals_match_source_audit()
    test_per_book_counts_match_source_markers()
    test_references_unique_and_ordered()
    test_only_known_footnote_only_verses_are_empty()
    test_psalm_selah_marker_preserved()
    test_representative_passages_exact_text()
    test_editorial_content_excluded()
    test_import_is_idempotent()
    print("\nAll pipeline tests passed!")
