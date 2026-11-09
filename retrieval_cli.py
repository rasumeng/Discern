"""Command-line demo for Discern Scripture retrieval.

Examples:
    .venv\\Scripts\\python.exe retrieval_cli.py lookup "John 3:16"
    .venv\\Scripts\\python.exe retrieval_cli.py lookup "John 3:16" --json
    .venv\\Scripts\\python.exe retrieval_cli.py search "love your enemies" --limit 10
    .venv\\Scripts\\python.exe retrieval_cli.py search "love your enemies" --phrase
    .venv\\Scripts\\python.exe retrieval_cli.py context "John 3:16" --before 2 --after 2
    .venv\\Scripts\\python.exe retrieval_cli.py index status
"""

import argparse
import json
import sqlite3
import sys

from database import DB_PATH
from retrieval import (
    RetrievalError,
    get_passage_context,
    lookup_reference,
    search_scripture,
)
from retrieval import schema


def _print_json(value):
    print(json.dumps(value, ensure_ascii=False, indent=2))


def _print_verse(verse, indent="  "):
    if verse.note_only:
        text = "<note-only: no verse text>"
    else:
        text = verse.text
    print(f"{indent}{verse.reference}  [verse_id={verse.verse_id}]")
    print(f"{indent}  {text}")


def _print_lookup(passage):
    print(
        f"{passage.reference} ({passage.translation}, "
        f"{len(passage.verses)} verse(s))"
    )
    for verse in passage.verses:
        _print_verse(verse)


def _print_search(results, query):
    print(f'{len(results)} result(s) for {query!r}')
    for position, result in enumerate(results, 1):
        print(
            f"{position}. {result.reference}  "
            f"[rank={result.rank:.6f}, verse_id={result.verse.verse_id}]"
        )
        print(f"   {result.verse.text}")


def _print_context(context):
    for label, verses in (
        ("BEFORE", context.before),
        ("MATCHED", context.matched),
        ("AFTER", context.after),
    ):
        print(f"{label}:")
        if not verses:
            print("  (none)")
            continue
        for verse in verses:
            _print_verse(verse)


def main(argv=None):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument(
        "--db", default=str(DB_PATH), help="SQLite database path"
    )
    common.add_argument(
        "--json", action="store_true", help="emit structured JSON"
    )

    parser = argparse.ArgumentParser(
        description="Offline WEBP Scripture retrieval demo"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    lookup = subparsers.add_parser(
        "lookup", parents=[common], help="retrieve a verse, range, or chapter"
    )
    lookup.add_argument("reference")
    lookup.add_argument("--translation", default="WEBP")

    search = subparsers.add_parser(
        "search", parents=[common], help="FTS5 keyword/phrase search"
    )
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=10)
    search.add_argument("--translation", default="WEBP")
    search.add_argument(
        "--phrase",
        action="store_true",
        help="treat the whole query as one exact phrase "
        "(equivalent to surrounding it with double quotes)",
    )

    context = subparsers.add_parser(
        "context", parents=[common], help="matched verses plus context"
    )
    context.add_argument("reference")
    context.add_argument("--before", type=int, default=2)
    context.add_argument("--after", type=int, default=2)
    context.add_argument("--translation", default="WEBP")

    index = subparsers.add_parser(
        "index", parents=[common], help="manage the FTS5 search index"
    )
    index.add_argument(
        "action", choices=("init", "rebuild", "status", "verify")
    )

    args = parser.parse_args(argv)

    try:
        if args.command == "lookup":
            passage = lookup_reference(
                args.reference,
                translation=args.translation,
                db_path=args.db,
            )
            if args.json:
                _print_json(passage.to_dict())
            else:
                _print_lookup(passage)
            return 0

        if args.command == "search":
            query = args.query
            if args.phrase:
                query = f'"{query}"'
            results = search_scripture(
                query,
                limit=args.limit,
                translation=args.translation,
                db_path=args.db,
            )
            if args.json:
                _print_json([result.to_dict() for result in results])
            else:
                _print_search(results, args.query)
            return 0

        if args.command == "context":
            passage_context = get_passage_context(
                args.reference,
                before=args.before,
                after=args.after,
                translation=args.translation,
                db_path=args.db,
            )
            if args.json:
                _print_json(passage_context.to_dict())
            else:
                _print_context(passage_context)
            return 0

        connection = sqlite3.connect(args.db)
        connection.row_factory = sqlite3.Row
        try:
            if args.action == "init":
                result = schema.ensure_retrieval_schema(connection)
            elif args.action == "rebuild":
                result = schema.rebuild_search_index(connection)
            elif args.action == "status":
                result = schema.search_index_status(connection)
            else:
                result = schema.verify_search_index(connection)
        finally:
            connection.close()

        _print_json(result)
        if args.action == "verify" and not result["ok"]:
            return 1
        return 0

    except RetrievalError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
