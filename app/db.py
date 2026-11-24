"""SQLite connection and schema. Every query in the project uses ? placeholders (R13)."""
import sqlite3

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    student_id       TEXT PRIMARY KEY,
    last_name        TEXT NOT NULL,
    first_name       TEXT NOT NULL,
    middle_initial   TEXT,
    program_code     TEXT NOT NULL,
    year_level       INTEGER,
    email            TEXT,
    registrar_status TEXT NOT NULL,
    synced_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clearance (
    student_id  TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    office      TEXT NOT NULL CHECK (office IN ('LIBRARY', 'ACCOUNTING')),
    status      TEXT NOT NULL CHECK (status IN ('CLEARED', 'HOLD')),
    reason      TEXT NOT NULL DEFAULT '',
    amount      TEXT NOT NULL DEFAULT '',
    source_file TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    PRIMARY KEY (student_id, office)
);

CREATE TABLE IF NOT EXISTS import_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    source      TEXT NOT NULL CHECK (source IN ('library', 'accounting')),
    source_file TEXT NOT NULL,
    nonce       TEXT NOT NULL,
    imported_at TEXT NOT NULL,
    accepted    INTEGER NOT NULL,
    rejected    INTEGER NOT NULL,
    warnings    INTEGER NOT NULL
);
"""


def connect(path):
    """Open the database with foreign keys enforced and rows readable by column name."""
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")      # SQLite ignores foreign keys unless asked
    conn.executescript(SCHEMA)
    return conn