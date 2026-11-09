"""Convenience entry point for FTS5 index administration.

Usage:
    python retrieval_schema.py init
    python retrieval_schema.py rebuild
    python retrieval_schema.py status
    python retrieval_schema.py verify
"""

from retrieval.schema import main

if __name__ == "__main__":
    raise SystemExit(main())
