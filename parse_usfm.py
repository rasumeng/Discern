import re
from pathlib import Path

USFM_DIR = Path(__file__).parent / "data" / "webp_usfm"
MATTHEW = USFM_DIR / "70-MATengwebp.usfm"


def parse_matthew():
    text = MATTHEW.read_text(encoding="utf-8")

    current_chapter = None
    current_verse = None
    verses = []

    def save_verse():
        if current_verse is not None:
            current_verse["clean_text"] = clean_usfm_text(
                current_verse["raw_text"]
            )
            verses.append(current_verse)

    for line in text.splitlines():
        line = line.strip()

        if not line:
            continue

        chapter_match = re.match(r"\\c\s+(\d+)", line)

        if chapter_match:
            save_verse()
            current_verse = None
            current_chapter = int(chapter_match.group(1))
            continue

        verse_match = re.match(r"\\v\s+(\d+)\s+(.*)", line)

        if verse_match and current_chapter is not None:
            save_verse()

            current_verse = {
                "book": "Matthew",
                "chapter": current_chapter,
                "verse": int(verse_match.group(1)),
                "raw_text": verse_match.group(2)
            }
            continue

        # Verse continuation: poetry or paragraph text.
        continuation_match = re.match(
            r"\\(?:q\d*|p|m)\s*(.*)",
            line
        )

        if continuation_match and current_verse is not None:
            continuation = continuation_match.group(1).strip()

            if continuation:
                current_verse["raw_text"] += " " + continuation

        # Some continuation lines have no leading marker.
        elif not line.startswith("\\") and current_verse is not None:
            current_verse["raw_text"] += " " + line

    # Save the final verse after reaching the end of the file.
    save_verse()

    return verses




def clean_usfm_text(raw_text):
    text = raw_text

    # Remove footnotes and cross-reference blocks.
    text = re.sub(
        r"\\(?:f|x)\s+.*?\\(?:f|x)\*",
        "",
        text,
        flags=re.DOTALL
    )

    # Remove word annotations but preserve visible words.
    text = re.sub(
        r'\\\+?w\s*([^|\\]+)\|[^\\]*\\\+?w\*',
        r'\1',
        text
    )

    # Remove Jesus' words formatting.
    text = re.sub(
        r"\\wj\*?",
        "",
        text
    )

    # Remove simple paragraph and poetry markers.
    text = re.sub(
        r"\\(?:p|q\d*|m|b)\b",
        "",
        text
    )

    # Normalize whitespace.
    text = " ".join(text.split())

    return text



if __name__ == "__main__":
    verses = parse_matthew()

    print("Parsed verses:", len(verses))

    # Check Matthew 1:23 and Matthew 5:3–10
    for verse in verses:
        chapter = verse["chapter"]
        number = verse["verse"]

        if (chapter == 1 and number == 23) or (
            chapter == 5 and 3 <= number <= 10
        ):
            print(f"\nMatthew {chapter}:{number}")
            print(verse["clean_text"])

    # Check for leftover USFM markers
    remaining_markers = set()

    for verse in verses:
        markers = re.findall(
            r"\\\+?[a-zA-Z][a-zA-Z0-9]*\*?",
            verse["clean_text"]
        )

        remaining_markers.update(markers)

    print("\nRemaining USFM markers:", sorted(remaining_markers))
