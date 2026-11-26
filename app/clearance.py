"""Combine Registrar, Library, Accounting and staff decisions into one status per student.

Rule of thumb: FAIL CLOSED. Missing data must never produce a clearance.

Staff decisions (Library and Accounting only):
  - the newest decision per student and office counts; older ones are history
  - a HOLD stays until staff sign off again, whatever the imports say
  - a SIGN-OFF counts only if it is NEWER than the latest import of that office,
    so a fresh file that shows a new debt is never silently overridden
"""
from datetime import datetime

OFFICES = ("REGISTRAR", "LIBRARY", "ACCOUNTING")


def _when(text):
    return datetime.fromisoformat(text)


def _last_imports(conn):
    """When each source was last imported, e.g. {'library': datetime(...)}.
    Compared as real moments in time, never as text, so old and new formats mix safely."""
    latest = {}
    for row in conn.execute("SELECT source, imported_at FROM import_log"):
        moment = _when(row["imported_at"])
        if row["source"] not in latest or moment > latest[row["source"]]:
            latest[row["source"]] = moment
    return latest


def _latest_actions_for(conn, student_id):
    rows = conn.execute(
        """SELECT a.student_id, a.office, a.action, a.reason, a.staff_username, a.created_at
           FROM staff_actions a
           WHERE a.student_id = ?
             AND a.id = (SELECT MAX(b.id) FROM staff_actions b
                         WHERE b.student_id = a.student_id AND b.office = a.office)""", (student_id,))
    return {(r["student_id"], r["office"]): r for r in rows}


def _latest_actions_all(conn):
    rows = conn.execute(
        """SELECT a.student_id, a.office, a.action, a.reason, a.staff_username, a.created_at
           FROM staff_actions a
           WHERE a.id = (SELECT MAX(b.id) FROM staff_actions b
                         WHERE b.student_id = a.student_id AND b.office = a.office)""")
    return {(r["student_id"], r["office"]): r for r in rows}


def _registrar_office(student):
    if student["registrar_status"] == "ENROLLED":
        return {"office": "REGISTRAR", "status": "CLEARED", "reason": "", "amount": ""}
    return {"office": "REGISTRAR", "status": "HOLD",
            "reason": f"Not enrolled: {student['registrar_status']}", "amount": ""}


def _library_office(row, library_imported):
    if row is not None:
        return {"office": "LIBRARY", "status": row["status"], "reason": row["reason"], "amount": row["amount"]}
    if library_imported:       # the Library file was read and this student is not in it
        return {"office": "LIBRARY", "status": "CLEARED", "reason": "No borrower record", "amount": ""}
    return {"office": "LIBRARY", "status": "HOLD", "reason": "Library data not yet imported", "amount": ""}


def _accounting_office(row, accounting_imported):
    if row is not None:
        return {"office": "ACCOUNTING", "status": row["status"], "reason": row["reason"], "amount": row["amount"]}
    if accounting_imported:    # every enrolled student should have an account
        return {"office": "ACCOUNTING", "status": "HOLD", "reason": "No accounting record", "amount": ""}
    return {"office": "ACCOUNTING", "status": "HOLD", "reason": "Accounting data not yet imported", "amount": ""}


def _apply_staff_action(office_status, action, last_import_at):
    if action is None:
        return office_status
    who = {"by": action["staff_username"], "at": action["created_at"]}
    if action["action"] == "HOLD":
        return {**office_status, "status": "HOLD", "reason": f"Staff hold: {action['reason']}", **who}
    # a sign-off must be newer than the latest import; with no import at all it never counts
    if last_import_at is None or _when(action["created_at"]) <= last_import_at:
        return office_status
    note = f": {action['reason']}" if action["reason"] else ""
    return {**office_status, "status": "CLEARED", "reason": f"Signed off by staff{note}", "amount": "", **who}


def _build(student, clearance_rows, last_imports, actions):
    sid = student["student_id"]
    library = _library_office(clearance_rows.get((sid, "LIBRARY")), "library" in last_imports)
    accounting = _accounting_office(clearance_rows.get((sid, "ACCOUNTING")), "accounting" in last_imports)
    offices = [
        _registrar_office(student),
        _apply_staff_action(library, actions.get((sid, "LIBRARY")), last_imports.get("library")),
        _apply_staff_action(accounting, actions.get((sid, "ACCOUNTING")), last_imports.get("accounting")),
    ]
    overall = "CLEARED" if all(o["status"] == "CLEARED" for o in offices) else "HOLD"
    return {"student_id": sid, "overall": overall, "offices": offices}


def compute_student_status(conn, student_id):
    """Return the status of one student, or None if the Registrar does not know them."""
    student = conn.execute("SELECT student_id, registrar_status FROM students WHERE student_id = ?",
                           (student_id,)).fetchone()
    if student is None:
        return None
    rows = {(r["student_id"], r["office"]): r for r in conn.execute(
        "SELECT student_id, office, status, reason, amount FROM clearance WHERE student_id = ?",
        (student_id,))}
    return _build(student, rows, _last_imports(conn), _latest_actions_for(conn, student_id))


def compute_all(conn):
    """Return the status of every student, ordered by student ID."""
    rows = {(r["student_id"], r["office"]): r for r in conn.execute(
        "SELECT student_id, office, status, reason, amount FROM clearance")}
    imports, actions = _last_imports(conn), _latest_actions_all(conn)
    students = conn.execute("SELECT student_id, registrar_status FROM students ORDER BY student_id")
    return [_build(s, rows, imports, actions) for s in students]