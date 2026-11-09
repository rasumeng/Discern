"""Additive FTS5 migration, quick status, deep verification, rebuild.

The index is an external-content FTS5 table over ``verses(id, text)``.
Triggers keep it synchronized with inserts, updates, and deletes, so a
reimport is automatically reflected. No existing table is altered.

Quick status (row/trigger counts) is cheap but cannot prove that indexed
text matches the content table. ``verify_search_index`` performs a deep
check: FTS5 integrity-check, rowid-set comparison, and a token-instance
comparison against a freshly tokenized shadow index.
"""

import argparse
import json
import sqlite3
import sys

from database import DB_PATH

FTS_TABLE = "verses_fts"
TOKENIZER = "unicode61 remove_diacritics 2"
TRIGGERS = ("verses_fts_ai", "verses_fts_ad", "verses_fts_au")


def _table_exists(conn, name):
    return (
        conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
            (name,),
        ).fetchone()
        is not None
    )


def _trigger_status(conn):
    existing = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type = 'trigger'"
        )
    }
    return {name: name in existing for name in TRIGGERS}


def _docsize_exists(conn):
    return _table_exists(conn, f"{FTS_TABLE}_docsize")


def _indexed_rows(conn):
    """Count indexed documents through FTS5's docsize shadow table.

    ``COUNT(*)`` and ``rowid`` scans on an external-content FTS table can
    be answered from the content table even when the index itself is
    empty. The docsize table reflects what is actually indexed.
    """
    if not _table_exists(conn, FTS_TABLE) or not _docsize_exists(conn):
        return 0
    return conn.execute(
        f"SELECT COUNT(*) FROM {FTS_TABLE}_docsize"
    ).fetchone()[0]


def _per_translation_status(conn, fts_exists):
    if fts_exists and _docsize_exists(conn):
        rows = conn.execute(
            f"""
            SELECT
                t.abbreviation AS abbreviation,
                COUNT(v.id) AS content_rows,
                COALESCE(SUM(CASE WHEN d.id IS NULL THEN 0 ELSE 1 END), 0)
                    AS indexed_rows
            FROM translations AS t
            LEFT JOIN verses AS v ON v.translation_id = t.id
            LEFT JOIN {FTS_TABLE}_docsize AS d ON d.id = v.id
            GROUP BY t.id, t.abbreviation
            ORDER BY t.id
            """
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT
                t.abbreviation AS abbreviation,
                COUNT(v.id) AS content_rows,
                0 AS indexed_rows
            FROM translations AS t
            LEFT JOIN verses AS v ON v.translation_id = t.id
            GROUP BY t.id, t.abbreviation
            ORDER BY t.id
            """
        ).fetchall()

    return [
        {
            "abbreviation": row["abbreviation"],
            "content_rows": row["content_rows"],
            "indexed_rows": row["indexed_rows"],
        }
        for row in rows
    ]


def search_index_status(conn):
    """Cheap structural/count check. Does not prove indexed text is current."""
    fts_exists = _table_exists(conn, FTS_TABLE)
    content_rows = conn.execute("SELECT COUNT(*) FROM verses").fetchone()[0]
    indexed_rows = _indexed_rows(conn)
    triggers = _trigger_status(conn)
    counts_match = fts_exists and indexed_rows == content_rows
    ok = (
        fts_exists
        and all(triggers.values())
        and counts_match
    )
    return {
        "check": "quick",
        "fts_table": fts_exists,
        "triggers": triggers,
        "content_rows": content_rows,
        "indexed_rows": indexed_rows,
        "counts_match": counts_match,
        "per_translation": _per_translation_status(conn, fts_exists),
        "ok": ok,
    }


def _create_objects(conn):
    conn.execute(
        f"""
        CREATE VIRTUAL TABLE IF NOT EXISTS {FTS_TABLE} USING fts5(
            text,
            content='verses',
            content_rowid='id',
            tokenize='{TOKENIZER}'
        )
        """
    )
    conn.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS verses_fts_ai
        AFTER INSERT ON verses BEGIN
            INSERT INTO {FTS_TABLE}(rowid, text)
            VALUES (new.id, new.text);
        END
        """
    )
    conn.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS verses_fts_ad
        AFTER DELETE ON verses BEGIN
            INSERT INTO {FTS_TABLE}({FTS_TABLE}, rowid, text)
            VALUES ('delete', old.id, old.text);
        END
        """
    )
    conn.execute(
        f"""
        CREATE TRIGGER IF NOT EXISTS verses_fts_au
        AFTER UPDATE ON verses BEGIN
            INSERT INTO {FTS_TABLE}({FTS_TABLE}, rowid, text)
            VALUES ('delete', old.id, old.text);
            INSERT INTO {FTS_TABLE}(rowid, text)
            VALUES (new.id, new.text);
        END
        """
    )


def rebuild_search_index(conn):
    """Rebuild the entire FTS5 index from the verses table."""
    _create_objects(conn)
    conn.execute(f"INSERT INTO {FTS_TABLE}({FTS_TABLE}) VALUES('rebuild')")
    conn.commit()
    return search_index_status(conn)


def ensure_retrieval_schema(conn, rebuild=False):
    """Create the index/triggers and rebuild if counts are stale."""
    existed = _table_exists(conn, FTS_TABLE)
    had_all_triggers = all(_trigger_status(conn).values())
    _create_objects(conn)
    conn.commit()

    status = search_index_status(conn)
    if (
        rebuild
        or not existed
        or not had_all_triggers
        or not status["counts_match"]
    ):
        status = rebuild_search_index(conn)
    return status


def _drop_temp_objects(conn):
    for name in (
        "retrieval_vocab_main",
        "retrieval_vocab_verify",
        "retrieval_verify_fts",
    ):
        conn.execute(f"DROP TABLE IF EXISTS temp.{name}")


def _token_differences(conn):
    """Compare indexed token instances with a fresh shadow index."""
    _drop_temp_objects(conn)
    try:
        conn.execute(
            f"""
            CREATE VIRTUAL TABLE temp.retrieval_verify_fts USING fts5(
                text,
                tokenize='{TOKENIZER}'
            )
            """
        )
        conn.execute(
            "INSERT INTO temp.retrieval_verify_fts(rowid, text)"
            " SELECT id, text FROM verses"
        )
        conn.execute(
            f"CREATE VIRTUAL TABLE temp.retrieval_vocab_main"
            f" USING fts5vocab(main, '{FTS_TABLE}', 'instance')"
        )
        conn.execute(
            "CREATE VIRTUAL TABLE temp.retrieval_vocab_verify"
            " USING fts5vocab(temp, 'retrieval_verify_fts', 'instance')"
        )

        main_group = (
            "SELECT doc, term, col, COUNT(*) FROM temp.retrieval_vocab_main"
            " GROUP BY doc, term, col"
        )
        verify_group = (
            "SELECT doc, term, col, COUNT(*) FROM temp.retrieval_vocab_verify"
            " GROUP BY doc, term, col"
        )
        main_only = conn.execute(
            f"{main_group} EXCEPT {verify_group}"
        ).fetchall()
        verify_only = conn.execute(
            f"{verify_group} EXCEPT {main_group}"
        ).fetchall()
        return main_only, verify_only
    finally:
        _drop_temp_objects(conn)


def verify_search_index(conn):
    """Deep integrity check that proves indexed text matches verses."""
    result = {
        "check": "deep",
        "ok": False,
        "fts_table": False,
        "triggers": _trigger_status(conn),
        "content_rows": 0,
        "indexed_rows": 0,
        "per_translation": [],
        "checks": {
            "integrity_check": False,
            "rowid_sets_match": False,
            "tokens_match": False,
        },
        "missing_index_rowids": [],
        "missing_index_count": 0,
        "extra_index_rowids": [],
        "extra_index_count": 0,
        "token_mismatch_count": 0,
        "token_mismatch_examples": [],
        "errors": [],
    }

    fts_exists = _table_exists(conn, FTS_TABLE)
    result["fts_table"] = fts_exists
    result["content_rows"] = conn.execute(
        "SELECT COUNT(*) FROM verses"
    ).fetchone()[0]
    result["per_translation"] = _per_translation_status(conn, fts_exists)

    if not fts_exists:
        result["errors"].append(
            f"{FTS_TABLE} does not exist; run index init"
        )
        return result

    result["indexed_rows"] = _indexed_rows(conn)

    if not all(result["triggers"].values()):
        missing = [
            name for name, present in result["triggers"].items() if not present
        ]
        result["errors"].append(f"missing triggers: {', '.join(missing)}")

    try:
        conn.execute(
            f"INSERT INTO {FTS_TABLE}({FTS_TABLE}) VALUES('integrity-check')"
        )
        result["checks"]["integrity_check"] = True
    except sqlite3.DatabaseError as error:
        result["errors"].append(f"integrity-check failed: {error}")

    if not _docsize_exists(conn):
        result["errors"].append(
            f"{FTS_TABLE}_docsize does not exist; cannot verify index rows"
        )
        return result

    missing = [
        row[0]
        for row in conn.execute(
            f"SELECT id FROM verses"
            f" EXCEPT SELECT id FROM {FTS_TABLE}_docsize"
        )
    ]
    extra = [
        row[0]
        for row in conn.execute(
            f"SELECT id FROM {FTS_TABLE}_docsize"
            f" EXCEPT SELECT id FROM verses"
        )
    ]
    result["missing_index_count"] = len(missing)
    result["extra_index_count"] = len(extra)
    result["missing_index_rowids"] = missing[:20]
    result["extra_index_rowids"] = extra[:20]
    result["checks"]["rowid_sets_match"] = not missing and not extra

    try:
        main_only, verify_only = _token_differences(conn)
        mismatches = main_only + verify_only
        result["token_mismatch_count"] = len(mismatches)
        result["token_mismatch_examples"] = [
            {
                "doc": row[0],
                "term": row[1],
                "column": row[2],
                "count": row[3],
            }
            for row in mismatches[:10]
        ]
        result["checks"]["tokens_match"] = not mismatches
    except sqlite3.DatabaseError as error:
        result["errors"].append(f"token comparison failed: {error}")

    result["ok"] = (
        not result["errors"]
        and all(result["checks"].values())
        and result["missing_index_count"] == 0
        and result["extra_index_count"] == 0
    )
    return result


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

    parser = argparse.ArgumentParser(
        description="Manage the Discern Scripture FTS5 index"
    )
    parser.add_argument(
        "command", choices=("init", "rebuild", "status", "verify")
    )
    parser.add_argument("--db", default=str(DB_PATH))
    args = parser.parse_args(argv)

    conn = sqlite3.connect(args.db)
    conn.row_factory = sqlite3.Row
    try:
        if args.command == "init":
            result = ensure_retrieval_schema(conn)
        elif args.command == "rebuild":
            result = rebuild_search_index(conn)
        elif args.command == "status":
            result = search_index_status(conn)
        else:
            result = verify_search_index(conn)
    finally:
        conn.close()

    print(json.dumps(result, indent=2, ensure_ascii=False))
    if args.command == "verify" and not result["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
