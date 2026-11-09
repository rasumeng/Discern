import sqlite3
from database import DB_PATH

with sqlite3.connect(DB_PATH) as conn:
    conn.execute(
        """
        UPDATE translations
        SET name = ?, abbreviation = ?
        WHERE abbreviation = ?
        """,
        (
            "World English Bible Protestant Edition",
            "WEBP",
            "WEB"
        )
    )

    row = conn.execute(
        """
        SELECT id, name, abbreviation
        FROM translations
        WHERE abbreviation = ?
        """,
        ("WEBP",)
    ).fetchone()

    print("Translation:", row)
