import json
import sqlite3
from collections import Counter
from pathlib import Path

import pytest

from app import clearance, db, store
from importers import common as c
from importers.accounting import map_accounting
from importers.library import map_library

ROOT = Path(__file__).resolve().parent.parent
NONCE = "ab" * 16


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    yield connection
    connection.close()


def student(sid="2026-00001", status="ENROLLED", **extra):
    base = {"student_id": sid, "last_name": "Cruz", "first_name": "Ana", "middle_initial": "B",
            "program_code": "IT", "year_level": 2, "email": "ana@dnsc.edu.ph", "status": status}
    base.update(extra)
    return base


def record(sid, office, status="CLEARED", reason="", amount=""):
    return {"student_id": sid, "office": office, "status": status, "reason": reason,
            "amount": amount, "source_file": "f", "imported_at": "2026-11-24T00:00:00+00:00"}


def result_of(*records, rejects=0):
    result = c.ImportResult(records=list(records))
    result.rejects = [c.Reject("f", f"r{i}", "x", c.DUPLICATE, "d") for i in range(rejects)]
    return result


def manifest(source, nonce=NONCE):
    return {"file": f"{source}_test", "source": source, "nonce": nonce}


def load(conn, sid="2026-00001", library=None, accounting=None, status="ENROLLED"):
    """Put one student in the database, optionally with Library/Accounting records."""
    store.sync_students(conn, [student(sid, status)])
    if library is not None:
        store.save_import(conn, manifest("library", "11" * 16), result_of(library))
    if accounting is not None:
        store.save_import(conn, manifest("accounting", "22" * 16), result_of(accounting))


def office(status, name):
    return next(o for o in status["offices"] if o["office"] == name)


# ---------- the database itself ----------

def test_schema_can_be_created_twice(tmp_path):
    db.connect(tmp_path / "t.db").close()
    db.connect(tmp_path / "t.db").close()


def test_foreign_keys_are_enforced(conn):
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_database_refuses_an_invalid_status(conn):
    store.sync_students(conn, [student()])
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO clearance (student_id, office, status, source_file, imported_at) "
                     "VALUES ('2026-00001', 'LIBRARY', 'MAYBE', 'f', 'now')")


def test_database_refuses_a_clearance_for_an_unknown_student(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO clearance (student_id, office, status, source_file, imported_at) "
                     "VALUES ('9999-99999', 'LIBRARY', 'CLEARED', 'f', 'now')")


# ---------- syncing the Registrar list ----------

def test_sync_inserts_students(conn):
    store.sync_students(conn, [student("2026-00001"), student("2026-00002")])
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 2


def test_sync_updates_an_existing_student(conn):
    store.sync_students(conn, [student("2026-00001", "ENROLLED")])
    store.sync_students(conn, [student("2026-00001", "LOA")])
    row = conn.execute("SELECT registrar_status FROM students WHERE student_id = '2026-00001'").fetchone()
    assert row["registrar_status"] == "LOA"


def test_sync_removes_students_the_registrar_no_longer_lists(conn):
    store.sync_students(conn, [student("2026-00001"), student("2026-00002")])
    store.sync_students(conn, [student("2026-00001")])
    ids = [r["student_id"] for r in conn.execute("SELECT student_id FROM students")]
    assert ids == ["2026-00001"]


def test_removing_a_student_also_removes_their_clearance_rows(conn):
    store.sync_students(conn, [student("2026-00001"), student("2026-00002")])
    store.save_import(conn, manifest("library"), result_of(record("2026-00002", "LIBRARY")))
    store.sync_students(conn, [student("2026-00001")])
    assert conn.execute("SELECT COUNT(*) FROM clearance").fetchone()[0] == 0


def test_sync_refuses_an_empty_list_instead_of_wiping_everything(conn):
    store.sync_students(conn, [student()])
    with pytest.raises(ValueError):
        store.sync_students(conn, [])
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 1


def test_sql_in_a_name_is_stored_as_plain_text(conn):
    evil = "Robert'); DROP TABLE students;--"
    store.sync_students(conn, [student(last_name=evil)])
    row = conn.execute("SELECT last_name FROM students").fetchone()
    assert row["last_name"] == evil          # the table still exists and holds it literally


# ---------- saving an import ----------

def test_import_replaces_only_its_own_office(conn):
    store.sync_students(conn, [student("2026-00001"), student("2026-00002")])
    store.save_import(conn, manifest("accounting", "22" * 16), result_of(record("2026-00001", "ACCOUNTING")))
    store.save_import(conn, manifest("library", "11" * 16), result_of(record("2026-00001", "LIBRARY")))
    store.save_import(conn, manifest("library", "33" * 16), result_of(record("2026-00002", "LIBRARY")))
    rows = conn.execute("SELECT student_id, office FROM clearance ORDER BY office, student_id").fetchall()
    assert [(r["student_id"], r["office"]) for r in rows] == [
        ("2026-00001", "ACCOUNTING"), ("2026-00002", "LIBRARY")]


def test_failed_import_leaves_the_old_data_untouched(conn):
    store.sync_students(conn, [student("2026-00001")])
    store.save_import(conn, manifest("library", "11" * 16), result_of(record("2026-00001", "LIBRARY", "HOLD", "x")))
    bad = result_of(record("2026-00001", "LIBRARY"), record("9999-99999", "LIBRARY"))   # unknown student
    with pytest.raises(sqlite3.IntegrityError):
        store.save_import(conn, manifest("library", "44" * 16), bad)
    rows = conn.execute("SELECT status FROM clearance").fetchall()
    assert [r["status"] for r in rows] == ["HOLD"]                       # still the OLD data
    assert conn.execute("SELECT COUNT(*) FROM import_log").fetchone()[0] == 1   # failed run not logged


def test_import_log_records_the_counts(conn):
    store.sync_students(conn, [student()])
    result = result_of(record("2026-00001", "LIBRARY"), rejects=2)
    result.warnings = [c.Reject("f", "r", "x", c.FUTURE_PAYMENT_DATE, "d")]
    store.save_import(conn, manifest("library"), result)
    row = conn.execute("SELECT * FROM import_log").fetchone()
    assert (row["source"], row["nonce"], row["accepted"], row["rejected"], row["warnings"]) == \
           ("library", NONCE, 1, 2, 1)


def test_record_for_the_wrong_office_is_refused(conn):
    store.sync_students(conn, [student()])
    with pytest.raises(ValueError):
        store.save_import(conn, manifest("library"), result_of(record("2026-00001", "ACCOUNTING")))


# ---------- combining the offices ----------

def test_student_cleared_everywhere_is_cleared(conn):
    load(conn, library=record("2026-00001", "LIBRARY"), accounting=record("2026-00001", "ACCOUNTING"))
    assert clearance.compute_student_status(conn, "2026-00001")["overall"] == "CLEARED"


def test_one_hold_makes_the_overall_status_hold(conn):
    load(conn, library=record("2026-00001", "LIBRARY"),
         accounting=record("2026-00001", "ACCOUNTING", "HOLD", "Balance 1500.00", "1500.00"))
    status = clearance.compute_student_status(conn, "2026-00001")
    assert status["overall"] == "HOLD"
    assert office(status, "ACCOUNTING")["reason"] == "Balance 1500.00"
    assert office(status, "LIBRARY")["status"] == "CLEARED"


def test_student_on_leave_is_held_by_the_registrar_even_if_others_clear(conn):
    load(conn, status="LOA", library=record("2026-00001", "LIBRARY"),
         accounting=record("2026-00001", "ACCOUNTING"))
    status = clearance.compute_student_status(conn, "2026-00001")
    assert status["overall"] == "HOLD"
    assert office(status, "REGISTRAR")["reason"] == "Not enrolled: LOA"


def test_no_library_record_is_cleared_once_the_library_file_was_imported(conn):
    store.sync_students(conn, [student("2026-00001"), student("2026-00002")])
    store.save_import(conn, manifest("library"), result_of(record("2026-00002", "LIBRARY")))
    status = clearance.compute_student_status(conn, "2026-00001")
    assert office(status, "LIBRARY") == {"office": "LIBRARY", "status": "CLEARED",
                                         "reason": "No borrower record", "amount": ""}


def test_library_not_imported_yet_is_a_hold_not_a_clearance(conn):
    load(conn, accounting=record("2026-00001", "ACCOUNTING"))
    status = clearance.compute_student_status(conn, "2026-00001")
    assert office(status, "LIBRARY")["status"] == "HOLD"
    assert office(status, "LIBRARY")["reason"] == "Library data not yet imported"
    assert status["overall"] == "HOLD"


def test_no_accounting_record_is_a_hold_even_after_the_import(conn):
    store.sync_students(conn, [student("2026-00001"), student("2026-00002")])
    store.save_import(conn, manifest("accounting"), result_of(record("2026-00002", "ACCOUNTING")))
    status = clearance.compute_student_status(conn, "2026-00001")
    assert office(status, "ACCOUNTING")["reason"] == "No accounting record"


def test_accounting_not_imported_yet_is_a_hold(conn):
    load(conn, library=record("2026-00001", "LIBRARY"))
    status = clearance.compute_student_status(conn, "2026-00001")
    assert office(status, "ACCOUNTING")["reason"] == "Accounting data not yet imported"


def test_empty_database_clears_nobody(conn):
    store.sync_students(conn, [student()])
    assert clearance.compute_student_status(conn, "2026-00001")["overall"] == "HOLD"


def test_unknown_student_gives_none(conn):
    assert clearance.compute_student_status(conn, "9999-99999") is None


@pytest.mark.parametrize("sid", ["2026-00001' OR '1'='1", "'; DROP TABLE students; --", "", "%"])
def test_hostile_student_ids_are_just_unknown(conn, sid):
    store.sync_students(conn, [student()])
    assert clearance.compute_student_status(conn, sid) is None
    assert conn.execute("SELECT COUNT(*) FROM students").fetchone()[0] == 1


def test_compute_all_agrees_with_compute_student_status(conn):
    store.sync_students(conn, [student("2026-00001"), student("2026-00002", "LOA"), student("2026-00003")])
    store.save_import(conn, manifest("library"), result_of(record("2026-00001", "LIBRARY")))
    store.save_import(conn, manifest("accounting"), result_of(
        record("2026-00001", "ACCOUNTING"), record("2026-00003", "ACCOUNTING", "HOLD", "Balance 5.00", "5.00")))
    everyone = clearance.compute_all(conn)
    assert [s["student_id"] for s in everyone] == ["2026-00001", "2026-00002", "2026-00003"]
    for status in everyone:
        assert status == clearance.compute_student_status(conn, status["student_id"])


# ---------- the real starter data, end to end ----------

def test_starter_data_end_to_end(conn):
    data = json.loads((ROOT / "mock_registrar" / "registrar_students.json").read_text(encoding="utf-8"))
    store.sync_students(conn, data["students"])
    registrar = {s["student_id"]: s for s in data["students"]}
    lib = map_library(ROOT / "starter_data" / "library_export_2026-11-20.xml", registrar)
    acc = map_accounting(ROOT / "starter_data" / "accounting_balances_2026-11-20.csv", registrar)
    store.save_import(conn, manifest("library", "11" * 16), lib)
    store.save_import(conn, manifest("accounting", "22" * 16), acc)

    everyone = clearance.compute_all(conn)
    assert len(everyone) == 40
    assert Counter(s["overall"] for s in everyone) == {"HOLD": 29, "CLEARED": 11}

    loa = clearance.compute_student_status(conn, "2025-81367")
    assert loa["overall"] == "HOLD" and office(loa, "REGISTRAR")["reason"] == "Not enrolled: LOA"

    library_seen = {r["student_id"] for r in lib.records}
    absent = [s for s in everyone if s["student_id"] not in library_seen]
    assert len(absent) == 15
    assert all(office(s, "LIBRARY")["reason"] == "No borrower record" for s in absent)