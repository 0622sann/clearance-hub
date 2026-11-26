import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app import auth, db, store

T0 = datetime(2026, 11, 24, 12, 0, 0, tzinfo=timezone.utc)
PASSWORD = "correct-horse-battery"        # dummy values used only by the tests
OTHER = "wrong-password-123"


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    monkeypatch.setattr(auth, "PBKDF2_ITERATIONS", 1000)      # real value is tested separately


@pytest.fixture
def conn(tmp_path):
    connection = db.connect(tmp_path / "test.db")
    store.sync_students(connection, [
        {"student_id": "2026-00001", "last_name": "Cruz", "first_name": "Ana", "program_code": "IT", "status": "ENROLLED"},
        {"student_id": "2026-00002", "last_name": "Reyes", "first_name": "Ben", "program_code": "IS", "status": "ENROLLED"},
    ])
    yield connection
    connection.close()


def staff(conn, name="staff", password=PASSWORD):
    return auth.create_user(conn, name, password, "staff", now=T0)


def student(conn, sid="2026-00001", password=PASSWORD):
    return auth.create_user(conn, sid, password, "student", student_id=sid, now=T0)


def count(conn, sql, *params):
    return conn.execute(sql, params).fetchone()[0]


# ---------- hashing ----------

def test_the_real_iteration_count_meets_current_guidance():
    assert auth.DEFAULT_ITERATIONS >= 600_000


def test_hash_has_the_expected_shape_and_hides_the_password():
    stored = auth.hash_password(PASSWORD)
    scheme, iterations, salt, digest = stored.split("$")
    assert scheme == "pbkdf2_sha256" and iterations == "1000" and salt and digest
    assert PASSWORD not in stored


def test_same_password_gets_a_different_hash_every_time():
    assert auth.hash_password(PASSWORD) != auth.hash_password(PASSWORD)     # random salt


def test_right_password_verifies_and_wrong_one_does_not():
    stored = auth.hash_password(PASSWORD)
    assert auth.verify_password(PASSWORD, stored)
    assert not auth.verify_password(OTHER, stored)
    assert not auth.verify_password("", stored)
    assert not auth.verify_password(PASSWORD.upper(), stored)


def test_unicode_passwords_work():
    stored = auth.hash_password("pässwörd-日本語-123")
    assert auth.verify_password("pässwörd-日本語-123", stored)


@pytest.mark.parametrize("damaged", [
    "", "garbage", "pbkdf2_sha256$1000$onlythree", "md5$1000$AAAA$AAAA", "pbkdf2_sha256$abc$AAAA$AAAA",
    "pbkdf2_sha256$0$AAAA$AAAA", "pbkdf2_sha256$99999999999$AAAA$AAAA", "pbkdf2_sha256$1000$!!!$AAAA",
    "pbkdf2_sha256$1000$$", None, 12345,
])
def test_a_damaged_stored_hash_is_simply_a_failed_check(damaged):
    assert auth.verify_password(PASSWORD, damaged) is False


def test_non_text_passwords_never_verify():
    stored = auth.hash_password(PASSWORD)
    assert auth.verify_password(None, stored) is False
    assert auth.verify_password(b"bytes", stored) is False


# ---------- creating users ----------

def test_the_database_holds_a_hash_never_the_password(conn):
    staff(conn)
    stored = conn.execute("SELECT password_hash FROM users").fetchone()[0]
    assert stored.startswith("pbkdf2_sha256$") and PASSWORD not in stored


@pytest.mark.parametrize("name", ["", "ab", "has space", "x" * 33, "bob'; DROP TABLE users;--", "../etc/passwd", "ünï"])
def test_bad_usernames_are_rejected(conn, name):
    with pytest.raises(ValueError):
        auth.create_user(conn, name, PASSWORD, "staff")


@pytest.mark.parametrize("password", ["", "short", "x" * 129, None, 1234567890])
def test_bad_passwords_are_rejected(conn, password):
    with pytest.raises(ValueError):
        auth.create_user(conn, "staff", password, "staff")


def test_duplicate_usernames_are_rejected_even_with_different_case(conn):
    staff(conn, "staff")
    with pytest.raises(ValueError):
        staff(conn, "STAFF")


@pytest.mark.parametrize("role, student_id", [
    ("admin", None), ("student", None), ("staff", "2026-00001"), ("student", "9999-99999")])
def test_role_and_student_id_must_make_sense_together(conn, role, student_id):
    with pytest.raises(ValueError):
        auth.create_user(conn, "someone", PASSWORD, role, student_id=student_id)


# ---------- logging in ----------

def test_correct_login_returns_a_token_with_the_right_expiry(conn):
    student(conn)
    session = auth.login(conn, "2026-00001", PASSWORD, now=T0)
    assert session["role"] == "student" and session["student_id"] == "2026-00001"
    assert session["expires_at"] == (T0 + auth.TOKEN_TTL).isoformat(timespec="seconds")
    assert len(session["token"]) >= 43


def test_username_is_not_case_sensitive(conn):
    staff(conn, "Staff")
    assert auth.login(conn, "STAFF", PASSWORD, now=T0)["role"] == "staff"


def test_wrong_password_and_unknown_user_fail_with_the_same_message(conn):
    staff(conn)
    with pytest.raises(auth.LoginFailed) as wrong_password:
        auth.login(conn, "staff", OTHER, now=T0)
    with pytest.raises(auth.LoginFailed) as unknown_user:
        auth.login(conn, "nobody", OTHER, now=T0)
    assert str(wrong_password.value) == str(unknown_user.value)


def test_an_unknown_user_still_costs_one_password_check(conn, monkeypatch):
    calls = []
    real = auth.verify_password
    monkeypatch.setattr(auth, "verify_password", lambda *a: calls.append(1) or real(*a))
    with pytest.raises(auth.LoginFailed):
        auth.login(conn, "nobody", PASSWORD, now=T0)
    assert len(calls) == 1                      # no fast path that reveals the user does not exist


@pytest.mark.parametrize("username", ["staff' OR '1'='1", "'; DROP TABLE users; --", "", None, 42, "a" * 500])
def test_hostile_usernames_just_fail(conn, username):
    staff(conn)
    with pytest.raises(auth.LoginFailed):
        auth.login(conn, username, PASSWORD, now=T0)
    assert count(conn, "SELECT COUNT(*) FROM users") == 1


@pytest.mark.parametrize("password", [None, "", 12345, "p" * 10_000, b"bytes"])
def test_odd_passwords_fail_cleanly(conn, password):
    staff(conn)
    with pytest.raises(auth.LoginFailed):
        auth.login(conn, "staff", password, now=T0)


def test_five_wrong_passwords_lock_the_account_even_for_the_right_one(conn):
    staff(conn)
    for _ in range(auth.MAX_FAILED_ATTEMPTS):
        with pytest.raises(auth.LoginFailed):
            auth.login(conn, "staff", OTHER, now=T0)
    with pytest.raises(auth.LoginFailed):
        auth.login(conn, "staff", PASSWORD, now=T0 + timedelta(minutes=1))          # locked
    assert auth.login(conn, "staff", PASSWORD, now=T0 + auth.LOCKOUT + timedelta(seconds=1))["role"] == "staff"


def test_a_locked_account_does_not_extend_its_own_lock(conn):
    staff(conn)
    for _ in range(auth.MAX_FAILED_ATTEMPTS):
        with pytest.raises(auth.LoginFailed):
            auth.login(conn, "staff", OTHER, now=T0)
    for minute in range(1, 10):                                                       # keeps trying while locked
        with pytest.raises(auth.LoginFailed):
            auth.login(conn, "staff", OTHER, now=T0 + timedelta(minutes=minute))
    assert auth.login(conn, "staff", PASSWORD, now=T0 + auth.LOCKOUT + timedelta(seconds=1))


def test_a_good_login_resets_the_failure_counter(conn):
    staff(conn)
    for _ in range(auth.MAX_FAILED_ATTEMPTS - 1):
        with pytest.raises(auth.LoginFailed):
            auth.login(conn, "staff", OTHER, now=T0)
    auth.login(conn, "staff", PASSWORD, now=T0)
    for _ in range(auth.MAX_FAILED_ATTEMPTS - 1):                                      # not locked yet
        with pytest.raises(auth.LoginFailed):
            auth.login(conn, "staff", OTHER, now=T0)
    assert auth.login(conn, "staff", PASSWORD, now=T0)


def test_one_users_failures_do_not_lock_another_user(conn):
    staff(conn)
    student(conn)
    for _ in range(auth.MAX_FAILED_ATTEMPTS):
        with pytest.raises(auth.LoginFailed):
            auth.login(conn, "staff", OTHER, now=T0)
    assert auth.login(conn, "2026-00001", PASSWORD, now=T0)["role"] == "student"


# ---------- tokens ----------

def test_a_valid_token_gives_back_the_user(conn):
    student(conn)
    token = auth.login(conn, "2026-00001", PASSWORD, now=T0)["token"]
    user = auth.authenticate(conn, token, now=T0 + timedelta(minutes=5))
    assert (user.username, user.role, user.student_id) == ("2026-00001", "student", "2026-00001")


def test_the_database_never_holds_the_token_itself(conn):
    staff(conn)
    token = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    stored = conn.execute("SELECT token_hash FROM sessions").fetchone()[0]
    assert stored != token and token not in stored and len(stored) == 64


def test_an_expired_token_is_refused_and_removed(conn):
    staff(conn)
    token = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    with pytest.raises(auth.TokenExpired):
        auth.authenticate(conn, token, now=T0 + auth.TOKEN_TTL + timedelta(seconds=1))
    assert count(conn, "SELECT COUNT(*) FROM sessions") == 0


def test_expiry_is_exact_valid_one_second_before_and_invalid_at_the_moment(conn):
    staff(conn)
    token = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    assert auth.authenticate(conn, token, now=T0 + auth.TOKEN_TTL - timedelta(seconds=1))
    with pytest.raises(auth.TokenExpired):
        auth.authenticate(conn, token, now=T0 + auth.TOKEN_TTL)


def test_an_expired_token_is_also_an_invalid_token(conn):
    assert issubclass(auth.TokenExpired, auth.InvalidToken)


def test_a_shorter_lifetime_can_be_chosen(conn):
    staff(conn)
    token = auth.login(conn, "staff", PASSWORD, now=T0, ttl=timedelta(seconds=30))["token"]
    with pytest.raises(auth.TokenExpired):
        auth.authenticate(conn, token, now=T0 + timedelta(seconds=31))


@pytest.mark.parametrize("token", ["", "abc", None, 123, "x" * 500, "a" * 43, "' OR '1'='1", "../../etc", b"bytes"])
def test_missing_malformed_or_unknown_tokens_are_refused(conn, token):
    staff(conn)
    with pytest.raises(auth.InvalidToken):
        auth.authenticate(conn, token, now=T0)


def test_logout_ends_the_session_and_can_be_repeated(conn):
    staff(conn)
    token = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    auth.logout(conn, token)
    auth.logout(conn, token)
    auth.logout(conn, "garbage")
    with pytest.raises(auth.InvalidToken):
        auth.authenticate(conn, token, now=T0)


def test_every_login_gets_its_own_unique_token(conn):
    staff(conn)
    first = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    second = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    assert first != second
    assert auth.authenticate(conn, first, now=T0) and auth.authenticate(conn, second, now=T0)


def test_deleting_a_user_ends_their_sessions(conn):
    staff(conn)
    token = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    with conn:
        conn.execute("DELETE FROM users WHERE username = 'staff'")
    with pytest.raises(auth.InvalidToken):
        auth.authenticate(conn, token, now=T0)


def test_purge_removes_only_expired_sessions(conn):
    staff(conn)
    old = auth.login(conn, "staff", PASSWORD, now=T0)["token"]
    fresh = auth.login(conn, "staff", PASSWORD, now=T0 + timedelta(hours=1))["token"]
    auth.purge_expired_sessions(conn, now=T0 + timedelta(minutes=45))
    assert count(conn, "SELECT COUNT(*) FROM sessions") == 1
    assert auth.authenticate(conn, fresh, now=T0 + timedelta(minutes=45))
    with pytest.raises(auth.InvalidToken):
        auth.authenticate(conn, old, now=T0 + timedelta(minutes=45))


# ---------- roles ----------

def user_of(conn, name):
    token = auth.login(conn, name, PASSWORD, now=T0)["token"]
    return auth.authenticate(conn, token, now=T0)


def test_staff_may_do_staff_things(conn):
    staff(conn)
    auth.require_role(user_of(conn, "staff"), "staff")


def test_a_student_with_the_wrong_role_is_forbidden(conn):
    student(conn)
    with pytest.raises(auth.Forbidden):
        auth.require_role(user_of(conn, "2026-00001"), "staff")


def test_a_role_that_is_allowed_among_several_passes(conn):
    student(conn)
    auth.require_role(user_of(conn, "2026-00001"), "student", "staff")


def test_a_student_can_see_themselves_but_not_another_student(conn):
    student(conn, "2026-00001")
    me = user_of(conn, "2026-00001")
    auth.authorize_student_access(me, "2026-00001")
    with pytest.raises(auth.Forbidden):
        auth.authorize_student_access(me, "2026-00002")


def test_staff_can_see_any_student(conn):
    staff(conn)
    boss = user_of(conn, "staff")
    auth.authorize_student_access(boss, "2026-00001")
    auth.authorize_student_access(boss, "2026-00002")


def test_a_student_account_disappears_when_the_registrar_drops_the_student(conn):
    student(conn, "2026-00002")
    store.sync_students(conn, [{"student_id": "2026-00001", "last_name": "Cruz", "first_name": "Ana",
                                "program_code": "IT", "status": "ENROLLED"}])
    assert count(conn, "SELECT COUNT(*) FROM users") == 0
    with pytest.raises(auth.LoginFailed):
        auth.login(conn, "2026-00002", PASSWORD, now=T0)


def test_the_database_itself_refuses_a_staff_account_with_a_student_id(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO users (username, password_hash, role, student_id, created_at) "
                     "VALUES ('x1x', 'h', 'staff', '2026-00001', 'now')")