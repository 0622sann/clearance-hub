"""Library XML adapter: maps the Library export to the common clearance record
and rejects bad records with a reason (see docs/mapping_spec.md, section 4)."""
import re
from datetime import datetime, timezone
from pathlib import Path
from xml.etree.ElementTree import ParseError

from defusedxml import DefusedXmlException
from defusedxml import ElementTree as SafeET

from importers import common as c

PROGRAM_MAP = {"BSCRIM": "CRIM", "BSED-MATH": "EDMATH", "BSIT": "IT", "BSIS": "IS", "BSA": "AGRI"}
NAME_RE = re.compile(r"[A-ZÑ][A-ZÑ' -]*, [A-Za-zÑñ][A-Za-zÑñ'. -]* [A-Z]\.")
COUNT_RE = re.compile(r"\d{1,4}")
FIELDS = ("name", "studentNo", "program", "lastBorrowed", "unreturnedBooks", "unpaidFines")


class LibraryFileError(Exception):
    """The whole file is unusable (not XML, wrong structure, or a forbidden XML feature)."""


def _load(path):
    try:
        root = SafeET.parse(str(path)).getroot()
    except (ParseError, DefusedXmlException) as exc:
        raise LibraryFileError(f"cannot read library file: {type(exc).__name__}") from None
    if root.tag != "borrowers":
        raise LibraryFileError("unexpected root element")
    return root


def _validate(fields, registrar, accepted_ids):
    """Return (problems, parsed). problems is a list of (reason_code, detail)."""
    problems, parsed = [], {}

    sid = fields["studentNo"]
    if not c.STUDENT_ID_RE.fullmatch(sid):
        problems.append((c.BAD_STUDENT_ID, f"student number {sid!r} is malformed"))
    elif sid not in registrar:
        problems.append((c.NOT_IN_REGISTRAR, f"{sid} is not in the Registrar masterlist"))
    elif sid in accepted_ids:
        problems.append((c.DUPLICATE, f"{sid} already has a card in this file"))
    parsed["student_id"] = sid

    if not NAME_RE.fullmatch(fields["name"]):
        problems.append((c.BAD_NAME_FORMAT, f"name {fields['name']!r} is not 'LAST, First M.'"))

    if fields["program"] not in PROGRAM_MAP:
        problems.append((c.UNKNOWN_PROGRAM, f"program {fields['program']!r} is not recognised"))

    try:
        c.parse_date(fields["lastBorrowed"], "%m/%d/%Y")
    except ValueError:
        problems.append((c.BAD_DATE, f"lastBorrowed {fields['lastBorrowed']!r} is not a real MM/DD/YYYY date"))

    if COUNT_RE.fullmatch(fields["unreturnedBooks"]):
        parsed["books"] = int(fields["unreturnedBooks"])
    else:
        problems.append((c.BAD_NUMBER, f"unreturnedBooks {fields['unreturnedBooks']!r} is not a whole number"))

    try:
        fines = c.parse_amount(fields["unpaidFines"])
    except ValueError:
        problems.append((c.BAD_NUMBER, f"unpaidFines {fields['unpaidFines']!r} is not a number"))
    else:
        if fines < 0:
            problems.append((c.NEGATIVE_AMOUNT, f"unpaidFines {fines} is negative"))
        elif fines > c.MAX_AMOUNT:
            problems.append((c.BAD_NUMBER, "unpaidFines is unreasonably large"))
        else:
            parsed["fines"] = fines
    return problems, parsed


def _to_record(parsed, source_file, imported_at):
    books, fines = parsed["books"], parsed["fines"]
    reasons = []
    if books > 0:
        reasons.append(f"{books} unreturned book" + ("" if books == 1 else "s"))
    if fines > 0:
        reasons.append(f"Unpaid fines {fines:.2f}")
    return {
        "student_id": parsed["student_id"],
        "office": "LIBRARY",
        "status": "HOLD" if reasons else "CLEARED",
        "reason": "; ".join(reasons),
        "amount": f"{fines:.2f}" if fines > 0 else "",
        "source_file": source_file,
        "imported_at": imported_at,
    }


def map_library(path, registrar, imported_at=None):
    """Map a Library XML file. `registrar` is any dict/set of valid student IDs.
    The caller must have verified the manifest BEFORE calling this."""
    path = Path(path)
    root = _load(path)
    imported_at = imported_at or datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = c.ImportResult()
    accepted_ids = set()

    for position, borrower in enumerate(root.findall("borrower"), start=1):
        record_id = borrower.get("card") or f"row-{position}"
        fields = {tag: (borrower.findtext(tag) or "").strip() for tag in FIELDS}
        problems, parsed = _validate(fields, registrar, accepted_ids)
        if problems:
            for code, detail in problems:
                result.rejects.append(c.Reject(path.name, record_id, fields["studentNo"], code, detail))
            continue
        accepted_ids.add(parsed["student_id"])
        result.records.append(_to_record(parsed, path.name, imported_at))
    return result