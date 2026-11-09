import sqlite3
from database import DB_PATH

def get_passage(book, chapter, start_verse, end_verse, translation="WEBP"):
    with sqlite3.connect(DB_PATH) as conn:
        conn.row_factory = sqlite3.Row

        rows = conn.execute("""
            SELECT
                books.name AS book,
                verses.chapter,
                verses.verse,
                verses.text
            FROM verses
            JOIN books
                ON verses.book_id = books.id
            JOIN translations
                ON verses.translation_id = translations.id
            WHERE books.name = ?
                AND verses.chapter = ?
                AND verses.verse BETWEEN ? AND ?
                AND translations.abbreviation = ?
            ORDER BY verses.verse
        """, (
            book,
            chapter,
            start_verse,
            end_verse,
            translation
        )).fetchall()

    return [dict(row) for row in rows]

if __name__ == "__main__":
    passage = get_passage("Genesis", 1, 1, 3)

    for verse in passage:
        print(
            f"{verse['book']} "
            f"{verse['chapter']}:{verse['verse']} "
            f"{verse['text']}"
        )