"""Scripture reference parser tests.

Run directly: .venv\\Scripts\\python.exe test_reference_parser.py
"""

import sqlite3

from retrieval.errors import (
    AmbiguousBookError,
    InvalidReferenceError,
    ReferenceOutOfRangeError,
    UnknownBookError,
    UnsupportedReferenceError,
)
from retrieval.references import parse_reference
from test_support import open_db, shared_db


def _parse(reference, translation="WEBP"):
    connection = open_db(shared_db())
    try:
        return parse_reference(reference, connection, translation=translation)
    finally:
        connection.close()


def check_reference(reference, code, chapter, start, end, canonical):
    parsed = _parse(reference)
    assert parsed.usfm_code == code, (reference, parsed)
    assert parsed.chapter == chapter, (reference, parsed)
    assert parsed.start_verse == start, (reference, parsed)
    assert parsed.end_verse == end, (reference, parsed)
    assert parsed.canonical == canonical, (reference, parsed.canonical)


def test_single_verse():
    check_reference("John 3:16", "JHN", 3, 16, 16, "John 3:16")


def test_verse_range():
    check_reference("John 3:16-18", "JHN", 3, 16, 18, "John 3:16-18")


def test_whole_chapter():
    check_reference("Psalm 23", "PSA", 23, None, None, "Psalms 23")


def test_numbered_book():
    check_reference(
        "1 Corinthians 13:4-7", "1CO", 13, 4, 7, "1 Corinthians 13:4-7"
    )


def test_common_abbreviations():
    cases = {
        "Gen 1:1": ("GEN", 1, 1, 1, "Genesis 1:1"),
        "Matt 5:3": ("MAT", 5, 3, 3, "Matthew 5:3"),
        "Rom 8:28": ("ROM", 8, 28, 28, "Romans 8:28"),
        "Rev 1:8": ("REV", 1, 8, 8, "Revelation 1:8"),
        "Ps. 23": ("PSA", 23, None, None, "Psalms 23"),
        "JHN 3:16": ("JHN", 3, 16, 16, "John 3:16"),
        "1CO 13:4": ("1CO", 13, 4, 4, "1 Corinthians 13:4"),
    }
    for reference, (code, chapter, start, end, canonical) in cases.items():
        check_reference(reference, code, chapter, start, end, canonical)


def test_case_insensitive_and_whitespace():
    check_reference("  jOhN\t3 : 16 - 18 ", "JHN", 3, 16, 18, "John 3:16-18")
    check_reference("1   cor   13 : 4", "1CO", 13, 4, 4, "1 Corinthians 13:4")


def test_dash_variants():
    for dash in ("-", "\u2013", "\u2014", "\u2212", "\u2012"):
        parsed = _parse(f"John 3:16{dash}18")
        assert (parsed.start_verse, parsed.end_verse) == (16, 18), dash


def test_roman_and_ordinal_numbered_books():
    for reference in (
        "I Corinthians 13:4",
        "First Corinthians 13:4",
        "1st Corinthians 13:4",
    ):
        parsed = _parse(reference)
        assert parsed.usfm_code == "1CO", (reference, parsed)
        assert parsed.canonical == "1 Corinthians 13:4", (reference, parsed)


def test_one_chapter_books():
    jude_verse = _parse("Jude 4")
    assert (jude_verse.chapter, jude_verse.start_verse) == (1, 4)
    assert jude_verse.canonical == "Jude 1:4"

    jude_chapter = _parse("Jude 1")
    assert (jude_chapter.chapter, jude_chapter.start_verse) == (1, None)
    assert jude_chapter.canonical == "Jude 1"

    obadiah = _parse("Obadiah 3")
    assert (obadiah.chapter, obadiah.start_verse) == (1, 3)

    philemon = _parse("Philemon 7")
    assert (philemon.chapter, philemon.start_verse) == (1, 7)


def test_unknown_book():
    for reference in ("Hezekiah 3:1", "NotABook 1:1", "3:16"):
        try:
            _parse(reference)
        except UnknownBookError:
            pass
        else:
            raise AssertionError(f"expected UnknownBookError for {reference!r}")


def test_ambiguous_book():
    for reference in ("Jo 1:1", "Ph 1:1", "J 1:1"):
        try:
            _parse(reference)
        except AmbiguousBookError as error:
            assert error.candidates, reference
        else:
            raise AssertionError(f"expected AmbiguousBookError for {reference!r}")


def test_out_of_range():
    for reference in ("John 25:1", "John 3:99", "John 0:1", "John 3:0"):
        try:
            _parse(reference)
        except ReferenceOutOfRangeError:
            pass
        else:
            raise AssertionError(
                f"expected ReferenceOutOfRangeError for {reference!r}"
            )


def test_reversed_range():
    try:
        _parse("John 3:18-16")
    except ReferenceOutOfRangeError:
        pass
    else:
        raise AssertionError("expected reversed range to be rejected")


def test_cross_chapter_range_rejected():
    for reference in ("John 3:16-4:2", "John 3:16-18:20"):
        try:
            _parse(reference)
        except UnsupportedReferenceError:
            pass
        else:
            raise AssertionError(
                f"expected UnsupportedReferenceError for {reference!r}"
            )


def test_reference_lists_rejected():
    for reference in ("John 3:16,18", "John 3:16; Romans 8:28"):
        try:
            _parse(reference)
        except UnsupportedReferenceError:
            pass
        else:
            raise AssertionError(
                f"expected UnsupportedReferenceError for {reference!r}"
            )


def test_missing_or_empty_reference():
    for reference in ("", "   ", "John", "John 3:", None):
        try:
            _parse(reference)
        except InvalidReferenceError:
            pass
        else:
            raise AssertionError(
                f"expected InvalidReferenceError for {reference!r}"
            )


def test_unknown_translation():
    from retrieval.errors import TranslationNotFoundError

    try:
        _parse("John 3:16", translation="NOPE")
    except TranslationNotFoundError:
        pass
    else:
        raise AssertionError("expected TranslationNotFoundError")


def test_injection_text_is_rejected_and_table_survives():
    connection = open_db(shared_db())
    try:
        for reference in (
            "John 3:16'; DROP TABLE verses;--",
            "John 3:16 OR 1=1",
            "John 3:16\n; DELETE FROM verses",
        ):
            try:
                parse_reference(reference, connection)
            except InvalidReferenceError:
                pass
            else:
                raise AssertionError(
                    f"expected InvalidReferenceError for {reference!r}"
                )

        count = connection.execute("SELECT COUNT(*) FROM verses").fetchone()[0]
        assert count == 31103, count
    finally:
        connection.close()


def main():
    tests = [
        test_single_verse,
        test_verse_range,
        test_whole_chapter,
        test_numbered_book,
        test_common_abbreviations,
        test_case_insensitive_and_whitespace,
        test_dash_variants,
        test_roman_and_ordinal_numbered_books,
        test_one_chapter_books,
        test_unknown_book,
        test_ambiguous_book,
        test_out_of_range,
        test_reversed_range,
        test_cross_chapter_range_rejected,
        test_reference_lists_rejected,
        test_missing_or_empty_reference,
        test_unknown_translation,
        test_injection_text_is_rejected_and_table_survives,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\nAll {len(tests)} reference parser tests passed!")


if __name__ == "__main__":
    main()
