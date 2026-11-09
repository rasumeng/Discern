"""FTS5 schema, synchronization, and integrity tests.

Run directly: .venv\\Scripts\\python.exe test_retrieval_schema.py
"""

from retrieval.schema import (
    ensure_retrieval_schema,
    rebuild_search_index,
    search_index_status,
    verify_search_index,
)
from test_support import open_db, temporary_db

TRIGGERS = (
    "verses_fts_ai",
    "verses_fts_ad",
    "verses_fts_au",
)


def _drop_index(conn):
    for trigger in TRIGGERS:
        conn.execute(f"DROP TRIGGER IF EXISTS {trigger}")
    conn.execute("DROP TABLE IF EXISTS verses_fts")
    conn.commit()


def _create_update_trigger(conn):
    conn.execute(
        """
        CREATE TRIGGER IF NOT EXISTS verses_fts_au
        AFTER UPDATE ON verses BEGIN
            INSERT INTO verses_fts(verses_fts, rowid, text)
            VALUES ('delete', old.id, old.text);
            INSERT INTO verses_fts(rowid, text)
            VALUES (new.id, new.text);
        END
        """
    )
    conn.commit()


def _webp_verse_id(conn, code, chapter, verse):
    return conn.execute(
        "SELECT v.id FROM verses v JOIN books b ON b.id = v.book_id"
        " JOIN translations t ON t.id = v.translation_id"
        " WHERE b.usfm_code = ? AND v.chapter = ? AND v.verse = ?"
        " AND t.abbreviation = 'WEBP'",
        (code, chapter, verse),
    ).fetchone()[0]


def _match_ids(conn, term):
    return [
        row[0]
        for row in conn.execute(
            "SELECT rowid FROM verses_fts WHERE verses_fts MATCH ?",
            (f'"{term}"',),
        )
    ]


def _add_second_translation_verse(conn, text="zorblax marker"):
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


def test_initial_index_build():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            _drop_index(conn)
            before = search_index_status(conn)
            assert before["fts_table"] is False

            result = ensure_retrieval_schema(conn)
            assert result["ok"] is True, result
            assert result["content_rows"] == 31103, result
            assert result["indexed_rows"] == 31103, result
            assert all(result["triggers"].values()), result

            deep = verify_search_index(conn)
            assert deep["ok"] is True, deep
            assert deep["checks"]["rowid_sets_match"] is True
            assert deep["checks"]["tokens_match"] is True
            assert deep["indexed_rows"] == 31103
        finally:
            conn.close()


def test_insert_update_delete_synchronization():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)
            verse_id = _add_second_translation_verse(conn, "zorblax marker")

            assert verse_id in _match_ids(conn, "zorblax")
            assert verify_search_index(conn)["ok"] is True

            conn.execute(
                "UPDATE verses SET text = ? WHERE id = ?",
                ("quuxmarker replacement", verse_id),
            )
            conn.commit()
            assert verse_id not in _match_ids(conn, "zorblax")
            assert verse_id in _match_ids(conn, "quuxmarker")
            assert verify_search_index(conn)["ok"] is True

            conn.execute("DELETE FROM verses WHERE id = ?", (verse_id,))
            conn.commit()
            assert verse_id not in _match_ids(conn, "quuxmarker")
            status = search_index_status(conn)
            assert status["counts_match"] is True
            assert verify_search_index(conn)["ok"] is True
        finally:
            conn.close()


def test_quick_status_misses_stale_text_but_deep_verify_catches():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)
            verse_id = _webp_verse_id(conn, "JHN", 3, 16)
            assert verse_id in _match_ids(conn, "perish")

            # Simulate a writer that bypassed the synchronization trigger.
            conn.execute("DROP TRIGGER IF EXISTS verses_fts_au")
            conn.execute(
                "UPDATE verses SET text = ? WHERE id = ?",
                ("entirely stale replacement", verse_id),
            )
            conn.commit()
            _create_update_trigger(conn)  # restore trigger, keep stale index

            quick = search_index_status(conn)
            assert quick["counts_match"] is True
            assert quick["ok"] is True  # counts alone cannot prove content

            deep = verify_search_index(conn)
            assert deep["ok"] is False, deep
            assert deep["checks"]["rowid_sets_match"] is True
            assert deep["checks"]["tokens_match"] is False

            rebuild_search_index(conn)
            fixed = verify_search_index(conn)
            assert fixed["ok"] is True, fixed
            assert verse_id not in _match_ids(conn, "perish")
            assert verse_id in _match_ids(conn, "stale")
        finally:
            conn.close()


def test_phantom_and_missing_index_rows_detected():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)
            verse_id = _webp_verse_id(conn, "JHN", 3, 16)
            text = conn.execute(
                "SELECT text FROM verses WHERE id = ?", (verse_id,)
            ).fetchone()[0]

            conn.execute(
                "INSERT INTO verses_fts(rowid, text) VALUES (999999, 'ghost')"
            )
            conn.commit()
            quick = search_index_status(conn)
            assert quick["counts_match"] is False
            deep = verify_search_index(conn)
            assert deep["ok"] is False
            assert deep["checks"]["rowid_sets_match"] is False
            assert 999999 in deep["extra_index_rowids"]

            rebuild_search_index(conn)
            assert verify_search_index(conn)["ok"] is True

            conn.execute(
                "INSERT INTO verses_fts(verses_fts, rowid, text)"
                " VALUES ('delete', ?, ?)",
                (verse_id, text),
            )
            conn.commit()
            quick = search_index_status(conn)
            assert quick["counts_match"] is False
            deep = verify_search_index(conn)
            assert deep["ok"] is False
            assert verse_id in deep["missing_index_rowids"]

            rebuild_search_index(conn)
            assert verify_search_index(conn)["ok"] is True
        finally:
            conn.close()


def test_full_rebuild_after_dropping_index():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)
            _drop_index(conn)
            assert search_index_status(conn)["fts_table"] is False

            result = ensure_retrieval_schema(conn)
            assert result["ok"] is True
            assert result["indexed_rows"] == 31103
            assert verify_search_index(conn)["ok"] is True

            again = rebuild_search_index(conn)
            assert again["indexed_rows"] == 31103
            assert verify_search_index(conn)["ok"] is True
        finally:
            conn.close()


def test_schema_creation_is_idempotent():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            first = ensure_retrieval_schema(conn)
            second = ensure_retrieval_schema(conn)
            assert first["indexed_rows"] == second["indexed_rows"] == 31103
            assert verify_search_index(conn)["ok"] is True
        finally:
            conn.close()


def test_translation_scoped_index_status():
    with temporary_db() as path:
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)
            _add_second_translation_verse(conn)
            status = search_index_status(conn)
            by_translation = {
                row["abbreviation"]: row for row in status["per_translation"]
            }
            assert by_translation["WEBP"]["content_rows"] == 31103
            assert by_translation["WEBP"]["indexed_rows"] == 31103
            assert by_translation["TEST"]["content_rows"] == 1
            assert by_translation["TEST"]["indexed_rows"] == 1
            assert verify_search_index(conn)["ok"] is True
        finally:
            conn.close()


def test_index_stays_consistent_after_full_reimport():
    from ingest_webp import run_import

    with temporary_db() as path:
        conn = open_db(path)
        try:
            ensure_retrieval_schema(conn)

            def shepherd_references():
                return [
                    tuple(row)
                    for row in conn.execute(
                        "SELECT b.usfm_code, v.chapter, v.verse"
                        " FROM verses_fts"
                        " JOIN verses v ON v.id = verses_fts.rowid"
                        " JOIN books b ON b.id = v.book_id"
                        " WHERE verses_fts MATCH ?"
                        " ORDER BY b.book_order, v.chapter, v.verse",
                        ('"shepherd"',),
                    )
                ]

            before = shepherd_references()
            run_import(conn, verbose=False)
            after = shepherd_references()

            status = search_index_status(conn)
            assert status["content_rows"] == 31103
            assert status["indexed_rows"] == 31103
            assert status["counts_match"] is True
            assert before == after
            deep = verify_search_index(conn)
            assert deep["ok"] is True, deep
        finally:
            conn.close()


def main():
    tests = [
        test_initial_index_build,
        test_insert_update_delete_synchronization,
        test_quick_status_misses_stale_text_but_deep_verify_catches,
        test_phantom_and_missing_index_rows_detected,
        test_full_rebuild_after_dropping_index,
        test_schema_creation_is_idempotent,
        test_translation_scoped_index_status,
        test_index_stays_consistent_after_full_reimport,
    ]
    for test in tests:
        test()
        print(f"PASS {test.__name__}")
    print(f"\nAll {len(tests)} retrieval schema tests passed!")


if __name__ == "__main__":
    main()
