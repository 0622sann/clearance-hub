"""Writes to the database: the Registrar masterlist and the imported office records."""
import re
from datetime import datetime, timezone

from app import auth


OFFICE_FOR_SOURCE = {"library": "LIBRARY", "accounting": "ACCOUNTING"}


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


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



# ---------- staff sign-off and hold ----------

STAFF_OFFICES = ("LIBRARY", "ACCOUNTING")      # the Registrar status is the Registrar's own decision
STAFF_ACTIONS = ("HOLD", "SIGNOFF")
SOURCE_OF_OFFICE = {"LIBRARY": "library", "ACCOUNTING": "accounting"}
MAX_REASON = 200
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")


class UnknownStudent(LookupError):
    """The Registrar does not know this student."""


class NothingImportedYet(ValueError):
    """A sign-off needs imported data to override; there is none for this office yet."""


def record_staff_action(conn, student_id, office, action, staff_username, reason=None, now=None):
    """Store one staff decision. Returns its id. History is kept; the newest one counts."""
    if office not in STAFF_OFFICES:
        raise ValueError("staff can act only on LIBRARY or ACCOUNTING")
    if action not in STAFF_ACTIONS:
        raise ValueError("action must be HOLD or SIGNOFF")
    if not isinstance(staff_username, str) or not auth.USERNAME_RE.fullmatch(staff_username):
        raise ValueError("invalid staff username")
    if reason is not None and not isinstance(reason, str):
        raise ValueError("reason must be text")
    text = (reason or "").strip()
    if CONTROL_CHARS.search(text) or len(text) > MAX_REASON:
        raise ValueError(f"reason must be plain text of at most {MAX_REASON} characters")
    if action == "HOLD" and len(text) < 3:
        raise ValueError("a hold needs a reason of at least 3 characters")
    if conn.execute("SELECT 1 FROM students WHERE student_id = ?", (student_id,)).fetchone() is None:
        raise UnknownStudent("unknown student")
    if action == "SIGNOFF":
        imported = conn.execute("SELECT 1 FROM import_log WHERE source = ? LIMIT 1",
                                (SOURCE_OF_OFFICE[office],)).fetchone()
        if imported is None:
            raise NothingImportedYet(f"no {office} data has been imported yet, so there is nothing to sign off")
    stamp = (now.astimezone(timezone.utc).isoformat(timespec="microseconds") if now else _now())
    with conn:
        cursor = conn.execute(
            """INSERT INTO staff_actions (student_id, office, action, reason, staff_username, created_at)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (student_id, office, action, text, staff_username, stamp))
    return cursor.lastrowid