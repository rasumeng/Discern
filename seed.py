import sqlite3
from database import DB_PATH, create_database

def seed_database():
    create_database()

    with sqlite3.connect(DB_PATH) as conn:
        conn.execute("PRAGMA foreign_keys = ON")

        # Insert a Bible translation.
        conn.execute("""
            INSERT OR IGNORE INTO translations
            (id, name, abbreviation)
            VALUES (?, ?, ?)
        """, (1, "World English Bible", "WEB"))

        # Insert our first book.
        conn.execute("""
            INSERT OR IGNORE INTO books
            (id, name, testament)
            VALUES (?, ?, ?)
        """, (1, "Genesis", "Old"))

        # Sample WEB verses.
        verses = [
            (1, 1, 1, 1, "In the beginning, God created the heavens and the earth."),
            (1, 1, 1, 2, "The earth was formless and empty. Darkness was on the surface of the deep and God's Spirit was hovering over the surface of the waters."),
            (1, 1, 1, 3, 'God said, "Let there be light," and there was light.'),
        ]

        conn.executemany("""
            INSERT OR IGNORE INTO verses
            (book_id, translation_id, chapter, verse, text)
            VALUES (?, ?, ?, ?, ?)
        """, verses)

    print("Scripture inserted successfully!")

if __name__ == "__main__":
    seed_database()
