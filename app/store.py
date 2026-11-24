"""Writes to the database: the Registrar masterlist and the imported office records."""
from datetime import datetime, timezone

OFFICE_FOR_SOURCE = {"library": "LIBRARY", "accounting": "ACCOUNTING"}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sync_students(conn, students, synced_at=None):
    """Make the students table match the Registrar list (the master record)."""
    if not students:
        # An empty list is far more likely an outage than a Registrar with no students.
        raise ValueError("refusing to sync an empty student list")
    synced_at = synced_at or _now()
    rows = [(s["student_id"], s["last_name"], s["first_name"], s.get("middle_initial"),
             s["program_code"], s.get("year_level"), s.get("email"), s["status"], synced_at)
            for s in students]
    with conn:                                    # one transaction: all or nothing
        conn.executemany(
            """INSERT INTO students (student_id, last_name, first_name, middle_initial,
                                     program_code, year_level, email, registrar_status, synced_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(student_id) DO UPDATE SET
                   last_name = excluded.last_name, first_name = excluded.first_name,
                   middle_initial = excluded.middle_initial, program_code = excluded.program_code,
                   year_level = excluded.year_level, email = excluded.email,
                   registrar_status = excluded.registrar_status, synced_at = excluded.synced_at""",
            rows)
        keep = {row[0] for row in rows}
        current = {r["student_id"] for r in conn.execute("SELECT student_id FROM students")}
        conn.executemany("DELETE FROM students WHERE student_id = ?",
                         [(sid,) for sid in current - keep])


def save_import(conn, manifest, result, imported_at=None):
    """Replace one office's records with a freshly imported file, and log the import.
    All of it happens in ONE transaction: if anything fails, the old data stays."""
    office = OFFICE_FOR_SOURCE[manifest["source"]]
    imported_at = imported_at or _now()
    rows = []
    for record in result.records:
        if record["office"] != office:
            raise ValueError(f"record for {record['office']} in a {manifest['source']} import")
        rows.append((record["student_id"], office, record["status"], record["reason"],
                     record["amount"], record["source_file"], record["imported_at"]))
    with conn:
        conn.execute("DELETE FROM clearance WHERE office = ?", (office,))
        conn.executemany(
            """INSERT INTO clearance (student_id, office, status, reason, amount, source_file, imported_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""", rows)
        conn.execute(
            """INSERT INTO import_log (source, source_file, nonce, imported_at, accepted, rejected, warnings)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (manifest["source"], manifest["file"], manifest["nonce"], imported_at,
             len(result.records), result.rejected_records, len(result.warnings)))