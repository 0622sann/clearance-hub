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



CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash   TEXT NOT NULL,
    role            TEXT NOT NULL CHECK (role IN ('student', 'staff')),
    student_id      TEXT REFERENCES students(student_id) ON DELETE CASCADE,
    office          TEXT CHECK (office IS NULL OR office IN ('LIBRARY', 'ACCOUNTING', 'REGISTRAR')),
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until    TEXT,
    created_at      TEXT NOT NULL,
    CHECK ((role = 'student' AND student_id IS NOT NULL) OR (role = 'staff' AND student_id IS NULL))
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    created_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);


CREATE TABLE IF NOT EXISTS staff_actions (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id     TEXT NOT NULL REFERENCES students(student_id) ON DELETE CASCADE,
    office         TEXT NOT NULL CHECK (office IN ('LIBRARY', 'ACCOUNTING')),
    action         TEXT NOT NULL CHECK (action IN ('HOLD', 'SIGNOFF')),
    reason         TEXT NOT NULL DEFAULT '',
    staff_username TEXT NOT NULL,
    created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_staff_actions_lookup ON staff_actions (student_id, office, id);


"""







def _upgrade(conn):
    """Add columns that older databases do not have yet. Safe to run every time."""
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    if "office" not in columns:     # NULL = unrestricted staff account
        with conn:
            conn.execute("ALTER TABLE users ADD COLUMN office TEXT "
                         "CHECK (office IS NULL OR office IN ('LIBRARY', 'ACCOUNTING', 'REGISTRAR'))")


def connect(path, check_same_thread=True):
    """Open the database with foreign keys enforced and rows readable by column name.
    The web server passes check_same_thread=False: each request has its own connection."""
    conn = sqlite3.connect(str(path), check_same_thread=check_same_thread)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")      # SQLite ignores foreign keys unless asked
    conn.executescript(SCHEMA)
    _upgrade(conn)
    return conn

