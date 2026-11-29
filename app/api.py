"""The Hub REST API (R7): FastAPI on top of the auth, clearance and store modules.

Every protected endpoint checks, in this order: token (401), role (403), then input (422).
Authorization runs before validation, so a student gets 403 on a staff endpoint
whatever they send.
"""


import mimetypes
from pathlib import Path as FsPath


import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Callable, Literal

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from app import auth, clearance, db, deadline, holidays, reports, slip, store

DEADLINE_CACHE_SECONDS = 600
mimetypes.add_type("text/javascript", ".js")        # some Windows PCs map .js wrongly, which breaks module scripts
CLIENT_DIR = FsPath(__file__).resolve().parent.parent / "client"
CLIENT_CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
              "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
StudentId = Annotated[str, Path(pattern=r"^\d{4}-\d{5}$", description="Student ID, e.g. 2026-29417")]


def _utc_now():
    return datetime.now(timezone.utc)


@dataclass
class Settings:
    db_path: str
    start_date: date
    working_days: int
    now_fn: Callable[[], datetime] = _utc_now
    holidays_fn: Callable = holidays.get_holidays
    slip_key: str = ""
    slip_ttl: timedelta = slip.DEFAULT_TTL


# ---------- request and response shapes ----------

class LoginIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(min_length=3, max_length=32, pattern=r"^[A-Za-z0-9._-]+$")
    password: str = Field(min_length=1, max_length=128)


class LoginOut(BaseModel):
    token: str
    expires_at: str
    username: str
    role: Literal["student", "staff"]
    student_id: str | None = None
    office: Literal["LIBRARY", "ACCOUNTING", "REGISTRAR"] | None = None


class OfficeOut(BaseModel):
    office: Literal["REGISTRAR", "LIBRARY", "ACCOUNTING"]
    status: Literal["CLEARED", "HOLD"]
    reason: str
    amount: str
    by: str | None = None
    at: str | None = None


class StatusOut(BaseModel):
    student_id: str
    name: str
    program_code: str
    year_level: int | None
    overall: Literal["CLEARED", "HOLD"]
    offices: list[OfficeOut]


class SignoffIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    office: Literal["LIBRARY", "ACCOUNTING"]
    note: str | None = Field(default=None, max_length=200)


class HoldIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    office: Literal["LIBRARY", "ACCOUNTING"]
    reason: str = Field(min_length=3, max_length=200)


class ActionOut(BaseModel):
    action_id: int
    status: StatusOut


class DeadlineOut(BaseModel):
    start_date: str
    working_days: int
    deadline: str
    holidays_skipped: list[str]
    source: Literal["api", "cache"]


class SlipOut(BaseModel):
    token: str
    issued_at: str
    expires_at: str
    qr_svg: str


class VerifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(min_length=20, max_length=800)


class VerifyOut(BaseModel):
    valid: bool
    reason: Literal["ok", "malformed", "bad_signature", "expired", "unknown_student", "no_longer_cleared"]
    student_id: str | None = None
    name: str | None = None
    program_code: str | None = None
    issued_at: str | None = None
    expires_at: str | None = None

# ---------- dependencies ----------

def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_conn(settings: Annotated[Settings, Depends(get_settings)]):
    conn = db.connect(settings.db_path, check_same_thread=False)    # one connection per request
    try:
        yield conn
    finally:
        conn.close()


def get_now(settings: Annotated[Settings, Depends(get_settings)]):
    return settings.now_fn()


bearer = HTTPBearer(auto_error=False, description="Paste the token returned by POST /login")
_CHALLENGE = {"WWW-Authenticate": "Bearer"}


def current_user(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
                 conn: Annotated[sqlite3.Connection, Depends(get_conn)],
                 now: Annotated[datetime, Depends(get_now)]) -> auth.User:
    if credentials is None:
        raise HTTPException(401, "missing token", headers=_CHALLENGE)
    try:
        return auth.authenticate(conn, credentials.credentials, now=now)
    except auth.TokenExpired:
        raise HTTPException(401, "token expired", headers=_CHALLENGE) from None
    except auth.InvalidToken:
        raise HTTPException(401, "invalid token", headers=_CHALLENGE) from None


def staff_user(user: Annotated[auth.User, Depends(current_user)]) -> auth.User:
    auth.require_role(user, "staff")
    return user


def student_user(user: Annotated[auth.User, Depends(current_user)]) -> auth.User:
    auth.require_role(user, "student")
    return user


# ---------- helpers ----------

def _status_payload(conn, student_id):
    student = conn.execute(
        "SELECT student_id, last_name, first_name, program_code, year_level FROM students WHERE student_id = ?",
        (student_id,)).fetchone()
    status = clearance.compute_student_status(conn, student_id)
    if student is None or status is None:
        raise HTTPException(404, "student not found")
    return {"student_id": student["student_id"], "name": f"{student['last_name']}, {student['first_name']}",
            "program_code": student["program_code"], "year_level": student["year_level"],
            "overall": status["overall"], "offices": status["offices"]}


def _record(conn, student_id, office, action, username, text, now):
    try:
        return store.record_staff_action(conn, student_id, office, action, username, text, now=now)
    except store.UnknownStudent:
        raise HTTPException(404, "student not found") from None
    except store.NothingImportedYet as exc:
        raise HTTPException(409, str(exc)) from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None


router = APIRouter()
Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Now = Annotated[datetime, Depends(get_now)]
_AUTH_ERRORS = {401: {"description": "Missing, invalid or expired token"}}
_STAFF_ERRORS = {**_AUTH_ERRORS, 403: {"description": "Staff only"}}


# ---------- endpoints ----------

@router.post("/login", response_model=LoginOut, tags=["auth"], summary="Log in and get a token",
             responses={401: {"description": "Wrong username or password"}})
def login(body: LoginIn, conn: Conn, now: Now):
    try:
        return auth.login(conn, body.username, body.password, now=now)
    except auth.LoginFailed:
        raise HTTPException(401, "invalid username or password") from None


@router.post("/logout", status_code=204, tags=["auth"], summary="End the current session",
             responses=_AUTH_ERRORS)
def logout(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
           user: Annotated[auth.User, Depends(current_user)], conn: Conn):
    auth.logout(conn, credentials.credentials)
    return Response(status_code=204)


@router.get("/me/status", response_model=StatusOut, response_model_exclude_none=True, tags=["status"],
            summary="A student's own clearance status", responses={**_AUTH_ERRORS, 403: {"description": "Students only"}})
def my_status(user: Annotated[auth.User, Depends(student_user)], conn: Conn):
    return _status_payload(conn, user.student_id)


@router.get("/students/{student_id}/status", response_model=StatusOut, response_model_exclude_none=True,
            tags=["status"], summary="One student's clearance status (staff, or the student themselves)",
            responses={**_AUTH_ERRORS, 403: {"description": "A student asked for someone else"},
                       404: {"description": "No such student"}})
def student_status(student_id: StudentId, user: Annotated[auth.User, Depends(current_user)], conn: Conn):
    auth.authorize_student_access(user, student_id)      # BEFORE the lookup: no hint whether the ID exists
    return _status_payload(conn, student_id)


@router.post("/students/{student_id}/signoff", response_model=ActionOut, response_model_exclude_none=True,
             status_code=201, tags=["staff"], summary="Sign off one office for a student",
             responses={**_STAFF_ERRORS, 404: {"description": "No such student"},
                        409: {"description": "Nothing imported yet for that office"}})
def signoff(student_id: StudentId, body: SignoffIn, user: Annotated[auth.User, Depends(staff_user)],
            conn: Conn, now: Now):
    auth.authorize_office(user, body.office)
    action_id = _record(conn, student_id, body.office, "SIGNOFF", user.username, body.note, now)
    return {"action_id": action_id, "status": _status_payload(conn, student_id)}


@router.post("/students/{student_id}/hold", response_model=ActionOut, response_model_exclude_none=True,
             status_code=201, tags=["staff"], summary="Put a hold on one office for a student",
             responses={**_STAFF_ERRORS, 404: {"description": "No such student"}})
def hold(student_id: StudentId, body: HoldIn, user: Annotated[auth.User, Depends(staff_user)],
         conn: Conn, now: Now):
    auth.authorize_office(user, body.office)
    action_id = _record(conn, student_id, body.office, "HOLD", user.username, body.reason, now)
    return {"action_id": action_id, "status": _status_payload(conn, student_id)}


@router.get("/deadline", response_model=DeadlineOut, tags=["deadline"],
            summary="The clearance deadline (working days, skipping weekends and PH holidays)",
            responses={**_AUTH_ERRORS, 503: {"description": "Holiday data unavailable"}})
def clearance_deadline(request: Request, user: Annotated[auth.User, Depends(current_user)],
                       settings: Annotated[Settings, Depends(get_settings)], now: Now):
    cache = request.app.state.deadline_cache
    entry = cache.get("value")
    if entry and (now - entry["at"]).total_seconds() < DEADLINE_CACHE_SECONDS:
        return entry["data"]
    try:
        details = deadline.deadline_details(settings.start_date, settings.working_days, get=settings.holidays_fn)
    except holidays.HolidayError:
        raise HTTPException(503, "holiday data is unavailable right now") from None
    data = {"start_date": details["start_date"].isoformat(), "working_days": details["working_days"],
            "deadline": details["deadline"].isoformat(),
            "holidays_skipped": [d.isoformat() for d in details["holidays_skipped"]],
            "source": details["source"]}
    cache["value"] = {"at": now, "data": data}
    return data


@router.get("/reports/registrar", tags=["reports"],
            summary="Registrar report with masked student IDs (CSV or JSON)",
            responses={**_STAFF_ERRORS, 200: {"content": {"application/json": {}, "text/csv": {}}}})
def registrar_report(user: Annotated[auth.User, Depends(staff_user)], conn: Conn, now: Now,
                     format_: Annotated[Literal["csv", "json"], Query(alias="format")] = "json"):
    auth.authorize_report(user)
    rows = reports.build_rows(conn)
    stamp = now.strftime("%Y%m%d")
    if format_ == "csv":
        return Response(content=reports.to_csv(rows), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": f'attachment; filename="clearance_report_{stamp}.csv"'})
    return JSONResponse({"generated_at": now.isoformat(timespec="seconds"), "count": len(rows), "rows": rows},
                        headers={"Content-Disposition": f'attachment; filename="clearance_report_{stamp}.json"'})


# ---------- the clearance slip (R15, R4) ----------

def _iso(epoch_seconds):
    return datetime.fromtimestamp(epoch_seconds, timezone.utc).isoformat(timespec="seconds")


def _slip_details(conn, payload):
    details = {"student_id": payload["sid"], "issued_at": _iso(payload["iat"]), "expires_at": _iso(payload["exp"])}
    student = conn.execute("SELECT last_name, first_name, program_code FROM students WHERE student_id = ?",
                           (payload["sid"],)).fetchone()
    if student is not None:
        details["name"] = f"{student['last_name']}, {student['first_name']}"
        details["program_code"] = student["program_code"]
    return details


@router.get("/me/slip", response_model=SlipOut, tags=["slip"],
            summary="A cleared student's signed clearance slip (as a QR code)",
            responses={**_AUTH_ERRORS, 403: {"description": "Students only"},
                       409: {"description": "Not every office is CLEARED"},
                       503: {"description": "Slips are not configured"}})
def my_slip(user: Annotated[auth.User, Depends(student_user)], conn: Conn,
            settings: Annotated[Settings, Depends(get_settings)], now: Now):
    if not settings.slip_key:
        raise HTTPException(503, "clearance slips are not configured")
    status = _status_payload(conn, user.student_id)
    if status["overall"] != "CLEARED":
        raise HTTPException(409, "a clearance slip is available only when every office is CLEARED")
    token, payload = slip.create_slip(user.student_id, settings.slip_key, now=now, ttl=settings.slip_ttl)
    return {"token": token, "issued_at": _iso(payload["iat"]), "expires_at": _iso(payload["exp"]),
            "qr_svg": slip.qr_svg(token)}


@router.post("/slips/verify", response_model=VerifyOut, response_model_exclude_none=True, tags=["slip"],
             summary="Verify a clearance slip (staff). Always re-checks the student's live status",
             responses={**_STAFF_ERRORS, 503: {"description": "Slips are not configured"}})
def verify_clearance_slip(body: VerifyIn, user: Annotated[auth.User, Depends(staff_user)], conn: Conn,
                          settings: Annotated[Settings, Depends(get_settings)], now: Now):
    if not settings.slip_key:
        raise HTTPException(503, "clearance slips are not configured")
    try:
        payload = slip.verify_slip(body.token, settings.slip_key, now=now)
    except slip.MalformedSlip:
        return {"valid": False, "reason": "malformed"}
    except slip.BadSignature:
        return {"valid": False, "reason": "bad_signature"}
    except slip.ExpiredSlip as exc:
        return {"valid": False, "reason": "expired", **_slip_details(conn, exc.payload)}
    details = _slip_details(conn, payload)
    status = clearance.compute_student_status(conn, payload["sid"])
    if status is None:
        return {"valid": False, "reason": "unknown_student", **details}
    if status["overall"] != "CLEARED":
        return {"valid": False, "reason": "no_longer_cleared", **details}
    return {"valid": True, "reason": "ok", **details}

# ---------- the application ----------

def create_app(settings: Settings) -> FastAPI:
    app = FastAPI(title="DNSC e-Clearance Hub API", version="1.0",
                  description="One clearance status per student, built from the Registrar, Library and Accounting.")
    app.state.settings = settings
    app.state.deadline_cache = {}
    if settings.slip_key and len(settings.slip_key) < slip.MIN_KEY_LENGTH:
        raise ValueError(f"SLIP_HMAC_KEY must be at least {slip.MIN_KEY_LENGTH} characters")
    app.include_router(router)
    if CLIENT_DIR.is_dir():
        app.mount("/app", StaticFiles(directory=str(CLIENT_DIR), html=True), name="client")

        @app.get("/", include_in_schema=False)
        def _home():
            return RedirectResponse("/app/")

    @app.exception_handler(RequestValidationError)
    async def _invalid_input(request: Request, exc: RequestValidationError):
        # Never echo the rejected input back: it could be a password.
        errors = [{"loc": [str(part) for part in e["loc"]], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(auth.Forbidden)
    async def _forbidden(request: Request, exc: auth.Forbidden):
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    @app.middleware("http")
    async def _security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        if request.url.path == "/app" or request.url.path.startswith("/app/"):
            response.headers["Content-Security-Policy"] = CLIENT_CSP
            response.headers["X-Frame-Options"] = "DENY"
        return response

    return app


    