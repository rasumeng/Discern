
"""
Explore and validate the WEBP USFM parser.

This script is for development and testing.
It does not modify the SQLite database.
"""

from collections import Counter
from pathlib import Path

from usfm_grammar import USFMParser
from usfm_compat import normalize_for_parser
from usj_transformer import collect_verses


# --------------------------------------------------
# Configuration
# --------------------------------------------------


USFM_DIRECTORY = Path(__file__).parent / "data" / "webp_usfm"

BOOKS_TO_INSPECT = {
    "Genesis": "GEN",
    "Psalms": "PSA",
}

EXPECTED_VERSE_COUNT = 1071


# --------------------------------------------------
# Load Scripture
# --------------------------------------------------

def find_usfm_file(book_code):
    """Find a USFM file using its three-letter book code."""

    matches = list(
        USFM_DIRECTORY.glob(f"*-{book_code}*.usfm")
    )

    if len(matches) == 0:
        raise FileNotFoundError(
            f"No USFM file found for {book_code}"
        )

    if len(matches) > 1:
        raise ValueError(
            f"Multiple USFM files found for {book_code}: {matches}"
        )

    return matches[0]



def load_book(book_code):
    """Parse a USFM book into USJ."""

    path = find_usfm_file(book_code)
    usfm_text = path.read_text(encoding="utf-8")
    usfm_text, _ = normalize_for_parser(usfm_text)

    parser = USFMParser(usfm_string=usfm_text)

    if parser.errors:
        raise ValueError(
            f"Parser errors in {path.name}: {parser.errors}"
        )

    if parser.warnings:
        print(f"Warnings in {path.name}: {parser.warnings}")

    return parser.to_usj()




# --------------------------------------------------
# USJ Inspection
# --------------------------------------------------

def count_paragraph_markers(node, counts):
    """Recursively count USJ paragraph markers."""

    if isinstance(node, dict):
        if node.get("type") == "para":
            counts[node.get("marker")] += 1

        for value in node.values():
            count_paragraph_markers(value, counts)

    elif isinstance(node, list):
        for item in node:
            count_paragraph_markers(item, counts)


def inspect_paragraphs(usj):
    """Display the paragraph types used in a Bible book."""

    counts = Counter()
    count_paragraph_markers(usj, counts)

    print("\n=== Paragraph Markers ===")

    for marker, count in counts.most_common():
        print(f"{marker}: {count}")


# --------------------------------------------------
# Verse Validation
# --------------------------------------------------

def validate_verses(verses):
    """Run basic checks on extracted verses."""

    print("\n=== Verse Validation ===")
    print("Collected verses:", len(verses))

    assert len(verses) == EXPECTED_VERSE_COUNT

    assert verses[0]["reference"] == "MAT 1:1"

    assert verses[0]["text"] == (
        "The book of the genealogy of Jesus Christ, "
        "the son of David, the son of Abraham."
    )

    references = [verse["reference"] for verse in verses]

    assert len(references) == len(set(references)), (
        "Duplicate Scripture references found"
    )

    print("Basic verse validation passed!")


def preview_verses(verses, limit=5):
    """Print a sample of extracted Scripture."""

    print("\n=== Verse Preview ===")

    for verse in verses[:limit]:
        print(f"{verse['reference']}: {verse['text']}")

# --------------------------------------------------
# Chapter Preview
# --------------------------------------------------

def preview_chapter(verses, chapter, limit=10):
    """Preview verses from a specific chapter."""

    prefix = f"MAT {chapter}:"

    matches = [
        verse for verse in verses
        if verse["reference"].startswith(prefix)
    ]

    print(f"\n=== Matthew {chapter} Preview ===")

    for verse in matches[:limit]:
        print(f"{verse['reference']}: {verse['text']}")


# --------------------------------------------------
# Main
# --------------------------------------------------



def main():
    print("=== Discern USFM Explorer ===")

    for book_name, book_code in BOOKS_TO_INSPECT.items():
        print(f"\n{'=' * 40}")
        print(f"Inspecting {book_name}")
        print(f"{'=' * 40}")

        usj = load_book(book_code)
        inspect_paragraphs(usj)


if __name__ == "__main__":
    main()
