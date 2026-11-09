import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).parent / "data" / "discern.db"

def create_database(db_path=DB_PATH):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)

    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON")

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS books (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                testament TEXT NOT NULL,
                usfm_code TEXT,
                book_order INTEGER
            );

            CREATE UNIQUE INDEX IF NOT EXISTS idx_books_usfm_code
                ON books(usfm_code);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_books_order
                ON books(book_order);

            CREATE TABLE IF NOT EXISTS translations (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                abbreviation TEXT NOT NULL UNIQUE
            );

            CREATE TABLE IF NOT EXISTS verses (
                id INTEGER PRIMARY KEY,
                book_id INTEGER NOT NULL,
                translation_id INTEGER NOT NULL,
                chapter INTEGER NOT NULL CHECK(chapter > 0),
                verse INTEGER NOT NULL CHECK(verse > 0),
                text TEXT NOT NULL,

                FOREIGN KEY (book_id)
                    REFERENCES books(id),
                FOREIGN KEY (translation_id)
                    REFERENCES translations(id),

                UNIQUE (
                    translation_id,
                    book_id,
                    chapter,
                    verse
                )
            );
        """)

    print(f"Database created at: {db_path}")

if __name__ == "__main__":
    create_database()
