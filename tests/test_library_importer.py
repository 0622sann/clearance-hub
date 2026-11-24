import csv
import json
from pathlib import Path
from xml.sax.saxutils import escape

import pytest

from importers import common as c
from importers.library import LibraryFileError, map_library

ROOT = Path(__file__).resolve().parent.parent
REGISTRAR = {"2026-00001": {}, "2026-00002": {}, "2026-00003": {}}


def borrower(card="LIB-0001", name="DELA CRUZ, Ramil M.", student="2026-00001",
             program="BSIT", date="10/27/2026", books="0", fines="0.00"):
    return (f'<borrower card="{escape(card)}"><name>{escape(name)}</name>'
            f'<studentNo>{escape(student)}</studentNo><program>{escape(program)}</program>'
            f'<yearLevel>3</yearLevel><email>x@dnsc.edu.ph</email>'
            f'<lastBorrowed>{escape(date)}</lastBorrowed><unreturnedBooks>{escape(books)}</unreturnedBooks>'
            f'<unpaidFines>{escape(fines)}</unpaidFines></borrower>')


def make_xml(tmp_path, *borrowers):
    path = tmp_path / "library_test.xml"
    path.write_text('<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<borrowers exported="2026-11-20" branch="Test">' + "".join(borrowers) + '</borrowers>',
                    encoding="utf-8")
    return path


def codes(result):
    return {r.code for r in result.rejects}


# ---------- the real starter file ----------

def starter_registrar():
    data = json.loads((ROOT / "mock_registrar" / "registrar_students.json").read_text(encoding="utf-8"))
    return {s["student_id"]: s for s in data["students"]}


def test_starter_file_gives_25_accepted_and_4_rejected():
    result = map_library(ROOT / "starter_data" / "library_export_2026-11-20.xml", starter_registrar())
    assert len(result.records) == 25
    assert result.rejected_records == 4


def test_starter_file_rejects_have_the_expected_reasons():
    result = map_library(ROOT / "starter_data" / "library_export_2026-11-20.xml", starter_registrar())
    by_card = {}
    for r in result.rejects:
        by_card.setdefault(r.record_id, set()).add(r.code)
    assert by_card == {
        "LIB-0026": {c.BAD_NAME_FORMAT, c.NOT_IN_REGISTRAR},
        "LIB-0027": {c.BAD_STUDENT_ID},
        "LIB-0028": {c.BAD_DATE, c.NOT_IN_REGISTRAR, c.UNKNOWN_PROGRAM},
        "LIB-0029": {c.DUPLICATE, c.NEGATIVE_AMOUNT},
    }


def test_starter_file_keeps_the_first_card_of_a_duplicate():
    result = map_library(ROOT / "starter_data" / "library_export_2026-11-20.xml", starter_registrar())
    kept = [r for r in result.records if r["student_id"] == "2023-59928"]
    assert len(kept) == 1 and kept[0]["status"] == "CLEARED"


# ---------- status rules ----------

def test_clean_borrower_is_cleared(tmp_path):
    result = map_library(make_xml(tmp_path, borrower()), REGISTRAR)
    assert result.records[0]["status"] == "CLEARED" and result.records[0]["reason"] == ""


def test_unreturned_books_cause_a_hold(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(books="2")), REGISTRAR)
    assert result.records[0]["status"] == "HOLD"
    assert result.records[0]["reason"] == "2 unreturned books"


def test_one_book_uses_the_singular(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(books="1")), REGISTRAR)
    assert result.records[0]["reason"] == "1 unreturned book"


def test_unpaid_fines_cause_a_hold(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(fines="40.5")), REGISTRAR)
    assert result.records[0]["status"] == "HOLD"
    assert result.records[0]["reason"] == "Unpaid fines 40.50"
    assert result.records[0]["amount"] == "40.50"


def test_books_and_fines_both_appear_in_the_reason(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(books="1", fines="10.00")), REGISTRAR)
    assert result.records[0]["reason"] == "1 unreturned book; Unpaid fines 10.00"


# ---------- rejects, one rule at a time ----------

@pytest.mark.parametrize("name", ["PASCUAL Ramil", "dela cruz, ramil m.", "CRUZ, Ella", "", "<script>alert(1)</script>"])
def test_bad_name_format_is_rejected(tmp_path, name):
    result = map_library(make_xml(tmp_path, borrower(name=name)), REGISTRAR)
    assert not result.records and codes(result) == {c.BAD_NAME_FORMAT}


@pytest.mark.parametrize("student", ["2026-1234", "20260001", "", "2026-00001' OR '1'='1", "ABCD-12345"])
def test_malformed_student_number_is_rejected(tmp_path, student):
    result = map_library(make_xml(tmp_path, borrower(student=student)), REGISTRAR)
    assert not result.records and codes(result) == {c.BAD_STUDENT_ID}


def test_student_not_in_registrar_is_rejected(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(student="2024-99999")), REGISTRAR)
    assert codes(result) == {c.NOT_IN_REGISTRAR}


def test_unknown_program_is_rejected(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(program="BSHM")), REGISTRAR)
    assert codes(result) == {c.UNKNOWN_PROGRAM}


@pytest.mark.parametrize("date", ["31/09/2026", "02/30/2026", "9/5/2026", "2026-10-27", "", "13/01/2026"])
def test_bad_dates_are_rejected(tmp_path, date):
    result = map_library(make_xml(tmp_path, borrower(date=date)), REGISTRAR)
    assert codes(result) == {c.BAD_DATE}


def test_negative_fine_is_rejected(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(fines="-5.00")), REGISTRAR)
    assert codes(result) == {c.NEGATIVE_AMOUNT}


@pytest.mark.parametrize("fines", ["abc", "", "1.234", "99999999"])
def test_non_numeric_or_absurd_fine_is_rejected(tmp_path, fines):
    result = map_library(make_xml(tmp_path, borrower(fines=fines)), REGISTRAR)
    assert codes(result) == {c.BAD_NUMBER}


@pytest.mark.parametrize("books", ["-1", "two", "", "1.5", "99999"])
def test_bad_book_count_is_rejected(tmp_path, books):
    result = map_library(make_xml(tmp_path, borrower(books=books)), REGISTRAR)
    assert codes(result) == {c.BAD_NUMBER}


def test_second_card_for_a_student_is_a_duplicate(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(card="LIB-0001"), borrower(card="LIB-0002")), REGISTRAR)
    assert [r["student_id"] for r in result.records] == ["2026-00001"]
    assert codes(result) == {c.DUPLICATE}


def test_duplicate_of_a_rejected_card_is_not_a_duplicate(tmp_path):
    bad_first = borrower(card="LIB-0001", name="nope")
    good_second = borrower(card="LIB-0002")
    result = map_library(make_xml(tmp_path, bad_first, good_second), REGISTRAR)
    assert len(result.records) == 1 and result.records[0]["student_id"] == "2026-00001"


def test_one_record_with_several_problems_is_counted_once(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(name="x", program="BSHM", date="31/09/2026")), REGISTRAR)
    assert len(result.rejects) == 3 and result.rejected_records == 1


def test_valid_records_survive_next_to_bad_ones(tmp_path):
    xml = make_xml(tmp_path, borrower(card="A", name="bad"), borrower(card="B", student="2026-00002"))
    result = map_library(xml, REGISTRAR)
    assert [r["student_id"] for r in result.records] == ["2026-00002"]


# ---------- whole-file problems and XML safety ----------

def test_xml_entity_attack_is_refused(tmp_path):
    path = tmp_path / "bomb.xml"
    path.write_text('<?xml version="1.0"?><!DOCTYPE b [<!ENTITY a "boom">]><borrowers>&a;</borrowers>',
                    encoding="utf-8")
    with pytest.raises(LibraryFileError):
        map_library(path, REGISTRAR)


def test_external_entity_attack_is_refused(tmp_path):
    secret = tmp_path / "secret.txt"
    secret.write_text("top secret", encoding="utf-8")
    path = tmp_path / "xxe.xml"
    path.write_text(f'<?xml version="1.0"?><!DOCTYPE b [<!ENTITY x SYSTEM "{secret.as_uri()}">]>'
                    '<borrowers>&x;</borrowers>', encoding="utf-8")
    with pytest.raises(LibraryFileError):
        map_library(path, REGISTRAR)


def test_file_that_is_not_xml_is_refused(tmp_path):
    path = tmp_path / "junk.xml"
    path.write_text("this is not xml <<<", encoding="utf-8")
    with pytest.raises(LibraryFileError):
        map_library(path, REGISTRAR)


def test_wrong_root_element_is_refused(tmp_path):
    path = tmp_path / "wrong.xml"
    path.write_text("<students></students>", encoding="utf-8")
    with pytest.raises(LibraryFileError):
        map_library(path, REGISTRAR)


# ---------- reject log ----------

def test_reject_log_has_a_reason_for_every_reject(tmp_path):
    result = map_library(make_xml(tmp_path, borrower(name="x", program="BSHM")), REGISTRAR)
    log = tmp_path / "logs" / "rejects.csv"
    c.write_reject_log(result.rejects, log)
    rows = list(csv.DictReader(log.open(newline="", encoding="utf-8")))
    assert {r["reason_code"] for r in rows} == {c.BAD_NAME_FORMAT, c.UNKNOWN_PROGRAM}
    assert all(r["record_id"] == "LIB-0001" and r["detail"] for r in rows)


def test_reject_log_neutralises_spreadsheet_formulas(tmp_path):
    reject = c.Reject("f.xml", "LIB-1", "=HYPERLINK(\"http://evil\")", c.BAD_STUDENT_ID, "+cmd|' /C calc'!A0")
    log = tmp_path / "rejects.csv"
    c.write_reject_log([reject], log)
    row = list(csv.DictReader(log.open(newline="", encoding="utf-8")))[0]
    assert row["student_id"].startswith("'=") and row["detail"].startswith("'+")


def test_reject_log_appends_and_writes_the_header_once(tmp_path):
    log = tmp_path / "rejects.csv"
    reject = c.Reject("f.xml", "LIB-1", "2026-00001", c.DUPLICATE, "dup")
    c.write_reject_log([reject], log)
    c.write_reject_log([reject], log)
    lines = log.read_text(encoding="utf-8").splitlines()
    assert lines[0].startswith("rejected_at") and len(lines) == 3