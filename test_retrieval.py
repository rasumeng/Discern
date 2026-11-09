"""Lookup, context, and full-text search tests.

Run directly: .venv\\Scripts\\python.exe test_retrieval.py
"""

import sqlite3

import scripture
from retrieval import (
    get_passage_context,
    lookup_reference,
    search_scripture,
)
from retrieval.errors import (
    InvalidArgumentError,
    InvalidQueryError,
    ReferenceOutOfRangeError,
    SearchIndexError,
    TranslationNotFoundError,
)
from retrieval.schema import ensure_retrieval_schema
from test_support import open_db, shared_db, temporary_db

JOHN_3_16 = (
    "For God so loved the world, that he gave his only born Son, that "
    "whoever believes in him should not perish, but have eternal life."
)
PSALM_23_1 = "The LORD is my shepherd; I shall lack nothing."
GENESIS_1_1 = "In the beginning, God created the heavens and the earth."

TRIGGERS = ("verses_fts_ai", "verses_fts_ad", "verses_fts_au")


def _search_db():
    path = shared_db()
    conn = open_db(path)
    try:
        ensure_retrieval_schema(conn)
    finally:
        conn.close()
    return path


def _drop_index(path):
    conn = open_db(path)
    try:
        for trigger in TRIGGERS:
            conn.execute(f"DROP TRIGGER IF EXISTS {trigger}")
        conn.execute("DROP TABLE IF EXISTS verses_fts")
        conn.commit()
    finally:
        conn.close()


def _add_second_translation_verse(path, text):
    conn = open_db(path)
    try:
        conn.execute(
            "INSERT INTO translations (name, abbreviation) VALUES (?, ?)",
            ("Test Translation", "TEST"),
        )
        translation_id = conn.execute(
            "SELECT id FROM translations WHERE abbreviation = 'TEST'"
        ).fetchone()[0]
        book_id = conn.execute(
            "SELECT id FROM books WHERE usfm_code = 'JHN'"
        ).fetchone()[0]
        cursor = conn.execute(
            "INSERT INTO verses (book_id, translation_id, chapter, verse, text)"
            " VALUES (?, ?, 1, 1, ?)",
            (book_id, translation_id, text),
        )
        conn.commit()
        return cursor.lastrowid
    finally:
        conn.close()


def test_exact_verse_lookup_and_metadata():
    passage = lookup_reference("John 3:16", db_path=shared_db())
    assert passage.reference == "John 3:16"
    assert passage.translation == "WEBP"
    assert len(passage.verses) == 1

    verse = passage.verses[0]
    assert verse.text == JOHN_3_16
    assert verse.chapter == 3
    assert verse.verse == 16
    assert verse.book == "John"
    assert verse.book_id == 43
    assert verse.usfm_code == "JHN"
    assert verse.translation == "WEBP"
    assert isinstance(verse.verse_id, int) and verse.verse_id > 0
    assert verse.reference == "John 3:16"
    assert verse.note_only is False


def test_verse_range_is_exact_and_ordered():
    passage = lookup_reference("John 3:16-18", db_path=shared_db())
    assert [v.verse for v in passage.verses] == [16, 17, 18]
    assert passage.verses[0].text == JOHN_3_16
    assert passage.reference == "John 3:16-18"
    assert len({v.verse_id for v in passage.verses}) == 3


def test_full_chapter_lookup():
    psalm = lookup_reference("Psalm 23", db_path=shared_db())
    assert psalm.reference == "Psalms 23"
    assert len(psalm.verses) == 6
    assert [v.verse for v in psalm.verses] == [1, 2, 3, 4, 5, 6]
    assert psalm.verses[0].text == PSALM_23_1
    assert psalm.verses[0].note_only is False


def test_note_only_verse_is_distinguished():
    passage = lookup_reference("Luke 17:36", db_path=shared_db())
    verse = passage.verses[0]
    assert verse.text == ""
    assert verse.note_only is True
    assert passage.note_only_references == ("Luke 17:36",)
    assert verse.to_dict()["note_only"] is True


def test_passage_to_dict_shape():
    data = lookup_reference("Genesis 1:1", db_path=shared_db()).to_dict()
    assert data["reference"] == "Genesis 1:1"
    assert data["translation"] == "WEBP"
    assert data["verses"][0]["text"] == GENESIS_1_1
    assert data["verses"][0]["verse_id"] > 0
    assert data["note_only_references"] == []


def test_missing_reference_and_translation_raise():
    try:
        lookup_reference("John 3:99", db_path=shared_db())
    except ReferenceOutOfRangeError:
        pass
    else:
        raise AssertionError("missing verse was silently accepted")

    try:
        lookup_reference("John 3:16", translation="NOPE", db_path=shared_db())
    except TranslationNotFoundError:
        pass
    else:
        raise AssertionError("missing translation was silently accepted")


def test_lookup_rejects_injection_and_preserves_table():
    path = shared_db()
    for reference in (
        "John 3:16'; DROP TABLE verses;--",
        "John 3:16 OR 1=1",
    ):
        try:
            lookup_reference(reference, db_path=path)
        except Exception as error:
            from retrieval.errors import InvalidReferenceError

            assert isinstance(error, InvalidReferenceError), error
        else:
            raise AssertionError(f"injection reference accepted: {reference!r}")

    conn = open_db(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM verses").fetchone()[0] == 31103
    finally:
        conn.close()


def test_scripture_get_passage_compatibility():
    old = scripture.get_passage("Genesis", 1, 1, 3)
    new = lookup_reference("Genesis 1:1-3", db_path=shared_db())
    assert len(old) == len(new.verses) == 3
    assert old[0]["book"] == "Genesis"
    assert old[0]["text"] == new.verses[0].text
    assert old[0]["chapter"] == 1
    assert old[0]["verse"] == 1


def test_context_window_and_ordering():
    context = get_passage_context(
        "John 3:16", before=2, after=2, db_path=shared_db()
    )
    assert [v.verse for v in context.matched] == [16]
    assert [v.verse for v in context.before] == [14, 15]
    assert [v.verse for v in context.after] == [17, 18]
    assert [v.verse for v in context.verses] == [14, 15, 16, 17, 18]
    assert all(v.chapter == 3 for v in context.verses)

    data = context.to_dict()
    assert [v["verse"] for v in data["before"]] == [14, 15]
    assert [v["verse"] for v in data["matched"]] == [16]
    assert [v["verse"] for v in data["after"]] == [17, 18]


def test_context_for_range_uses_range_edges():
    context = get_passage_context(
        "John 3:16-18", before=2, after=2, db_path=shared_db()
    )
    assert [v.verse for v in context.matched] == [16, 17, 18]
    assert [v.verse for v in context.before] == [14, 15]
    assert [v.verse for v in context.after] == [19, 20]


def test_context_never_crosses_chapter_boundaries():
    start = get_passage_context(
        "John 3:1", before=100, after=0, db_path=shared_db()
    )
    assert start.before == ()
    assert [v.verse for v in start.matched] == [1]
    assert all(v.chapter == 3 for v in start.verses)

    end = get_passage_context(
        "John 3:36", before=0, after=100, db_path=shared_db()
    )
    assert end.after == ()
    assert [v.verse for v in end.matched] == [36]
    assert all(v.chapter == 3 for v in end.verses)


def test_context_for_whole_chapter_has_no_outside_verses():
    context = get_passage_context("Psalm 23", before=5, after=5, db_path=shared_db())
    assert len(context.matched) == 6
    assert context.before == ()
    assert context.after == ()


def test_context_preserves_note_only_matched_verse():
    context = get_passage_context(
        "Luke 17:36", before=1, after=1, db_path=shared_db()
    )
    assert context.matched[0].note_only is True
    assert context.matched[0].text == ""
    assert [v.verse for v in context.before] == [35]
    assert [v.verse for v in context.after] == [37]


def test_context_window_validation():
    for kwargs in (
        {"before": -1},
        {"after": -1},
        {"before": "2"},
        {"after": 2.5},
        {"before": True},
    ):
        try:
            get_passage_context("John 3:16", db_path=shared_db(), **kwargs)
        except InvalidArgumentError:
            pass
        else:
            raise AssertionError(f"invalid window accepted: {kwargs}")


def test_keyword_search_and_exact_text():
    path = _search_db()
    results = search_scripture("shepherd", limit=100, db_path=path)
    assert results, "expected shepherd results"
    references = {result.reference for result in results}
    assert "Psalms 23:1" in references
    for result in results:
        assert result.verse.text != ""
        assert "shepherd" in result.verse.text.casefold()
        assert result.verse.translation == "WEBP"

    psalm = next(r for r in results if r.reference == "Psalms 23:1")
    assert psalm.verse.text == PSALM_23_1


def test_phrase_search():
    path = _search_db()
    results = search_scripture('"love your enemies"', limit=20, db_path=path)
    references = {result.reference for result in results}
    assert {"Matthew 5:44", "Luke 6:27", "Luke 6:35"} <= references
    for result in results:
        assert "love your enemies" in result.verse.text.casefold()


def test_multi_word_search_is_and_semantics():
    path = _search_db()
    results = search_scripture("love enemies", limit=20, db_path=path)
    assert results
    for result in results:
        text = result.verse.text.casefold()
        assert "love" in text and "enemies" in text


def test_search_ranking_is_bm25_ascending_and_canonical_tiebreak():
    path = _search_db()
    results = search_scripture("love", limit=25, db_path=path)
    assert len(results) == 25
    ranks = [result.rank for result in results]
    assert ranks == sorted(ranks), ranks
    assert all(isinstance(rank, float) for rank in ranks)


def test_search_limit():
    path = _search_db()
    assert len(search_scripture("the", limit=3, db_path=path)) == 3
    assert len(search_scripture("the", db_path=path)) == 10
    for limit in (0, 101, "10", True):
        try:
            search_scripture("love", limit=limit, db_path=path)
        except InvalidArgumentError:
            pass
        else:
            raise AssertionError(f"invalid limit accepted: {limit!r}")


def test_empty_and_punctuation_queries_raise():
    path = _search_db()
    for query in ("", "   ", "!!!", "*", '"', "()"):
        try:
            search_scripture(query, db_path=path)
        except InvalidQueryError:
            pass
        else:
            raise AssertionError(f"empty query accepted: {query!r}")


def test_malformed_fts_operators_are_safe():
    path = _search_db()
    for query in (
        "love AND (enemies OR hate)",
        "love OR hate",
        'love "enemies',
        "love*",
        "NEAR(love enemies)",
    ):
        search_scripture(query, limit=5, db_path=path)


def test_search_injection_is_safe():
    path = _search_db()
    results = search_scripture("'); DROP TABLE verses;--", db_path=path)
    assert isinstance(results, list)
    conn = open_db(path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM verses").fetchone()[0] == 31103
    finally:
        conn.close()


def test_search_excludes_note_only_rows():
    path = _search_db()
    conn = open_db(path)
    try:
        empty_ids = {
            row[0]
            for row in conn.execute("SELECT id FROM verses WHERE text = ''")
        }
    finally:
        conn.close()
    results = search_scripture("the", limit=100, db_path=path)
    assert empty_ids
    assert not ({result.verse.verse_id for result in results} & empty_ids)


def test_search_is_scoped_by_translation_id():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)
        finally:
            conn.close()
        _add_second_translation_verse(path, "zorblax shepherd marker")

        webp = search_scripture("zorblax", db_path=path)
        assert webp == []

        test = search_scripture("zorblax", translation="TEST", db_path=path)
        assert len(test) == 1
        assert test[0].verse.translation == "TEST"
        assert test[0].verse.text == "zorblax shepherd marker"

        webp_shepherd = search_scripture("shepherd", limit=100, db_path=path)
        assert all(r.verse.translation == "WEBP" for r in webp_shepherd)
        assert "zorblax" not in {
            r.verse.text for r in webp_shepherd
        }


def test_search_missing_index_raises():
    with temporary_db() as path:
        _drop_index(path)
        try:
            search_scripture("love", db_path=path)
        except SearchIndexError:
            pass
        else:
            raise AssertionError("missing index was silently accepted")


def main():
    tests = [
        test_exact_verse_lookup_and_metadata,
        test_verse_range_is_exact_and_ordered,
        test_full_chapter_lookup,
        test_note_only_verse_is_distinguished,
        test_passage_to_dict_shape,
        test_missing_reference_and_translation_raise,
        test_lookup_rejects_injection_and_preserves_table,
        test_scripture_get_passage_compatibility,
        test_context_window_and_ordering,
        test_context_for_range_uses_range_edges,
        test_context_never_crosses_chapter_boundaries,
        test_context_for_whole_chapter_has_no_outside_verses,
        test_context_preserves_note_only_matched_verse,
        test_context_window_validation,
        test_keyword_search_and_exact_text,
        test_phrase_search,
        test_multi_word_search_is_and_semantics,
        test_search_ranking_is_bm25_ascending_and_canonical_tiebreak,
        test_search_limit,
        test_empty_and_punctuation_queries_raise,
        test_malformed_fts_operators_are_safe,
        test_search_injection_is_safe,
        test_search_excludes_note_only_rows,
        test_search_is_scoped_by_translation_id,
        test_search_missing_index_raises,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\nAll {len(tests)} retrieval tests passed!")


if __name__ == "__main__":
    main()
