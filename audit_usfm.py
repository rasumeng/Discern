
import re
from collections import Counter

from import_bible import discover_books


def audit_book(path):
    text = path.read_text(encoding="utf-8")

    chapters = re.findall(
        r"(?m)^\\c\s+(\d+)",
        text
    )

    verses = re.findall(
        r"(?m)^\\v\s+(\d+(?:-\d+)?)",
        text
    )

    markers = re.findall(
        r"\\\+?[a-zA-Z][a-zA-Z0-9]*\*?",
        text
    )

    return {
        "chapters": len(chapters),
        "verses": len(verses),
        "bridges": [
            verse for verse in verses
            if "-" in verse
        ],
        "markers": Counter(markers)
    }


if __name__ == "__main__":
    total_chapters = 0
    total_verses = 0
    all_markers = Counter()
    all_bridges = []

    for number, code, path in discover_books():
        result = audit_book(path)

        total_chapters += result["chapters"]
        total_verses += result["verses"]
        all_markers.update(result["markers"])

        for bridge in result["bridges"]:
            all_bridges.append((code, bridge))

        print(
            f"{code}: "
            f"{result['chapters']} chapters, "
            f"{result['verses']} verse markers"
        )

    print("\nTOTAL CHAPTERS:", total_chapters)
    print("TOTAL VERSE MARKERS:", total_verses)
    print("VERSE BRIDGES:", len(all_bridges))
    print("BRIDGE SAMPLES:", all_bridges[:10])

    print("\nMOST COMMON USFM MARKERS:")
    for marker, count in all_markers.most_common(20):
        print(f"{marker}: {count}")
