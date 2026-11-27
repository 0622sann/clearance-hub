import csv
import io
import re
import sqlite3
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from app import auth, clearance, db, slip, store
from app.api import Settings, create_app
from app.holidays import HolidayError
from importers import common as c

T0 = datetime(2026, 11, 24, 12, 0, 0, tzinfo=timezone.utc)
IMPORTED_AT = datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"          # dummy values used only by the tests
S1, S2, S3, S4 = "2026-10099", "2026-20001", "2025-30077", "2026-40012"
SLIP_KEY = "slip-test-key-not-a-real-secret-0123456789"


class Clock:
    def __init__(self):
        self.now = T0

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    monkeypatch.setattr(auth, "PBKDF2_ITERATIONS", 1000)


def record(sid, office, status="CLEARED", reason="", amount=""):
    return {"student_id": sid, "office": office, "status": status, "reason": reason,
            "amount": amount, "source_file": "f", "imported_at": IMPORTED_AT.isoformat()}


@pytest.fixture
def world(tmp_path):
    path = tmp_path / "hub.db"
    conn = db.connect(path)
    people = [(S1, "Cruz", "Ana", "IT", 2, "ENROLLED"), (S2, "Reyes", "Ben", "IS", 3, "ENROLLED"),
              (S3, "Lim", "Cy", "IT", 4, "LOA"), (S4, "Tan", "Dee", "EDMATH", 1, "ENROLLED")]
    store.sync_students(conn, [{"student_id": sid, "last_name": last, "first_name": first, "program_code": prog,
                                "year_level": year, "email": f"{first.lower()}@dnsc.edu.ph", "status": status}
                               for sid, last, first, prog, year, status in people])
    library = c.ImportResult(records=[record(S1, "LIBRARY", "HOLD", "1 unreturned book"), record(S2, "LIBRARY"),
                                      record(S3, "LIBRARY")])
    accounting = c.ImportResult(records=[record(S1, "ACCOUNTING"), record(S2, "ACCOUNTING", "HOLD", "Balance 1500.00", "1500.00"),
                                         record(S3, "ACCOUNTING"), record(S4, "ACCOUNTING")])
    store.save_import(conn, {"file": "l.xml", "source": "library", "nonce": "11" * 16}, library, imported_at=IMPORTED_AT.isoformat())
    store.save_import(conn, {"file": "a.csv", "source": "accounting", "nonce": "22" * 16}, accounting, imported_at=IMPORTED_AT.isoformat())
    auth.create_user(conn, "staff", PASSWORD, "staff", now=T0)
    for sid, *_ in people:
        auth.create_user(conn, sid, PASSWORD, "student", student_id=sid, now=T0)
    conn.close()

    clock, calls = Clock(), []
    holidays_by_year = {2026: ({date(2026, 11, 30)}, "api"), 2027: (set(), "api")}

    def fake_holidays(year):
        calls.append(year)
        return holidays_by_year[year]

    settings = Settings(str(path), date(2026, 11, 23), 5, now_fn=clock, holidays_fn=fake_holidays, slip_key=SLIP_KEY)
    client = TestClient(create_app(settings), raise_server_exceptions=False)
    return SimpleNamespace(client=client, clock=clock, calls=calls, path=path, settings=settings,
                           by_year=holidays_by_year)


def login(w, username, password=PASSWORD):
    return w.client.post("/login", json={"username": username, "password": password})


def headers(w, username):
    return {"Authorization": f"Bearer {login(w, username).json()['token']}"}


def db_count(w, sql):
    conn = sqlite3.connect(w.path)
    try:
        return conn.execute(sql).fetchone()[0]
    finally:
        conn.close()


def office(body, name):
    return next(o for o in body["offices"] if o["office"] == name)


PROTECTED = [
    ("get", "/me/status", None), ("get", f"/students/{S1}/status", None),
    ("post", f"/students/{S1}/signoff", {"office": "LIBRARY"}),
    ("post", f"/students/{S1}/hold", {"office": "LIBRARY", "reason": "a valid reason"}),
    ("get", "/deadline", None), ("get", "/reports/registrar", None), ("post", "/logout", None),
    ("get", "/me/slip", None), ("post", "/slips/verify", {"token": "x" * 30})]


# ---------- the shape of the API (Appendix E) ----------

def test_the_api_has_exactly_the_ten_documented_endpoints(world):
    spec = world.client.get("/openapi.json").json()
    found = {(method, path) for path, methods in spec["paths"].items() for method in methods}
    assert found == {("post", "/login"), ("post", "/logout"), ("get", "/me/status"),
                     ("get", "/students/{student_id}/status"), ("post", "/students/{student_id}/signoff"),
                     ("post", "/students/{student_id}/hold"), ("get", "/deadline"), ("get", "/reports/registrar"),
                     ("get", "/me/slip"), ("post", "/slips/verify")}

def test_unknown_routes_and_wrong_methods(world):
    assert world.client.get("/nope").status_code == 404
    assert world.client.get("/login").status_code == 405


def test_every_response_carries_the_security_headers(world):
    response = login(world, "staff")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"


def test_an_internal_error_is_a_plain_500_that_leaks_nothing(world, monkeypatch):
    def boom(*args):
        raise RuntimeError("secret internal detail /home/app/db.py")
    monkeypatch.setattr(clearance, "compute_student_status", boom)
    response = world.client.get("/me/status", headers=headers(world, S1))
    assert response.status_code == 500
    assert "secret" not in response.text and "db.py" not in response.text


# ---------- login ----------

def test_login_returns_a_token_and_the_role(world):
    response = login(world, S1)
    assert response.status_code == 200
    body = response.json()
    assert body["role"] == "student" and body["student_id"] == S1 and len(body["token"]) >= 43
    assert PASSWORD not in response.text


def test_wrong_password_and_unknown_user_look_identical(world):
    wrong = login(world, "staff", "wrong-password-1")
    unknown = login(world, "nobody.here", "wrong-password-1")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json() == {"detail": "invalid username or password"}


def test_five_wrong_passwords_lock_the_account_through_the_api(world):
    for _ in range(5):
        assert login(world, "staff", "wrong-password-1").status_code == 401
    assert login(world, "staff").status_code == 401                       # right password, but locked
    world.clock.advance(minutes=16)
    assert login(world, "staff").status_code == 200


@pytest.mark.parametrize("body", [
    {}, {"username": "staff"}, {"password": PASSWORD}, {"username": "staff", "password": PASSWORD, "role": "staff"},
    {"username": "st", "password": PASSWORD}, {"username": "x" * 33, "password": PASSWORD},
    {"username": "staff", "password": ""}, {"username": "staff", "password": "p" * 129},
    {"username": 123, "password": PASSWORD}, {"username": ["staff"], "password": PASSWORD}])
def test_malformed_login_bodies_are_rejected_with_422(world, body):
    assert world.client.post("/login", json=body).status_code == 422


def test_a_rejected_password_is_never_echoed_back(world):
    secret = "my-very-secret-password-" + "x" * 130
    response = world.client.post("/login", json={"username": "staff", "password": secret})
    assert response.status_code == 422
    assert "my-very-secret-password" not in response.text
    response = world.client.post("/login", json={"username": "<script>alert(1)", "password": "secret-value-123"})
    assert response.status_code == 422 and "secret-value-123" not in response.text


def test_login_that_is_not_json_is_rejected(world):
    assert world.client.post("/login", content="username=staff&password=x",
                             headers={"Content-Type": "application/json"}).status_code == 422


def test_sql_injection_in_login_changes_nothing(world):
    before = db_count(world, "SELECT COUNT(*) FROM users")
    assert world.client.post("/login", json={"username": "staff' OR '1'='1", "password": PASSWORD}).status_code == 422
    assert world.client.post("/login", json={"username": "staff", "password": "' OR '1'='1"}).status_code == 401
    assert world.client.post("/login", json={"username": "x'; DROP TABLE users;--", "password": "p"}).status_code == 422
    assert db_count(world, "SELECT COUNT(*) FROM users") == before


# ---------- tokens ----------

@pytest.mark.parametrize("method, path, body", PROTECTED)
def test_every_protected_endpoint_needs_a_token(world, method, path, body):
    response = getattr(world.client, method)(path, **({"json": body} if body else {}))
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


@pytest.mark.parametrize("value", ["", "Bearer", "Bearer ", "Bearer garbage", "Basic dXNlcjpwYXNz",
                                   "Bearer ' OR '1'='1", "Bearer " + "a" * 500, "garbage"])
def test_bad_authorization_headers_are_refused(world, value):
    assert world.client.get("/me/status", headers={"Authorization": value}).status_code == 401


def test_an_expired_token_is_refused(world):
    token = login(world, S1).json()["token"]
    ok = world.client.get("/me/status", headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    world.clock.advance(minutes=31)
    late = world.client.get("/me/status", headers={"Authorization": f"Bearer {token}"})
    assert late.status_code == 401 and late.json() == {"detail": "token expired"}


def test_logout_ends_the_session(world):
    h = headers(world, S1)
    assert world.client.post("/logout", headers=h).status_code == 204
    again = world.client.get("/me/status", headers=h)
    assert again.status_code == 401 and again.json() == {"detail": "invalid token"}


def test_a_token_stops_working_when_its_user_is_deleted(world):
    h = headers(world, S1)
    conn = sqlite3.connect(world.path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("DELETE FROM users WHERE username = ?", (S1,))
    conn.commit()
    conn.close()
    assert world.client.get("/me/status", headers=h).status_code == 401


# ---------- status ----------

def test_a_student_sees_their_own_status(world):
    response = world.client.get("/me/status", headers=headers(world, S1))
    assert response.status_code == 200
    body = response.json()
    assert body["student_id"] == S1 and body["name"] == "Cruz, Ana" and body["overall"] == "HOLD"
    assert office(body, "LIBRARY") == {"office": "LIBRARY", "status": "HOLD", "reason": "1 unreturned book", "amount": ""}
    assert office(body, "ACCOUNTING")["status"] == "CLEARED" and office(body, "REGISTRAR")["status"] == "CLEARED"


def test_staff_have_no_personal_status(world):
    assert world.client.get("/me/status", headers=headers(world, "staff")).status_code == 403


def test_a_student_can_open_their_own_page_by_id(world):
    assert world.client.get(f"/students/{S1}/status", headers=headers(world, S1)).status_code == 200


def test_a_student_cannot_read_anyone_elses_status(world):
    h = headers(world, S1)
    other = world.client.get(f"/students/{S2}/status", headers=h)
    missing = world.client.get("/students/2026-99999/status", headers=h)
    assert other.status_code == 403 and missing.status_code == 403
    assert other.json() == missing.json()                  # no hint whether the other ID exists
    assert "Reyes" not in other.text


def test_staff_can_read_any_student_and_get_404_for_unknown_ones(world):
    h = headers(world, "staff")
    assert world.client.get(f"/students/{S2}/status", headers=h).json()["name"] == "Reyes, Ben"
    assert world.client.get("/students/2026-99999/status", headers=h).status_code == 404


def test_the_student_on_leave_shows_the_registrar_hold(world):
    body = world.client.get(f"/students/{S3}/status", headers=headers(world, "staff")).json()
    assert body["overall"] == "HOLD" and office(body, "REGISTRAR")["reason"] == "Not enrolled: LOA"


@pytest.mark.parametrize("bad_id", ["2026-1234", "abc", "20260001", "2026-1000O", quote("2026-10099' OR '1'='1", safe=""),
                                    "2026-100999"])
def test_malformed_student_ids_are_rejected_with_422(world, bad_id):
    assert world.client.get(f"/students/{bad_id}/status", headers=headers(world, "staff")).status_code == 422


def test_a_path_traversal_attempt_never_succeeds(world):
    response = world.client.get("/students/" + quote("../../etc/passwd", safe="") + "/status",
                                headers=headers(world, "staff"))
    assert response.status_code in (404, 422)


# ---------- sign-off and hold ----------

def test_staff_sign_off_clears_the_office_and_the_student(world):
    response = world.client.post(f"/students/{S1}/signoff", headers=headers(world, "staff"),
                                 json={"office": "LIBRARY", "note": "book found"})
    assert response.status_code == 201
    body = response.json()
    assert body["action_id"] > 0 and body["status"]["overall"] == "CLEARED"
    library = office(body["status"], "LIBRARY")
    assert library["status"] == "CLEARED" and library["reason"] == "Signed off by staff: book found"
    assert library["by"] == "staff" and library["at"]
    assert world.client.get("/me/status", headers=headers(world, S1)).json()["overall"] == "CLEARED"


def test_staff_hold_blocks_a_cleared_student(world):
    response = world.client.post(f"/students/{S3}/hold", headers=headers(world, "staff"),
                                 json={"office": "ACCOUNTING", "reason": "cheque bounced"})
    assert response.status_code == 201
    accounting = office(response.json()["status"], "ACCOUNTING")
    assert accounting["status"] == "HOLD" and accounting["reason"] == "Staff hold: cheque bounced"


def test_the_recorded_staff_name_comes_from_the_login_not_the_request(world):
    assert world.client.post(f"/students/{S1}/signoff", headers=headers(world, "staff"),
                             json={"office": "LIBRARY", "by": "someone.else"}).status_code == 422
    world.client.post(f"/students/{S1}/signoff", headers=headers(world, "staff"), json={"office": "LIBRARY"})
    assert db_count(world, "SELECT COUNT(DISTINCT staff_username) FROM staff_actions WHERE staff_username = 'staff'") == 1


@pytest.mark.parametrize("path, body", [
    (f"/students/{S1}/signoff", {"office": "LIBRARY"}),
    (f"/students/{S1}/hold", {"office": "LIBRARY", "reason": "a valid reason"}),
    (f"/students/{S1}/hold", {"nonsense": True}),                         # wrong role wins over bad input
    (f"/students/{S2}/signoff", {"office": "ACCOUNTING"})])
def test_a_student_cannot_sign_off_or_hold(world, path, body):
    response = world.client.post(path, headers=headers(world, S1), json=body)
    assert response.status_code == 403
    assert db_count(world, "SELECT COUNT(*) FROM staff_actions") == 0


@pytest.mark.parametrize("body", [
    {}, {"office": "REGISTRAR"}, {"office": "library"}, {"office": "LIBRARY", "note": "x" * 201},
    {"office": "LIBRARY", "note": 123}, {"office": "LIBRARY", "note": "line\nbreak"}, {"note": "no office"}])
def test_bad_sign_off_bodies_are_rejected(world, body):
    assert world.client.post(f"/students/{S1}/signoff", headers=headers(world, "staff"), json=body).status_code == 422
    assert db_count(world, "SELECT COUNT(*) FROM staff_actions") == 0


@pytest.mark.parametrize("body", [
    {"office": "LIBRARY"}, {"office": "LIBRARY", "reason": ""}, {"office": "LIBRARY", "reason": "ab"},
    {"office": "LIBRARY", "reason": "x" * 201}, {"office": "REGISTRAR", "reason": "a valid reason"},
    {"office": "LIBRARY", "reason": "tab\there"}, {"office": "LIBRARY", "reason": "a valid reason", "extra": 1}])
def test_bad_hold_bodies_are_rejected(world, body):
    assert world.client.post(f"/students/{S1}/hold", headers=headers(world, "staff"), json=body).status_code == 422
    assert db_count(world, "SELECT COUNT(*) FROM staff_actions") == 0


def test_actions_on_unknown_students_and_bad_ids(world):
    h = headers(world, "staff")
    assert world.client.post("/students/2026-99999/hold", headers=h,
                             json={"office": "LIBRARY", "reason": "a valid reason"}).status_code == 404
    assert world.client.post("/students/abc/hold", headers=h,
                             json={"office": "LIBRARY", "reason": "a valid reason"}).status_code == 422


def test_sign_off_with_nothing_imported_is_a_409(world):
    conn = sqlite3.connect(world.path)
    conn.execute("DELETE FROM import_log")
    conn.commit()
    conn.close()
    response = world.client.post(f"/students/{S1}/signoff", headers=headers(world, "staff"), json={"office": "LIBRARY"})
    assert response.status_code == 409 and "nothing to sign off" in response.json()["detail"]


def test_sql_in_a_hold_reason_is_stored_as_text(world):
    evil = "x'); DROP TABLE staff_actions;--"
    assert world.client.post(f"/students/{S1}/hold", headers=headers(world, "staff"),
                             json={"office": "LIBRARY", "reason": evil}).status_code == 201
    assert db_count(world, "SELECT COUNT(*) FROM staff_actions") == 1


# ---------- deadline ----------

def test_the_deadline_skips_the_weekend_and_bonifacio_day(world):
    response = world.client.get("/deadline", headers=headers(world, S1))
    assert response.status_code == 200
    assert response.json() == {"start_date": "2026-11-23", "working_days": 5, "deadline": "2026-12-01",
                               "holidays_skipped": ["2026-11-30"], "source": "api"}
    assert world.calls == [2026]                              # next year was not needed


def test_the_deadline_is_cached_for_ten_minutes(world):
    h = headers(world, S1)
    world.client.get("/deadline", headers=h)
    world.clock.advance(minutes=9)
    world.client.get("/deadline", headers=h)
    assert world.calls == [2026]
    world.clock.advance(minutes=2)
    world.client.get("/deadline", headers=headers(world, S1))
    assert world.calls == [2026, 2026]


def test_the_deadline_reports_when_the_cached_holidays_were_used(world):
    world.by_year[2026] = ({date(2026, 11, 30)}, "cache")
    assert world.client.get("/deadline", headers=headers(world, S1)).json()["source"] == "cache"


def test_the_deadline_is_a_503_when_no_holiday_data_exists(world):
    def broken(year):
        raise HolidayError("down and no cache")
    world.settings.holidays_fn = broken
    response = world.client.get("/deadline", headers=headers(world, S1))
    assert response.status_code == 503 and "unavailable" in response.json()["detail"]


def test_a_failed_lookup_is_not_cached(world):
    good = world.settings.holidays_fn
    def broken(year):
        raise HolidayError("down")
    world.settings.holidays_fn = broken
    h = headers(world, S1)
    assert world.client.get("/deadline", headers=h).status_code == 503
    world.settings.holidays_fn = good
    assert world.client.get("/deadline", headers=h).status_code == 200


def test_a_deadline_that_runs_into_next_year_uses_next_years_holidays(world):
    world.by_year[2026] = ({date(2026, 12, 30), date(2026, 12, 31)}, "api")
    world.by_year[2027] = ({date(2027, 1, 1)}, "api")
    world.settings.start_date = date(2026, 12, 28)
    body = world.client.get("/deadline", headers=headers(world, S1)).json()
    assert body["deadline"] == "2027-01-07"
    assert body["holidays_skipped"] == ["2026-12-30", "2026-12-31", "2027-01-01"]
    assert world.calls == [2026, 2027]


# ---------- the Registrar report ----------

def test_the_json_report_has_masked_ids_and_no_personal_details(world):
    response = world.client.get("/reports/registrar", headers=headers(world, "staff"))
    assert response.status_code == 200 and response.headers["content-type"].startswith("application/json")
    body = response.json()
    assert body["count"] == 4 and len(body["rows"]) == 4
    for real in (S1, S2, S3, S4):
        assert real not in response.text
    for row in body["rows"]:
        assert re.fullmatch(r"\d{4}-\*\*\*\d{2}", row["student_id"])
        assert set(row) == {"student_id", "program", "year_level", "overall", "registrar", "library", "accounting"}
    for private in ("Cruz", "Reyes", "dnsc.edu.ph", "Balance", "1500", "unreturned"):
        assert private not in response.text


def test_the_csv_report_is_a_download_with_masked_ids(world):
    response = world.client.get("/reports/registrar?format=csv", headers=headers(world, "staff"))
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/csv; charset=utf-8"
    assert response.headers["content-disposition"] == 'attachment; filename="clearance_report_20261124.csv"'
    rows = list(csv.reader(io.StringIO(response.text)))
    assert rows[0] == ["student_id", "program", "year_level", "overall", "registrar", "library", "accounting"]
    assert len(rows) == 5
    for real in (S1, S2, S3, S4):
        assert real not in response.text


def test_csv_and_json_hold_the_same_data(world):
    h = headers(world, "staff")
    as_json = world.client.get("/reports/registrar?format=json", headers=h).json()["rows"]
    as_csv = list(csv.DictReader(io.StringIO(world.client.get("/reports/registrar?format=csv", headers=h).text)))
    assert [{k: str(v) for k, v in row.items()} for row in as_json] == as_csv


def test_report_values_match_the_real_statuses(world):
    rows = {r["student_id"]: r for r in world.client.get("/reports/registrar", headers=headers(world, "staff")).json()["rows"]}
    assert rows["2026-***99"]["overall"] == "HOLD" and rows["2026-***99"]["library"] == "HOLD"     # S1
    assert rows["2025-***77"]["registrar"] == "HOLD"                                              # S3 on leave


def test_the_report_order_does_not_leak_the_hidden_digits(world):
    masked = [r["student_id"] for r in world.client.get("/reports/registrar", headers=headers(world, "staff")).json()["rows"]]
    real_order = ["2025-***77", "2026-***99", "2026-***01", "2026-***12"]       # the masked IDs in REAL-ID order
    assert masked == sorted(masked) and masked != real_order


def test_a_hostile_program_code_cannot_become_a_spreadsheet_formula(world):
    conn = sqlite3.connect(world.path)
    conn.execute("UPDATE students SET program_code = '=CMD()' WHERE student_id = ?", (S1,))
    conn.commit()
    conn.close()
    text = world.client.get("/reports/registrar?format=csv", headers=headers(world, "staff")).text
    assert "'=CMD()" in text and ",=CMD()" not in text


@pytest.mark.parametrize("query", ["?format=xml", "?format=", "?format=CSV", "?format=csv%0d%0aX-Evil:1"])
def test_unknown_report_formats_are_rejected(world, query):
    assert world.client.get("/reports/registrar" + query, headers=headers(world, "staff")).status_code == 422


def test_students_cannot_download_the_report(world):
    assert world.client.get("/reports/registrar", headers=headers(world, S1)).status_code == 403
    assert world.client.get("/reports/registrar?format=csv", headers=headers(world, S1)).status_code == 403




# ---------- the clearance slip (S4 is the student who is cleared everywhere) ----------

def get_slip(w, who=S4):
    return w.client.get("/me/slip", headers=headers(w, who))


def verify(w, token, who="staff"):
    return w.client.post("/slips/verify", headers=headers(w, who), json={"token": token})


def test_a_cleared_student_gets_a_slip_that_verifies_with_the_slip_key(world):
    response = get_slip(world)
    assert response.status_code == 200
    body = response.json()
    payload = slip.verify_slip(body["token"], SLIP_KEY, now=world.clock.now)
    assert payload["sid"] == S4
    assert body["issued_at"] == "2026-11-24T12:00:00+00:00" and body["expires_at"] == "2026-11-25T12:00:00+00:00"
    assert body["qr_svg"].startswith("<svg") and "<?xml" not in body["qr_svg"]


def test_a_student_with_a_hold_gets_no_slip(world):
    response = get_slip(world, S1)
    assert response.status_code == 409 and "token" not in response.text
    assert "every office is CLEARED" in response.json()["detail"]


def test_a_student_on_leave_gets_no_slip(world):
    assert get_slip(world, S3).status_code == 409


def test_staff_have_no_slip(world):
    assert get_slip(world, "staff").status_code == 403


def test_a_staff_hold_takes_the_slip_away(world):
    assert get_slip(world).status_code == 200
    world.client.post(f"/students/{S4}/hold", headers=headers(world, "staff"),
                      json={"office": "ACCOUNTING", "reason": "cheque bounced"})
    assert get_slip(world).status_code == 409


def test_the_slip_lifetime_comes_from_the_settings(world):
    world.settings.slip_ttl = timedelta(minutes=10)
    assert get_slip(world).json()["expires_at"] == "2026-11-24T12:10:00+00:00"


def test_slips_are_a_503_when_no_key_is_configured(world):
    world.settings.slip_key = ""
    assert get_slip(world).status_code == 503
    assert world.client.post("/slips/verify", headers=headers(world, "staff"), json={"token": "x" * 30}).status_code == 503


def test_the_app_refuses_to_start_with_a_weak_slip_key(world):
    weak = Settings(str(world.path), date(2026, 11, 23), 5, slip_key="too-short")
    with pytest.raises(ValueError):
        create_app(weak)


def test_staff_verify_a_genuine_slip(world):
    token = get_slip(world).json()["token"]
    response = verify(world, token)
    assert response.status_code == 200
    assert response.json() == {"valid": True, "reason": "ok", "student_id": S4, "name": "Tan, Dee",
                               "program_code": "EDMATH", "issued_at": "2026-11-24T12:00:00+00:00",
                               "expires_at": "2026-11-25T12:00:00+00:00"}


def test_a_student_cannot_verify_slips(world):
    token = get_slip(world).json()["token"]
    assert verify(world, token, who=S4).status_code == 403
    assert world.client.post("/slips/verify", headers=headers(world, S4), json={"nonsense": 1}).status_code == 403


def test_a_tampered_slip_is_invalid_and_reveals_nothing_about_the_student(world):
    token = get_slip(world).json()["token"]
    flipped = ("A" if token[5] != "A" else "B")
    tampered = token[:5] + flipped + token[6:]
    body = verify(world, tampered).json()
    assert body["valid"] is False and body["reason"] in ("bad_signature", "malformed")
    assert S4 not in str(body) and "Tan" not in str(body)


def test_a_slip_signed_with_another_key_is_invalid(world):
    forged, _ = slip.create_slip(S1, "another-key-not-the-real-one-0123456789", now=world.clock.now)
    assert verify(world, forged).json() == {"valid": False, "reason": "bad_signature"}


@pytest.mark.parametrize("junk", ["a" * 30, "x" * 100, "../../etc/passwd/../../etc/passwd", "x' OR '1'='1' --------",
                                  "a" * 30 + "." + "b" * 43 + ".extra"])
def test_junk_is_reported_as_invalid_not_as_an_error(world, junk):
    response = verify(world, junk)
    assert response.status_code == 200 and response.json()["valid"] is False


@pytest.mark.parametrize("body", [{}, {"token": ""}, {"token": "short"}, {"token": "x" * 801}, {"token": 12345},
                                  {"token": "x" * 30, "extra": 1}])
def test_malformed_verify_requests_are_rejected_with_422(world, body):
    assert world.client.post("/slips/verify", headers=headers(world, "staff"), json=body).status_code == 422


def test_an_expired_slip_is_invalid_but_names_the_student(world):
    token = get_slip(world).json()["token"]
    world.clock.advance(hours=25)
    body = verify(world, token).json()
    assert body["valid"] is False and body["reason"] == "expired" and body["student_id"] == S4


def test_a_slip_stops_verifying_the_moment_the_student_is_put_on_hold(world):
    token = get_slip(world).json()["token"]
    assert verify(world, token).json()["valid"] is True
    world.client.post(f"/students/{S4}/hold", headers=headers(world, "staff"),
                      json={"office": "LIBRARY", "reason": "book not returned"})
    body = verify(world, token).json()
    assert body["valid"] is False and body["reason"] == "no_longer_cleared" and body["name"] == "Tan, Dee"


def test_the_same_slip_verifies_again_once_staff_release_the_hold(world):
    token = get_slip(world).json()["token"]
    world.client.post(f"/students/{S4}/hold", headers=headers(world, "staff"),
                      json={"office": "LIBRARY", "reason": "book not returned"})
    world.clock.advance(minutes=1)
    world.client.post(f"/students/{S4}/signoff", headers=headers(world, "staff"), json={"office": "LIBRARY"})
    assert verify(world, token).json()["valid"] is True


def test_a_slip_for_a_student_the_registrar_dropped_is_invalid(world):
    token = get_slip(world).json()["token"]
    conn = sqlite3.connect(world.path)
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("DELETE FROM students WHERE student_id = ?", (S4,))
    conn.commit()
    conn.close()
    body = verify(world, token).json()
    assert body["valid"] is False and body["reason"] == "unknown_student" and "name" not in body


def test_every_slip_response_is_marked_as_not_cacheable(world):
    response = get_slip(world)
    assert response.headers["cache-control"] == "no-store"