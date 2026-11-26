import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app import clearance, db, store
from importers import common as c

T_IMPORT = datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)
STAMP_IMPORT = T_IMPORT.isoformat(timespec="seconds")


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    store.sync_students(connection, [
        {"student_id": "2026-00001", "last_name": "Cruz", "first_name": "Ana", "program_code": "IT", "status": "ENROLLED"},
        {"student_id": "2026-00002", "last_name": "Reyes", "first_name": "Ben", "program_code": "IS", "status": "ENROLLED"},
        {"student_id": "2026-00003", "last_name": "Lim", "first_name": "Cy", "program_code": "IT", "status": "LOA"},
    ])
    yield connection
    connection.close()


def record(sid, office, status="CLEARED", reason="", amount=""):
    return {"student_id": sid, "office": office, "status": status, "reason": reason,
            "amount": amount, "source_file": "f", "imported_at": STAMP_IMPORT}


def do_import(conn, source, *records, at=T_IMPORT, nonce=None):
    office = store.OFFICE_FOR_SOURCE[source]
    result = c.ImportResult(records=[r for r in records if r["office"] == office])
    manifest = {"file": f"{source}.f", "source": source, "nonce": nonce or (source[:2] * 16)}
    store.save_import(conn, manifest, result, imported_at=at.isoformat(timespec="seconds"))


def setup_both(conn, library_status="CLEARED", accounting_status="HOLD"):
    do_import(conn, "library", record("2026-00001", "LIBRARY", library_status, "1 unreturned book" if library_status == "HOLD" else ""))
    do_import(conn, "accounting", record("2026-00001", "ACCOUNTING", accounting_status,
                                         "Balance 1500.00" if accounting_status == "HOLD" else "", "1500.00" if accounting_status == "HOLD" else ""))


def act(conn, action, office="ACCOUNTING", sid="2026-00001", reason=None, minutes=5, who="staff"):
    return store.record_staff_action(conn, sid, office, action, who, reason, now=T_IMPORT + timedelta(minutes=minutes))


def office(status, name):
    return next(o for o in status["offices"] if o["office"] == name)


def status_of(conn, sid="2026-00001"):
    return clearance.compute_student_status(conn, sid)


# ---------- recording an action ----------

@pytest.mark.parametrize("reason", [None, "", "   ", "ab"])
def test_a_hold_needs_a_real_reason(conn, reason):
    with pytest.raises(ValueError):
        act(conn, "HOLD", reason=reason)


@pytest.mark.parametrize("reason", ["line\nbreak", "null\x00byte", "tab\there", "x" * 201])
def test_reasons_with_control_characters_or_too_long_are_rejected(conn, reason):
    with pytest.raises(ValueError):
        act(conn, "HOLD", reason=reason)


@pytest.mark.parametrize("office_name", ["REGISTRAR", "FINANCE", "", None, "library"])
def test_staff_can_act_only_on_library_or_accounting(conn, office_name):
    with pytest.raises(ValueError):
        act(conn, "HOLD", office=office_name, reason="a valid reason")


@pytest.mark.parametrize("action", ["DELETE", "hold", "", None, "CLEARED"])
def test_unknown_actions_are_rejected(conn, action):
    with pytest.raises(ValueError):
        act(conn, action, reason="a valid reason")


@pytest.mark.parametrize("who", ["", "a b", "x" * 40, None, "staff'; --"])
def test_invalid_staff_usernames_are_rejected(conn, who):
    with pytest.raises(ValueError):
        act(conn, "HOLD", reason="a valid reason", who=who)


def test_a_non_text_reason_is_rejected(conn):
    with pytest.raises(ValueError):
        act(conn, "HOLD", reason=12345)


def test_an_unknown_student_is_reported_as_unknown(conn):
    with pytest.raises(store.UnknownStudent):
        act(conn, "HOLD", sid="9999-99999", reason="a valid reason")


def test_a_hold_can_be_placed_before_anything_was_imported(conn):
    assert act(conn, "HOLD", reason="missing clearance form") > 0


def test_a_sign_off_is_refused_while_nothing_has_been_imported(conn):
    with pytest.raises(store.NothingImportedYet):
        act(conn, "SIGNOFF")


def test_a_sign_off_needs_an_import_for_that_office_specifically(conn):
    do_import(conn, "library", record("2026-00001", "LIBRARY"))
    act(conn, "SIGNOFF", office="LIBRARY")
    with pytest.raises(store.NothingImportedYet):
        act(conn, "SIGNOFF", office="ACCOUNTING")


def test_sql_in_a_reason_is_stored_as_plain_text(conn):
    evil = "x'); DROP TABLE staff_actions;--"
    act(conn, "HOLD", reason=evil)
    assert conn.execute("SELECT reason FROM staff_actions").fetchone()[0] == evil


def test_the_database_refuses_an_invalid_action_directly(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO staff_actions (student_id, office, action, staff_username, created_at) "
                     "VALUES ('2026-00001', 'LIBRARY', 'MAYBE', 'staff', 'now')")


# ---------- holds ----------

def test_a_hold_turns_a_cleared_office_into_a_hold(conn):
    setup_both(conn, accounting_status="CLEARED")
    assert status_of(conn)["overall"] == "CLEARED"
    act(conn, "HOLD", office="LIBRARY", reason="book damaged, pending review")
    status = status_of(conn)
    assert status["overall"] == "HOLD"
    assert office(status, "LIBRARY")["status"] == "HOLD"
    assert office(status, "LIBRARY")["reason"] == "Staff hold: book damaged, pending review"
    assert office(status, "LIBRARY")["by"] == "staff"


def test_a_hold_survives_a_newer_import_that_says_cleared(conn):
    setup_both(conn, accounting_status="CLEARED")
    act(conn, "HOLD", office="ACCOUNTING", reason="check not cleared")
    do_import(conn, "accounting", record("2026-00001", "ACCOUNTING"), at=T_IMPORT + timedelta(days=1), nonce="99" * 16)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "HOLD"


def test_a_hold_is_released_only_by_a_later_sign_off(conn):
    setup_both(conn, accounting_status="CLEARED")
    act(conn, "HOLD", office="ACCOUNTING", reason="check not cleared", minutes=5)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "HOLD"
    act(conn, "SIGNOFF", office="ACCOUNTING", reason="check cleared", minutes=10)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "CLEARED"


def test_a_hold_placed_before_any_import_still_applies_afterwards(conn):
    act(conn, "HOLD", office="LIBRARY", reason="early hold", minutes=-60)
    do_import(conn, "library", record("2026-00001", "LIBRARY"))
    assert office(status_of(conn), "LIBRARY")["status"] == "HOLD"


# ---------- sign-offs ----------

def test_a_sign_off_after_the_import_overrides_an_imported_hold(conn):
    setup_both(conn)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "HOLD"
    act(conn, "SIGNOFF", office="ACCOUNTING", reason="paid cash at the cashier", minutes=5)
    accounting = office(status_of(conn), "ACCOUNTING")
    assert accounting["status"] == "CLEARED"
    assert accounting["reason"] == "Signed off by staff: paid cash at the cashier"
    assert accounting["amount"] == "" and accounting["by"] == "staff"


def test_a_sign_off_without_a_note_has_a_plain_reason(conn):
    setup_both(conn)
    act(conn, "SIGNOFF", office="ACCOUNTING")
    assert office(status_of(conn), "ACCOUNTING")["reason"] == "Signed off by staff"


def test_overall_becomes_cleared_when_every_office_is_cleared_or_signed_off(conn):
    setup_both(conn, library_status="HOLD", accounting_status="HOLD")
    act(conn, "SIGNOFF", office="LIBRARY")
    assert status_of(conn)["overall"] == "HOLD"                 # accounting still holds
    act(conn, "SIGNOFF", office="ACCOUNTING")
    assert status_of(conn)["overall"] == "CLEARED"


def test_a_newer_import_cancels_an_older_sign_off(conn):
    setup_both(conn)
    act(conn, "SIGNOFF", office="ACCOUNTING", minutes=5)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "CLEARED"
    do_import(conn, "accounting", record("2026-00001", "ACCOUNTING", "HOLD", "Balance 1500.00", "1500.00"),
              at=T_IMPORT + timedelta(days=1), nonce="88" * 16)
    accounting = office(status_of(conn), "ACCOUNTING")
    assert accounting["status"] == "HOLD" and "by" not in accounting


def test_a_sign_off_in_the_same_second_as_the_import_does_not_count(conn):
    setup_both(conn)
    act(conn, "SIGNOFF", office="ACCOUNTING", minutes=0)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "HOLD"


def test_a_sign_off_one_second_after_the_import_counts(conn):
    setup_both(conn)
    store.record_staff_action(conn, "2026-00001", "ACCOUNTING", "SIGNOFF", "staff", now=T_IMPORT + timedelta(seconds=1))
    assert office(status_of(conn), "ACCOUNTING")["status"] == "CLEARED"


def test_an_import_of_the_other_office_does_not_cancel_a_sign_off(conn):
    setup_both(conn)
    act(conn, "SIGNOFF", office="ACCOUNTING", minutes=5)
    do_import(conn, "library", record("2026-00001", "LIBRARY"), at=T_IMPORT + timedelta(days=1), nonce="77" * 16)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "CLEARED"


def test_a_sign_off_for_one_office_does_not_touch_the_other(conn):
    setup_both(conn, library_status="HOLD", accounting_status="HOLD")
    act(conn, "SIGNOFF", office="LIBRARY")
    status = status_of(conn)
    assert office(status, "LIBRARY")["status"] == "CLEARED"
    assert office(status, "ACCOUNTING")["status"] == "HOLD"


def test_staff_cannot_clear_a_registrar_hold(conn):
    do_import(conn, "library", record("2026-00003", "LIBRARY"))
    do_import(conn, "accounting", record("2026-00003", "ACCOUNTING"))
    act(conn, "SIGNOFF", office="LIBRARY", sid="2026-00003")
    act(conn, "SIGNOFF", office="ACCOUNTING", sid="2026-00003")
    status = status_of(conn, "2026-00003")
    assert status["overall"] == "HOLD" and office(status, "REGISTRAR")["reason"] == "Not enrolled: LOA"


# ---------- history and ordering ----------

def test_the_newest_decision_wins_and_history_is_kept(conn):
    setup_both(conn, library_status="CLEARED", accounting_status="CLEARED")
    act(conn, "HOLD", office="LIBRARY", reason="first reason", minutes=5)
    act(conn, "SIGNOFF", office="LIBRARY", minutes=6)
    act(conn, "HOLD", office="LIBRARY", reason="second reason", minutes=7)
    assert office(status_of(conn), "LIBRARY")["reason"] == "Staff hold: second reason"
    assert conn.execute("SELECT COUNT(*) FROM staff_actions").fetchone()[0] == 3


def test_two_decisions_in_the_same_second_are_ordered_by_arrival(conn):
    setup_both(conn)
    act(conn, "HOLD", office="ACCOUNTING", reason="held first", minutes=5)
    act(conn, "SIGNOFF", office="ACCOUNTING", minutes=5)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "CLEARED"


def test_decisions_about_one_student_do_not_affect_another(conn):
    setup_both(conn, accounting_status="CLEARED")
    do_import(conn, "library", record("2026-00001", "LIBRARY"), record("2026-00002", "LIBRARY"), nonce="55" * 16)
    do_import(conn, "accounting", record("2026-00001", "ACCOUNTING"), record("2026-00002", "ACCOUNTING"), nonce="66" * 16)
    act(conn, "HOLD", office="LIBRARY", sid="2026-00001", reason="only for the first student", minutes=5)
    assert status_of(conn, "2026-00001")["overall"] == "HOLD"
    assert status_of(conn, "2026-00002")["overall"] == "CLEARED"


def test_an_office_with_no_staff_decision_has_no_by_or_at(conn):
    setup_both(conn)
    assert "by" not in office(status_of(conn), "ACCOUNTING") and "at" not in office(status_of(conn), "LIBRARY")


def test_compute_all_agrees_with_compute_student_status_when_staff_acted(conn):
    setup_both(conn)
    act(conn, "SIGNOFF", office="ACCOUNTING", minutes=5)
    act(conn, "HOLD", office="LIBRARY", reason="pending review", minutes=6)
    everyone = clearance.compute_all(conn)
    assert len(everyone) == 3
    for item in everyone:
        assert item == clearance.compute_student_status(conn, item["student_id"])


def test_decisions_disappear_with_a_student_the_registrar_dropped(conn):
    setup_both(conn)
    act(conn, "HOLD", office="LIBRARY", reason="pending review")
    store.sync_students(conn, [{"student_id": "2026-00002", "last_name": "Reyes", "first_name": "Ben",
                                "program_code": "IS", "status": "ENROLLED"}])
    assert conn.execute("SELECT COUNT(*) FROM staff_actions").fetchone()[0] == 0


# ---------- ordering is exact, not rounded to the second ----------

def test_a_sign_off_half_a_second_after_the_import_counts(conn):
    setup_both(conn)
    store.record_staff_action(conn, "2026-00001", "ACCOUNTING", "SIGNOFF", "staff",
                              now=T_IMPORT + timedelta(milliseconds=500))
    assert office(status_of(conn), "ACCOUNTING")["status"] == "CLEARED"


def test_a_sign_off_half_a_second_before_a_newer_import_is_cancelled(conn):
    do_import(conn, "accounting", record("2026-00001", "ACCOUNTING", "HOLD", "Balance 1500.00", "1500.00"),
              at=T_IMPORT - timedelta(hours=1), nonce="aa" * 16)
    store.record_staff_action(conn, "2026-00001", "ACCOUNTING", "SIGNOFF", "staff",
                              now=T_IMPORT - timedelta(milliseconds=500))
    do_import(conn, "accounting", record("2026-00001", "ACCOUNTING", "HOLD", "Balance 1500.00", "1500.00"),
              at=T_IMPORT, nonce="bb" * 16)
    assert office(status_of(conn), "ACCOUNTING")["status"] == "HOLD"


def test_new_timestamps_keep_the_fraction_of_a_second(conn):
    store.sync_students(conn, [{"student_id": "2026-00009", "last_name": "A", "first_name": "B",
                                "program_code": "IT", "status": "ENROLLED"}])
    act(conn, "HOLD", sid="2026-00009", reason="a valid reason")
    stamp = conn.execute("SELECT created_at FROM staff_actions").fetchone()[0]
    assert "." in stamp and stamp.endswith("+00:00")


def test_old_second_precision_and_new_microsecond_import_times_mix_safely(conn):
    do_import(conn, "accounting", record("2026-00001", "ACCOUNTING", "HOLD", "Balance 1500.00", "1500.00"))
    with conn:
        conn.execute("UPDATE import_log SET imported_at = ?", ("2026-11-24T10:00:00+00:00",))     # old format
        conn.execute("INSERT INTO import_log (source, source_file, nonce, imported_at, accepted, rejected, warnings) "
                     "VALUES ('accounting', 'f', 'cc', '2026-11-24T09:00:00.500000+00:00', 0, 0, 0)")  # new, earlier
    store.record_staff_action(conn, "2026-00001", "ACCOUNTING", "SIGNOFF", "staff",
                              now=T_IMPORT + timedelta(seconds=1))
    assert office(status_of(conn), "ACCOUNTING")["status"] == "CLEARED"