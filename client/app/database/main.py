import sqlite3

from app.core.constants import DB_PATH, DB_SAVE_PATH

connection = sqlite3.connect(DB_SAVE_PATH)


def init_db(conn) -> None:
    schema = ""
    with open(DB_PATH / "sql.schema", 'r') as file:
        schema = file.read()
        file.close()

    conn.executescript(schema)
    lesson_columns = {
        row[1] for row in conn.execute("PRAGMA table_info(lessons)").fetchall()
    }
    if "marked" not in lesson_columns:
        conn.execute(
            "ALTER TABLE lessons ADD COLUMN marked INTEGER NOT NULL DEFAULT 0"
        )
    conn.commit()
