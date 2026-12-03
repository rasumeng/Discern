"""Command-line proof of concept for local Scripture-grounded conversation."""

import argparse
import json
import sys

from conversation import (
    ConversationError,
    DEFAULT_MODEL,
    OllamaGenerator,
    answer_question,
)
from retrieval.errors import RetrievalError


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Ask a question using local Scripture retrieval and a local Ollama model"
    )
    parser.add_argument("question", help="natural-language question")
    parser.add_argument("--db", help="SQLite database path")
    parser.add_argument("--model", default=DEFAULT_MODEL, help="already-installed local Ollama model")
    parser.add_argument("--translation", default="WEBP")
    parser.add_argument("--limit", type=int, default=4, help="maximum FTS5 hits to expand")
    parser.add_argument("--json", action="store_true", help="emit structured JSON")
    args = parser.parse_args(argv)

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")

    options = {
        "model": args.model,
        "translation": args.translation,
        "limit": args.limit,
    }
    if args.db:
        options["db_path"] = args.db

    try:
        result = answer_question(args.question, **options)
    except (ConversationError, RetrievalError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(f"Q: {result.question}\n")
        print(result.answer)
        if not result.citations:  # crisis response: no Scripture or model output
            return 0
        print("\nScripture cited:")
        for citation in result.citations:
            print(f"  [{citation.evidence_id}] {citation.reference} ({citation.translation})")
            print(f"    {citation.text}")
        if result.context:
            print("\nRead in context: " + "; ".join(result.context))
        print("\nPrototype note: generated interpretation is not independently verified; read the cited passages in context.")
        print(f"\nLocal model: {result.model}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
