"""Accounting CSV adapter: maps the Cashier's daily export to the common clearance
record and rejects bad rows with a reason (see docs/mapping_spec.md, section 6)."""
import csv
import re
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from importers import common as c

HEADER = ["StudentNo", "Name", "Term", "Assessed", "Paid", "Balance", "LastPaymentDate"]
AMOUNT_COLUMNS = ("Assessed", "Paid", "Balance")
FILENAME_DATE_RE = re.compile(r"(\d{4}-\d{2}-\d{2})")


class AccountingFileError(Exception):
    """The whole file is unusable (not UTF-8 text, wrong header, or broken CSV)."""


def _export_date(path):
    """The export date is part of the file name, e.g. accounting_balances_2026-11-20.csv."""
    match = FILENAME_DATE_RE.search(path.name)
    if not match:
        return None
    try:
        return c.parse_date(match.group(1), "%Y-%m-%d")
    except ValueError:
        return None


def _amount(fields, column, problems):
    """Return the amount as a Decimal, or None after recording a problem."""
    text = fields[column]
    try:
        value = c.parse_amount(text)
    except ValueError:
        problems.append((c.BAD_NUMBER, f"{column} {text!r} is not a valid amount"))
        return None
    if value < 0:
        problems.append((c.NEGATIVE_AMOUNT, f"{column} {value} is negative"))
        return None
    if value > c.MAX_AMOUNT:
        problems.append((c.BAD_NUMBER, f"{column} is unreasonably large"))
        return None
    return value


def _validate(fields, registrar, accepted_ids, export_date):
    """Return (problems, warnings, parsed). problems/warnings are lists of (code, detail)."""
    problems, warnings, parsed = [], [], {}

    sid = fields["StudentNo"]
    if not c.STUDENT_ID_RE.fullmatch(sid):
        problems.append((c.BAD_STUDENT_ID, f"student number {sid!r} is malformed"))
    elif sid not in registrar:
        problems.append((c.NOT_IN_REGISTRAR, f"{sid} is not in the Registrar masterlist"))
    elif sid in accepted_ids:
        problems.append((c.DUPLICATE, f"{sid} already has a row in this file"))
    parsed["student_id"] = sid

    amounts = {column: _amount(fields, column, problems) for column in AMOUNT_COLUMNS}
    parsed["balance"] = amounts["Balance"]

    paid_on = fields["LastPaymentDate"]
    if paid_on:                                   # an empty date is allowed (nothing paid yet)
        try:
            when = c.parse_date(paid_on, "%Y-%m-%d")
        except ValueError:
            problems.append((c.BAD_DATE, f"LastPaymentDate {paid_on!r} is not a real YYYY-MM-DD date"))
        else:
            if export_date and when > export_date:
                warnings.append((c.FUTURE_PAYMENT_DATE,
                                 f"payment date {paid_on} is after the export date {export_date}"))
    return problems, warnings, parsed


def _to_record(parsed, source_file, imported_at):
    balance = parsed["balance"]
    owes = balance > 0
    return {
        "student_id": parsed["student_id"],
        "office": "ACCOUNTING",
        "status": "HOLD" if owes else "CLEARED",
        "reason": f"Balance {balance:.2f}" if owes else "",
        "amount": f"{balance:.2f}" if owes else "",
        "source_file": source_file,
        "imported_at": imported_at,
    }


def map_accounting(path, registrar, imported_at=None):
    """Map an Accounting CSV file. `registrar` is any dict/set of valid student IDs.
    The caller must have verified the manifest BEFORE calling this."""
    path = Path(path)
    imported_at = imported_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    export_date = _export_date(path)
    result = c.ImportResult()
    accepted_ids = set()

    try:
        with path.open(newline="", encoding="utf-8-sig") as f:
            reader = csv.reader(f)
            header = next(reader, None)
            if header != HEADER:
                raise AccountingFileError("unexpected or missing header row")
            for row in reader:
                line = reader.line_num
                record_id = f"row-{line}"
                if not row:                       # a blank line, nothing to import
                    continue
                if len(row) != len(HEADER):
                    result.rejects.append(c.Reject(path.name, record_id, row[0].strip(), c.BAD_ROW,
                                                   f"expected {len(HEADER)} columns, found {len(row)}"))
                    continue
                fields = {name: value.strip() for name, value in zip(HEADER, row)}
                problems, warnings, parsed = _validate(fields, registrar, accepted_ids, export_date)
                if problems:
                    for code, detail in problems:
                        result.rejects.append(c.Reject(path.name, record_id, fields["StudentNo"], code, detail))
                    continue
                accepted_ids.add(parsed["student_id"])
                result.records.append(_to_record(parsed, path.name, imported_at))
                for code, detail in warnings:
                    result.warnings.append(c.Reject(path.name, record_id, fields["StudentNo"], code, detail))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise AccountingFileError(f"cannot read accounting file: {type(exc).__name__}") from None
    return result