"""R12: password hashing, login, tokens and roles.

- Passwords are never stored: only salted PBKDF2-HMAC-SHA256 hashes.
- A login returns a random token. Only the SHA-256 of the token is stored,
  so a stolen database cannot be used to log in.
- Every login failure looks the same from outside (no hint whether a user exists).
"""
import base64
import functools
import hashlib
import hmac
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

DEFAULT_ITERATIONS = 600_000          # OWASP guidance for PBKDF2-HMAC-SHA256
PBKDF2_ITERATIONS = DEFAULT_ITERATIONS
MAX_STORED_ITERATIONS = 5_000_000     # refuse absurd values read back from the database
SALT_BYTES = 16
MIN_PASSWORD_LENGTH = 10
MAX_PASSWORD_LENGTH = 128             # stops someone making us hash a gigabyte
USERNAME_RE = re.compile(r"[A-Za-z0-9._-]{3,32}")
TOKEN_RE = re.compile(r"[A-Za-z0-9_-]{20,100}")
ROLES = ("student", "staff")
TOKEN_TTL = timedelta(minutes=30)
MAX_FAILED_ATTEMPTS = 5
LOCKOUT = timedelta(minutes=15)


class AuthError(Exception):
    """Base class for every authentication or authorization problem."""


class LoginFailed(AuthError):
    """Wrong username or password (deliberately never says which)."""


class InvalidToken(AuthError):
    """Missing, malformed or unknown token  (the API answers 401)."""


class TokenExpired(InvalidToken):
    """A real token whose time has run out  (the API also answers 401)."""


class Forbidden(AuthError):
    """Logged in, but not allowed to do this  (the API answers 403)."""


@dataclass(frozen=True)
class User:
    id: int
    username: str
    role: str
    student_id: str | None
    office: str | None = None      # staff only: LIBRARY, ACCOUNTING or REGISTRAR; None = unrestricted


def _now():
    return datetime.now(timezone.utc)


def _ts(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="seconds")


def _hash_token(token):
    return hashlib.sha256(token.encode("ascii")).hexdigest()


# ---------- passwords ----------

def hash_password(password, iterations=None):
    iterations = PBKDF2_ITERATIONS if iterations is None else iterations
    salt = secrets.token_bytes(SALT_BYTES)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return "pbkdf2_sha256${}${}${}".format(
        iterations, base64.b64encode(salt).decode("ascii"), base64.b64encode(digest).decode("ascii"))


def verify_password(password, stored):
    """True only for the right password. Any damaged or odd stored value is simply False."""
    try:
        scheme, iterations, salt_b64, hash_b64 = stored.split("$")
        iterations = int(iterations)
        salt = base64.b64decode(salt_b64, validate=True)
        expected = base64.b64decode(hash_b64, validate=True)
        password_bytes = password.encode("utf-8")
    except (AttributeError, ValueError):
        return False
    if scheme != "pbkdf2_sha256" or not 1 <= iterations <= MAX_STORED_ITERATIONS or not salt or not expected:
        return False
    actual = hashlib.pbkdf2_hmac("sha256", password_bytes, salt, iterations, dklen=len(expected))
    return hmac.compare_digest(actual, expected)


@functools.lru_cache(maxsize=None)
def _dummy_hash():
    """Used when the username does not exist, so that case costs the same time as a real check."""
    return hash_password("a-password-nobody-has")


# ---------- users ----------

OFFICES = ("LIBRARY", "ACCOUNTING", "REGISTRAR")


def create_user(conn, username, password, role, student_id=None, now=None, office=None):
    if not isinstance(username, str) or not USERNAME_RE.fullmatch(username):
        raise ValueError("username must be 3-32 letters, digits, dots, dashes or underscores")
    if not isinstance(password, str) or not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(f"password must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters")
    if role not in ROLES:
        raise ValueError("unknown role")
    if (role == "student") != (student_id is not None):
        raise ValueError("a student account needs a student_id and a staff account must not have one")
    if office is not None and (role != "staff" or office not in OFFICES):
        raise ValueError("only a staff account can have an office (LIBRARY, ACCOUNTING or REGISTRAR)")
    try:
        password_hash = hash_password(password)
    except UnicodeEncodeError:
        raise ValueError("password contains characters that cannot be stored") from None
    try:
        with conn:
            cursor = conn.execute(
                "INSERT INTO users (username, password_hash, role, student_id, office, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                (username, password_hash, role, student_id, office, _ts(now or _now())))
    except sqlite3.IntegrityError:
        raise ValueError("could not create the user (duplicate username or unknown student)") from None
    return cursor.lastrowid


# ---------- login and tokens ----------

def _register_failure(conn, row, now):
    attempts = row["failed_attempts"] + 1
    locked_until = None
    if attempts >= MAX_FAILED_ATTEMPTS:
        locked_until = _ts(now + LOCKOUT)
        attempts = 0
    with conn:
        conn.execute("UPDATE users SET failed_attempts = ?, locked_until = ? WHERE id = ?",
                     (attempts, locked_until, row["id"]))


def login(conn, username, password, now=None, ttl=None):
    """Check a username and password. On success return a new session; else raise LoginFailed."""
    now = now or _now()
    ttl = TOKEN_TTL if ttl is None else ttl
    row = None
    if isinstance(username, str) and USERNAME_RE.fullmatch(username):
        row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()

    well_formed = isinstance(password, str) and 0 < len(password) <= MAX_PASSWORD_LENGTH
    stored = row["password_hash"] if row else _dummy_hash()
    password_ok = verify_password(password if well_formed else "x", stored) and well_formed   # always one check
    locked = bool(row and row["locked_until"] and datetime.fromisoformat(row["locked_until"]) > now)

    if row is None or locked or not password_ok:
        if row is not None and not locked:
            _register_failure(conn, row, now)
        raise LoginFailed("invalid username or password")

    token = secrets.token_urlsafe(32)
    expires = now + ttl
    with conn:
        conn.execute("UPDATE users SET failed_attempts = 0, locked_until = NULL WHERE id = ?", (row["id"],))
        conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (_hash_token(token), row["id"], _ts(now), _ts(expires)))
    return {"token": token, "expires_at": _ts(expires), "username": row["username"],
            "role": row["role"], "student_id": row["student_id"], "office": row["office"]}


def authenticate(conn, token, now=None):
    """Turn a token into a User, or raise InvalidToken / TokenExpired."""
    now = now or _now()
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise InvalidToken("missing or malformed token")
    row = conn.execute(
        """SELECT s.token_hash, s.expires_at, u.id, u.username, u.role, u.student_id, u.office
           FROM sessions s JOIN users u ON u.id = s.user_id WHERE s.token_hash = ?""",
        (_hash_token(token),)).fetchone()
    if row is None:
        raise InvalidToken("unknown token")
    if datetime.fromisoformat(row["expires_at"]) <= now:
        with conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (row["token_hash"],))
        raise TokenExpired("token has expired")
    return User(row["id"], row["username"], row["role"], row["student_id"], row["office"])


def logout(conn, token):
    """Forget a token. Harmless if it is unknown or malformed."""
    if isinstance(token, str) and TOKEN_RE.fullmatch(token):
        with conn:
            conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_hash_token(token),))


def purge_expired_sessions(conn, now=None):
    with conn:
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", (_ts(now or _now()),))


# ---------- roles ----------

def require_role(user, *roles):
    if user.role not in roles:
        raise Forbidden("your role is not allowed to do this")


def authorize_office(user, office):
    """Sign-offs and holds: a Library or Accounting account acts only on its own office.
    The Registrar account never signs off or holds (its status is the Registrar's own decision)."""
    if user.office == "REGISTRAR":
        raise Forbidden("the Registrar account can only download the report")
    if user.office is not None and user.office != office:
        raise Forbidden(f"your account may only act on the {user.office} office")


def authorize_report(user):
    """The Registrar report: the Registrar account (or an unrestricted staff account) only."""
    if user.office not in (None, "REGISTRAR"):
        raise Forbidden("only the Registrar account may download the report")


def authorize_student_access(user, student_id):
    """Staff may look at any student. A student may only look at themselves."""
    if user.role == "staff":
        return
    if user.role == "student" and user.student_id == student_id:
        return
    raise Forbidden("you may only view your own clearance status")