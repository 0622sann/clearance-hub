import csv
import json
from pathlib import Path

import pytest

from importers import common as c
from importers.accounting import HEADER, AccountingFileError, map_accounting

ROOT = Path(__file__).resolve().parent.parent
STARTER_CSV = ROOT / "starter_data" / "accounting_balances_2026-11-20.csv"
REGISTRAR = {"2026-00001": {}, "2026-00002": {}, "2026-00003": {}}


def row(student="2026-00001", name="Cruz, Ana", term="1S 2026-2027", assessed="9,200.00",
        paid="9,200.00", balance="0.00", date="2026-09-11"):
    return [student, name, term, assessed, paid, balance, date]


def make_csv(tmp_path, *rows, header=HEADER, name="accounting_balances_2026-11-20.csv"):
    path = tmp_path / name
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(header)
        writer.writerows(rows)
    return path


def codes(result):
    return {r.code for r in result.rejects}


# ---------- the real starter file ----------

def starter_registrar():
    data = json.loads((ROOT / "mock_registrar" / "registrar_students.json").read_text(encoding="utf-8"))
    return {s["student_id"]: s for s in data["students"]}


def test_starter_file_gives_40_accepted_and_2_rejected():
    result = map_accounting(STARTER_CSV, starter_registrar())
    assert len(result.records) == 40
    assert result.rejected_records == 2


def test_starter_file_rejects_have_the_expected_reasons():
    result = map_accounting(STARTER_CSV, starter_registrar())
    by_row = {}
    for r in result.rejects:
        by_row.setdefault(r.record_id, set()).add(r.code)
    assert by_row == {
        "row-42": {c.NOT_IN_REGISTRAR},
        "row-43": {c.DUPLICATE, c.BAD_NUMBER, c.BAD_DATE},
    }


def test_starter_file_flags_three_future_payment_dates_but_accepts_them():
    result = map_accounting(STARTER_CSV, starter_registrar())
    flagged = {w.student_id for w in result.warnings}
    assert flagged == {"2025-81367", "2026-19950", "2023-21256"}
    accepted = {r["student_id"] for r in result.records}
    assert flagged <= accepted
    assert {w.code for w in result.warnings} == {c.FUTURE_PAYMENT_DATE}


def test_starter_file_keeps_the_first_row_of_the_duplicate():
    result = map_accounting(STARTER_CSV, starter_registrar())
    kept = [r for r in result.records if r["student_id"] == "2024-45481"]
    assert len(kept) == 1


# ---------- status rules and cleaning ----------

def test_zero_balance_is_cleared(tmp_path):
    result = map_accounting(make_csv(tmp_path, row()), REGISTRAR)
    assert result.records[0]["status"] == "CLEARED" and result.records[0]["reason"] == ""


def test_positive_balance_is_a_hold(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(balance="1,500.00")), REGISTRAR)
    rec = result.records[0]
    assert rec["status"] == "HOLD" and rec["reason"] == "Balance 1500.00" and rec["amount"] == "1500.00"


def test_thousands_separator_is_cleaned_and_accepted(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(assessed="20,450.50", balance="10,450.50")), REGISTRAR)
    assert not result.rejects
    assert result.records[0]["amount"] == "10450.50"


def test_one_decimal_place_is_formatted_to_two(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(balance="5.5")), REGISTRAR)
    assert result.records[0]["amount"] == "5.50"


def test_empty_payment_date_is_allowed(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(paid="0.00", balance="9,200.00", date="")), REGISTRAR)
    assert len(result.records) == 1 and not result.rejects


# ---------- rejects, one rule at a time ----------

@pytest.mark.parametrize("student", ["2026-1234", "", "20260001", "2026-00001' OR '1'='1", "=cmd|' /C calc'!A0"])
def test_malformed_student_number_is_rejected(tmp_path, student):
    result = map_accounting(make_csv(tmp_path, row(student=student)), REGISTRAR)
    assert not result.records and codes(result) == {c.BAD_STUDENT_ID}


def test_student_not_in_registrar_is_rejected(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(student="2023-55555")), REGISTRAR)
    assert codes(result) == {c.NOT_IN_REGISTRAR}


@pytest.mark.parametrize("column", ["assessed", "paid", "balance"])
@pytest.mark.parametrize("bad", ["abc", "", "1,50", "1.234", "12.5.1", "x"])
def test_non_numeric_amounts_are_rejected(tmp_path, column, bad):
    result = map_accounting(make_csv(tmp_path, row(**{column: bad})), REGISTRAR)
    assert codes(result) == {c.BAD_NUMBER}


@pytest.mark.parametrize("column", ["assessed", "paid", "balance"])
def test_negative_amounts_are_rejected(tmp_path, column):
    result = map_accounting(make_csv(tmp_path, row(**{column: "-5.00"})), REGISTRAR)
    assert codes(result) == {c.NEGATIVE_AMOUNT}


def test_absurdly_large_amount_is_rejected(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(balance="99,999,999.00")), REGISTRAR)
    assert codes(result) == {c.BAD_NUMBER}


@pytest.mark.parametrize("date", ["2026-13-01", "2026-02-30", "11/20/2026", "20261120", "2026-9-1"])
def test_bad_payment_dates_are_rejected(tmp_path, date):
    result = map_accounting(make_csv(tmp_path, row(date=date)), REGISTRAR)
    assert codes(result) == {c.BAD_DATE}


def test_second_row_for_a_student_is_a_duplicate(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(), row(balance="500.00")), REGISTRAR)
    assert len(result.records) == 1 and codes(result) == {c.DUPLICATE}
    assert result.records[0]["status"] == "CLEARED"          # the FIRST row wins


def test_duplicate_of_a_rejected_row_is_not_a_duplicate(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(balance="abc"), row()), REGISTRAR)
    assert len(result.records) == 1 and codes(result) == {c.BAD_NUMBER}


def test_one_row_with_several_problems_is_counted_once(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(paid="abc", balance="x", date="2026-13-01")), REGISTRAR)
    assert len(result.rejects) == 3 and result.rejected_records == 1


@pytest.mark.parametrize("short_or_long", [["2026-00001", "Cruz"], row() + ["extra"]])
def test_row_with_wrong_number_of_columns_is_rejected(tmp_path, short_or_long):
    result = map_accounting(make_csv(tmp_path, short_or_long), REGISTRAR)
    assert not result.records and codes(result) == {c.BAD_ROW}


def test_blank_lines_are_ignored(tmp_path):
    path = make_csv(tmp_path, row())
    with path.open("a", encoding="utf-8") as f:
        f.write("\r\n\r\n")
    result = map_accounting(path, REGISTRAR)
    assert len(result.records) == 1 and not result.rejects


def test_valid_rows_survive_next_to_bad_ones(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(balance="abc"), row(student="2026-00002")), REGISTRAR)
    assert [r["student_id"] for r in result.records] == ["2026-00002"]


# ---------- warnings ----------

def test_payment_after_the_export_date_is_accepted_with_a_warning(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(date="2026-11-23")), REGISTRAR)
    assert len(result.records) == 1 and not result.rejects
    assert [w.code for w in result.warnings] == [c.FUTURE_PAYMENT_DATE]


def test_payment_on_the_export_date_gives_no_warning(tmp_path):
    result = map_accounting(make_csv(tmp_path, row(date="2026-11-20")), REGISTRAR)
    assert not result.warnings


def test_no_warning_when_the_file_name_has_no_date(tmp_path):
    path = make_csv(tmp_path, row(date="2026-11-23"), name="accounting_balances.csv")
    assert not map_accounting(path, REGISTRAR).warnings


# ---------- whole-file problems ----------

@pytest.mark.parametrize("bad_header", [
    ["StudentNo", "Name", "Term", "Assessed", "Paid", "Balance"],
    ["studentno", "name", "term", "assessed", "paid", "balance", "lastpaymentdate"],
    [],
])
def test_wrong_header_is_refused(tmp_path, bad_header):
    with pytest.raises(AccountingFileError):
        map_accounting(make_csv(tmp_path, row(), header=bad_header), REGISTRAR)


def test_empty_file_is_refused(tmp_path):
    path = tmp_path / "accounting_balances_2026-11-20.csv"
    path.write_bytes(b"")
    with pytest.raises(AccountingFileError):
        map_accounting(path, REGISTRAR)


def test_file_that_is_not_utf8_text_is_refused(tmp_path):
    path = tmp_path / "accounting_balances_2026-11-20.csv"
    path.write_bytes(b"\xff\xfe\x00\x01 not text \x80\x81")
    with pytest.raises(AccountingFileError):
        map_accounting(path, REGISTRAR)


def test_file_with_a_byte_order_mark_is_accepted(tmp_path):
    path = make_csv(tmp_path, row())
    path.write_bytes(b"\xef\xbb\xbf" + path.read_bytes())
    assert len(map_accounting(path, REGISTRAR).records) == 1


# ---------- the log ----------

def test_log_marks_rejects_and_warnings_differently(tmp_path):
    path = make_csv(tmp_path, row(student="2026-00001", date="2026-11-23"), row(student="2023-55555"))
    result = map_accounting(path, REGISTRAR)
    log = tmp_path / "logs" / "rejects.csv"
    c.write_reject_log(result.rejects, log, warnings=result.warnings)
    rows = list(csv.DictReader(log.open(newline="", encoding="utf-8")))
    outcomes = {r["reason_code"]: r["outcome"] for r in rows}
    assert outcomes == {c.NOT_IN_REGISTRAR: "REJECTED", c.FUTURE_PAYMENT_DATE: "ACCEPTED_WITH_WARNING"}