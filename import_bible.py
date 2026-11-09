
from pathlib import Path
import re

USFM_DIR = Path(__file__).parent / "data" / "webp_usfm"


def discover_books():
    books = []

    for path in USFM_DIR.glob("*.usfm"):
        match = re.fullmatch(
            r"(\d+)-([A-Z0-9]{3})engwebp\.usfm",
            path.name
        )

        if not match:
            continue

        file_number = int(match.group(1))
        book_code = match.group(2)

        # The 66 biblical books in this WEBP package.
        if 2 <= file_number <= 40 or 70 <= file_number <= 96:
            books.append((file_number, book_code, path))

    books.sort(key=lambda book: book[0])

    return books


def inspect_book_metadata(path):
    metadata = {}

    with path.open("r", encoding="utf-8") as file:
        for line in file:
            if line.startswith(r"\id "):
                metadata["id"] = line[4:].strip().split()[0]

            elif line.startswith(r"\h "):
                metadata["name"] = line[3:].strip()

            elif line.startswith(r"\toc2 "):
                metadata["short_name"] = line[6:].strip()

            if len(metadata) == 3:
                break

    return metadata


def normalize_book(file_number, metadata):
    if 2 <= file_number <= 40:
        book_order = file_number - 1
        testament = "OT"

    elif 70 <= file_number <= 96:
        book_order = file_number - 30
        testament = "NT"

    else:
        raise ValueError(f"Unexpected book number: {file_number}")

    return {
        "code": metadata["id"],
        "name": metadata["name"],
        "short_name": metadata.get("short_name", metadata["name"]),
        "order": book_order,
        "testament": testament
    }

if __name__ == "__main__":
    books = discover_books()

    print("Biblical books discovered:", len(books))

    for number, code, path in books:
        print(f"{number:>3}  {code}  {path.name}")

    assert len(books) == 66, (
        f"Expected 66 books, found {len(books)}"
    )

    print("\nBook metadata samples:")

    for number, code, path in books[:3]:
        metadata = inspect_book_metadata(path)
        print(code, metadata)

    print("\nNormalized books:")

    for number, code, path in [books[0], books[39], books[-1]]:
        metadata = inspect_book_metadata(path)
        book = normalize_book(number, metadata)

        assert book["code"] == code
        print(book)