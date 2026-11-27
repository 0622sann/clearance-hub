"""The Registrar report (R10) with masked student IDs (R16).

A report may be posted or shared, so it carries the minimum: a masked ID, program,
year level and statuses. No names, e-mails, reasons or amounts.
"""
import csv
import io
import re

from app import clearance

COLUMNS = ["student_id", "program", "year_level", "overall", "registrar", "library", "accounting"]
_ID_RE = re.compile(r"(\d{4})-(\d{3})(\d{2})")


def mask_student_id(student_id):
    """2026-29417 -> 2026-***17. Anything unexpected is hidden completely."""
    match = _ID_RE.fullmatch(student_id) if isinstance(student_id, str) else None
    if not match:
        return "****-*****"
    return f"{match.group(1)}-***{match.group(3)}"


def csv_safe(value):
    """Make a cell safe to open in a spreadsheet (no formulas, no control characters)."""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value))
    return "'" + text if text.lstrip()[:1] in ("=", "+", "-", "@") else text


def build_rows(conn):
    meta = {r["student_id"]: r for r in conn.execute("SELECT student_id, program_code, year_level FROM students")}
    rows = []
    for item in clearance.compute_all(conn):
        offices = {o["office"]: o["status"] for o in item["offices"]}
        info = meta[item["student_id"]]
        rows.append({
            "student_id": mask_student_id(item["student_id"]),
            "program": info["program_code"],
            "year_level": info["year_level"],
            "overall": item["overall"],
            "registrar": offices["REGISTRAR"],
            "library": offices["LIBRARY"],
            "accounting": offices["ACCOUNTING"],
        })
    # Sort by what is SHOWN only. Sorting by the real ID would leak the hidden digits through the order.
    rows.sort(key=lambda row: tuple(str(row[column]) for column in COLUMNS))
    return rows


def to_csv(rows):
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(COLUMNS)
    for row in rows:
        writer.writerow([csv_safe(row[column]) for column in COLUMNS])
    return buffer.getvalue()