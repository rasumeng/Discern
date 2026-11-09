
import sqlite3
from database import DB_PATH


def migrate_books():
    with sqlite3.connect(DB_PATH) as conn:
        columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(books)")
        }

        if "usfm_code" not in columns:
            conn.execute(
                "ALTER TABLE books ADD COLUMN usfm_code TEXT"
            )

        if "book_order" not in columns:
            conn.execute(
                "ALTER TABLE books ADD COLUMN book_order INTEGER"
            )

        # Update the Genesis record we previously seeded.
        conn.execute(
            """
            UPDATE books
            SET usfm_code = ?, book_order = ?
            WHERE name = ?
            """,
            ("GEN", 1, "Genesis")
        )

        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_books_usfm_code
            ON books(usfm_code)
            """
        )

        conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS
                idx_books_order
            ON books(book_order)
            """
        )

        print("Books table migration complete!")

        for row in conn.execute(
            """
            SELECT id, name, testament, usfm_code, book_order
            FROM books
            ORDER BY book_order
            """
        ):
            print(row)


if __name__ == "__main__":
    migrate_books()
