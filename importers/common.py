"""Shared helpers for the importers: reason codes, validators, reject log."""
import csv
import re
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from pathlib import Path

STUDENT_ID_RE = re.compile(r"\d{4}-\d{5}")
AMOUNT_RE = re.compile(r"-?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?")
DATE_PATTERNS = {
    "%m/%d/%Y": re.compile(r"\d{2}/\d{2}/\d{4}"),
    "%Y-%m-%d": re.compile(r"\d{4}-\d{2}-\d{2}"),
}
MAX_AMOUNT = Decimal("1000000")

# Reason codes used in the reject log (see docs/mapping_spec.md)
BAD_STUDENT_ID = "BAD_STUDENT_ID"
NOT_IN_REGISTRAR = "NOT_IN_REGISTRAR"
BAD_NAME_FORMAT = "BAD_NAME_FORMAT"
UNKNOWN_PROGRAM = "UNKNOWN_PROGRAM"
BAD_DATE = "BAD_DATE"
BAD_NUMBER = "BAD_NUMBER"
NEGATIVE_AMOUNT = "NEGATIVE_AMOUNT"
DUPLICATE = "DUPLICATE"
BAD_ROW = "BAD_ROW"
FUTURE_PAYMENT_DATE = "FUTURE_PAYMENT_DATE"   # a warning, not a reject

@dataclass(frozen=True)
class Reject:
    source_file: str
    record_id: str
    student_id: str
    code: str
    detail: str


@dataclass
class ImportResult:
    records: list = field(default_factory=list)
    rejects: list = field(default_factory=list)
    warnings: list = field(default_factory=list)   # accepted, but worth a look

    @property
    def rejected_records(self):
        """Number of distinct records rejected (one record can have several reasons)."""
        return len({r.record_id for r in self.rejects})


def parse_amount(text):
    """'10,450.50' -> Decimal('10450.50'). Raises ValueError for anything else."""
    if not AMOUNT_RE.fullmatch(text):
        raise ValueError("not a valid amount")
    return Decimal(text.replace(",", ""))


def parse_date(text, fmt):
    """Strict date: right shape AND a real calendar date. Raises ValueError otherwise."""
    if not DATE_PATTERNS[fmt].fullmatch(text):
        raise ValueError("not a valid date")
    return datetime.strptime(text, fmt).date()


def _clean(value):
    """Make untrusted text safe to store in the log file."""
    text = re.sub(r"[\x00-\x1f\x7f]", " ", str(value))[:200]
    if text[:1] in ("=", "+", "-", "@"):
        text = "'" + text          # stops spreadsheet formula injection
    return text


def write_reject_log(rejects, path, warnings=()):
    """Append rejects (and warnings) to a CSV log: one line per problem, with a reason."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    is_new = not path.exists()
    stamp = datetime.now().astimezone().isoformat(timespec="seconds")
    with path.open("a", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        if is_new:
            writer.writerow(["rejected_at", "source_file", "record_id", "student_id",
                             "reason_code", "detail", "outcome"])
        for outcome, items in (("REJECTED", rejects), ("ACCEPTED_WITH_WARNING", warnings)):
            for r in items:
                writer.writerow([stamp, _clean(r.source_file), _clean(r.record_id),
                                 _clean(r.student_id), r.code, _clean(r.detail), outcome])