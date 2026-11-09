from pathlib import Path

USFM_DIR = Path(__file__).parent / "data" / "webp_usfm"
MATTHEW = USFM_DIR / "70-MATengwebp.usfm"


def inspect_file():
    text = MATTHEW.read_text(encoding="utf-8")

    lines = text.splitlines()

    print("Total characters:", len(text))
    print("Total lines:", len(lines))

    verse_count = 0
    chapter_count = 0

    for line in lines:
        if line.startswith(r"\v "):
            verse_count += 1

        if line.startswith(r"\c "):
            chapter_count += 1

    print("Verse markers:", verse_count)
    print("Chapter markers:", chapter_count)
    footnote_count = text.count(r"\f ")

    print("Footnotes:", footnote_count)


if __name__ == "__main__":
    inspect_file()
