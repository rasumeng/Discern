
import sqlite3

from database import DB_PATH
from import_bible import (
    discover_books,
    inspect_book_metadata,
    normalize_book
)


def seed_books():
    books = discover_books()

    assert len(books) == 66, "Expected exactly 66 books"

    with sqlite3.connect(DB_PATH) as conn:
        for number, code, path in books:
            metadata = inspect_book_metadata(path)
            book = normalize_book(number, metadata)

            assert book["code"] == code

            testament = (
                "Old" if book["testament"] == "OT"
                else "New"
            )

            conn.execute(
                """
                INSERT INTO books
                    (name, testament, usfm_code, book_order)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(usfm_code)
                DO UPDATE SET
                    name = excluded.name,
                    testament = excluded.testament,
                    book_order = excluded.book_order
                """,
                (
                    book["name"],
                    testament,
                    book["code"],
                    book["order"]
                )
            )

        total = conn.execute(
            "SELECT COUNT(*) FROM books"
        ).fetchone()[0]

        assert total == 66, (
            f"Expected 66 database books, found {total}"
        )

        print(f"Successfully seeded {total} books!")

        for row in conn.execute(
            """
            SELECT book_order, name, testament, usfm_code
            FROM books
            WHERE book_order IN (1, 39, 40, 66)
            ORDER BY book_order
            """
        ):
            print(row)


if __name__ == "__main__":
    seed_books()
