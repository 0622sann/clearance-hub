"""Per-office staff accounts: a staff account limited to one office cannot act on the other."""
import sqlite3
from datetime import date, datetime, timezone

import pytest
from fastapi.testclient import TestClient

from app import auth, db, store
from app.api import Settings, create_app
from importers import common as c

T0 = datetime(2026, 11, 24, 12, 0, 0, tzinfo=timezone.utc)
IMPORTED_AT = datetime(2026, 11, 24, 10, 0, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"          # dummy value used only by these tests
SID = "2026-10099"
SLIP_KEY = "slip-test-key-not-a-real-secret-0123456789"


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    monkeypatch.setattr(auth, "PBKDF2_ITERATIONS", 1000)


def _record(office):
    return {"student_id": SID, "office": office, "status": "CLEARED", "reason": "", "amount": "",
            "source_file": "f", "imported_at": IMPORTED_AT.isoformat()}


@pytest.fixture
def world(tmp_path):
    path = tmp_path / "hub.db"
    conn = db.connect(path)
    store.sync_students(conn, [{"student_id": SID, "last_name": "Cruz", "first_name": "Ana", "program_code": "IT",
                                "year_level": 2, "email": "ana@dnsc.edu.ph", "status": "ENROLLED"}])
    store.save_import(conn, {"file": "l.xml", "source": "library", "nonce": "11" * 16},
                      c.ImportResult(records=[_record("LIBRARY")]), imported_at=IMPORTED_AT.isoformat())
    store.save_import(conn, {"file": "a.csv", "source": "accounting", "nonce": "22" * 16},
                      c.ImportResult(records=[_record("ACCOUNTING")]), imported_at=IMPORTED_AT.isoformat())
    auth.create_user(conn, "staff", PASSWORD, "staff", now=T0)
    auth.create_user(conn, "staff_registrar", PASSWORD, "staff", now=T0, office="REGISTRAR")
    auth.create_user(conn, "staff_library", PASSWORD, "staff", now=T0, office="LIBRARY")
    auth.create_user(conn, "staff_accounting", PASSWORD, "staff", now=T0, office="ACCOUNTING")
    auth.create_user(conn, SID, PASSWORD, "student", student_id=SID, now=T0)
    conn.close()
    settings = Settings(str(path), date(2026, 11, 23), 5, now_fn=lambda: T0,
                        holidays_fn=lambda year: (set(), "api"), slip_key=SLIP_KEY)
    return TestClient(create_app(settings), raise_server_exceptions=False), path


def _headers(client, username):
    token = client.post("/login", json={"username": username, "password": PASSWORD}).json()["token"]
    return {"Authorization": f"Bearer {token}"}


def _actions(path):
    conn = sqlite3.connect(str(path))
    try:
        return conn.execute("SELECT staff_username, office, action FROM staff_actions ORDER BY id").fetchall()
    finally:
        conn.close()


def test_library_staff_can_act_on_the_library(world):
    client, path = world
    response = client.post(f"/students/{SID}/hold", headers=_headers(client, "staff_library"),
                           json={"office": "LIBRARY", "reason": "book not returned"})
    assert response.status_code == 201
    assert _actions(path) == [("staff_library", "LIBRARY", "HOLD")]


def test_library_staff_cannot_sign_off_accounting(world):
    client, path = world
    response = client.post(f"/students/{SID}/signoff", headers=_headers(client, "staff_library"),
                           json={"office": "ACCOUNTING"})
    assert response.status_code == 403
    assert "LIBRARY" in response.json()["detail"]
    assert _actions(path) == []                      # nothing was recorded


def test_accounting_staff_cannot_place_a_hold_on_the_library(world):
    client, path = world
    response = client.post(f"/students/{SID}/hold", headers=_headers(client, "staff_accounting"),
                           json={"office": "LIBRARY", "reason": "not mine to hold"})
    assert response.status_code == 403
    assert _actions(path) == []


def test_unrestricted_staff_can_still_act_on_both_offices(world):
    client, path = world
    headers = _headers(client, "staff")
    assert client.post(f"/students/{SID}/signoff", headers=headers, json={"office": "LIBRARY"}).status_code == 201
    assert client.post(f"/students/{SID}/signoff", headers=headers, json={"office": "ACCOUNTING"}).status_code == 201
    assert [row[0] for row in _actions(path)] == ["staff", "staff"]


def test_a_student_still_cannot_use_staff_endpoints(world):
    client, _ = world
    response = client.post(f"/students/{SID}/signoff", headers=_headers(client, SID), json={"office": "LIBRARY"})
    assert response.status_code == 403


def test_login_reports_the_office(world):
    client, _ = world
    def office_of(username):
        return client.post("/login", json={"username": username, "password": PASSWORD}).json()["office"]
    assert office_of("staff_library") == "LIBRARY"
    assert office_of("staff_accounting") == "ACCOUNTING"
    assert office_of("staff_registrar") == "REGISTRAR"
    assert office_of("staff") is None
    assert office_of(SID) is None


def test_an_office_can_only_be_given_to_a_staff_account(tmp_path):
    conn = db.connect(tmp_path / "hub.db")
    with pytest.raises(ValueError):
        auth.create_user(conn, "staff_bad", PASSWORD, "staff", office="BURSAR")
    store.sync_students(conn, [{"student_id": SID, "last_name": "Cruz", "first_name": "Ana", "program_code": "IT",
                                "year_level": 2, "email": "a@dnsc.edu.ph", "status": "ENROLLED"}])
    with pytest.raises(ValueError):
        auth.create_user(conn, SID, PASSWORD, "student", student_id=SID, office="LIBRARY")


def test_registrar_account_can_download_both_report_formats(world):
    client, _ = world
    headers = _headers(client, "staff_registrar")
    csv_response = client.get("/reports/registrar?format=csv", headers=headers)
    json_response = client.get("/reports/registrar?format=json", headers=headers)
    assert csv_response.status_code == 200 and csv_response.headers["content-type"].startswith("text/csv")
    assert json_response.status_code == 200 and json_response.json()["count"] == 1


def test_registrar_account_cannot_hold_or_sign_off(world):
    client, path = world
    headers = _headers(client, "staff_registrar")
    assert client.post(f"/students/{SID}/hold", headers=headers, json={"office": "LIBRARY", "reason": "not allowed"}).status_code == 403
    assert client.post(f"/students/{SID}/signoff", headers=headers, json={"office": "ACCOUNTING"}).status_code == 403
    assert _actions(path) == []


def test_library_and_accounting_accounts_cannot_download_the_report(world):
    client, _ = world
    for username in ("staff_library", "staff_accounting"):
        response = client.get("/reports/registrar?format=csv", headers=_headers(client, username))
        assert response.status_code == 403, username


def test_unrestricted_staff_and_every_office_account_can_look_up_a_student(world):
    client, _ = world
    for username in ("staff", "staff_registrar", "staff_library", "staff_accounting"):
        assert client.get(f"/students/{SID}/status", headers=_headers(client, username)).status_code == 200, username


def test_unrestricted_staff_can_still_download_the_report(world):
    client, _ = world
    assert client.get("/reports/registrar?format=csv", headers=_headers(client, "staff")).status_code == 200


def test_an_old_database_without_the_office_column_is_upgraded(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(str(path))
    old.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('student', 'staff')),
            student_id TEXT, failed_attempts INTEGER NOT NULL DEFAULT 0, locked_until TEXT, created_at TEXT NOT NULL);
        INSERT INTO users (username, password_hash, role, created_at) VALUES ('staff', 'x', 'staff', 't');""")
    old.commit()
    old.close()
    conn = db.connect(path)
    assert "office" in {row["name"] for row in conn.execute("PRAGMA table_info(users)")}
    assert conn.execute("SELECT username, office FROM users").fetchall()[0]["office"] is None
    db.connect(path).close()                         # running it again changes nothing and does not fail
