"""Combine Registrar, Library and Accounting into one status per student.

Rule of thumb: FAIL CLOSED. Missing data must never produce a clearance.
"""

OFFICES = ("REGISTRAR", "LIBRARY", "ACCOUNTING")


def _imported(conn, source):
    row = conn.execute("SELECT 1 FROM import_log WHERE source = ? LIMIT 1", (source,)).fetchone()
    return row is not None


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


def _build(student, clearance_rows, library_imported, accounting_imported):
    offices = [
        _registrar_office(student),
        _library_office(clearance_rows.get((student["student_id"], "LIBRARY")), library_imported),
        _accounting_office(clearance_rows.get((student["student_id"], "ACCOUNTING")), accounting_imported),
    ]
    overall = "CLEARED" if all(o["status"] == "CLEARED" for o in offices) else "HOLD"
    return {"student_id": student["student_id"], "overall": overall, "offices": offices}


def compute_student_status(conn, student_id):
    """Return the status of one student, or None if the Registrar does not know them."""
    student = conn.execute("SELECT student_id, registrar_status FROM students WHERE student_id = ?",
                           (student_id,)).fetchone()
    if student is None:
        return None
    rows = {(r["student_id"], r["office"]): r for r in conn.execute(
        "SELECT student_id, office, status, reason, amount FROM clearance WHERE student_id = ?",
        (student_id,))}
    return _build(student, rows, _imported(conn, "library"), _imported(conn, "accounting"))


def compute_all(conn):
    """Return the status of every student, ordered by student ID."""
    rows = {(r["student_id"], r["office"]): r for r in conn.execute(
        "SELECT student_id, office, status, reason, amount FROM clearance")}
    library, accounting = _imported(conn, "library"), _imported(conn, "accounting")
    students = conn.execute("SELECT student_id, registrar_status FROM students ORDER BY student_id")
    return [_build(s, rows, library, accounting) for s in students]