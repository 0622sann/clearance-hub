"""R15 / R4: the signed clearance slip, shown as a QR code.

Token = base64url(payload) + "." + base64url(HMAC-SHA256(payload_text, SLIP key))
Payload: version, student ID, issued-at, expires-at, random id.

The signature proves WHO the slip was issued to and WHEN. It does not prove the student is
still cleared: that is checked live against the database whenever a slip is verified.
"""
import base64
import hashlib
import hmac
import json
import re
import secrets
from datetime import datetime, timedelta, timezone

VERSION = 1
DEFAULT_TTL = timedelta(hours=24)
MIN_KEY_LENGTH = 32
STUDENT_ID_RE = re.compile(r"^\d{4}-\d{5}$")
TOKEN_RE = re.compile(r"^[A-Za-z0-9_-]{20,600}\.[A-Za-z0-9_-]{43}$")
JTI_RE = re.compile(r"^[0-9a-f]{16}$")
PAYLOAD_FIELDS = {"v", "sid", "iat", "exp", "jti"}


class SlipError(Exception):
    """Base class for every slip problem."""


class MalformedSlip(SlipError):
    """Not a slip at all, or a signed slip with impossible contents."""


class BadSignature(SlipError):
    """The signature does not match: forged, edited or signed with another key."""


class ExpiredSlip(SlipError):
    """A genuine slip whose time has run out. The verified payload is attached."""

    def __init__(self, payload):
        super().__init__("slip has expired")
        self.payload = payload


def _b64(data):
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _check_key(key):
    if not isinstance(key, str) or len(key) < MIN_KEY_LENGTH:
        raise ValueError(f"the slip key must be at least {MIN_KEY_LENGTH} characters")


def _sign(payload_text, key):
    return _b64(hmac.new(key.encode("utf-8"), payload_text.encode("ascii"), hashlib.sha256).digest())


def create_slip(student_id, key, now=None, ttl=None):
    """Return (token, payload) for a student. The caller must already know they are cleared."""
    _check_key(key)
    if not isinstance(student_id, str) or not STUDENT_ID_RE.fullmatch(student_id):
        raise ValueError("invalid student ID")
    now = now or datetime.now(timezone.utc)
    ttl = DEFAULT_TTL if ttl is None else ttl
    issued = int(now.timestamp())
    payload = {"v": VERSION, "sid": student_id, "iat": issued, "exp": issued + int(ttl.total_seconds()),
               "jti": secrets.token_hex(8)}
    payload_text = _b64(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    return f"{payload_text}.{_sign(payload_text, key)}", payload


def verify_slip(token, key, now=None):
    """Return the payload of a genuine, unexpired slip, or raise a SlipError."""
    _check_key(key)
    now = now or datetime.now(timezone.utc)
    if not isinstance(token, str) or not TOKEN_RE.fullmatch(token):
        raise MalformedSlip("not a slip")
    payload_text, signature = token.split(".")
    if not hmac.compare_digest(_sign(payload_text, key), signature):       # BEFORE reading the payload
        raise BadSignature("signature does not match")
    try:
        payload = json.loads(_unb64(payload_text))
    except (ValueError, UnicodeDecodeError):
        raise MalformedSlip("unreadable contents") from None
    if (not isinstance(payload, dict) or set(payload) != PAYLOAD_FIELDS or payload["v"] != VERSION
            or not isinstance(payload["sid"], str) or not STUDENT_ID_RE.fullmatch(payload["sid"])
            or any(isinstance(payload[k], bool) or not isinstance(payload[k], int) for k in ("iat", "exp"))
            or payload["exp"] <= payload["iat"]
            or not isinstance(payload["jti"], str) or not JTI_RE.fullmatch(payload["jti"])):
        raise MalformedSlip("impossible contents")
    if now.timestamp() >= payload["exp"]:
        raise ExpiredSlip(payload)
    return payload


def qr_svg(token):
    """The token as an inline-ready SVG QR code (no image libraries needed)."""
    import qrcode
    import qrcode.image.svg
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=2)
    qr.add_data(token)
    qr.make(fit=True)
    svg = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage).to_string().decode("utf-8")
    return svg.split("?>", 1)[-1].strip()                  # drop the XML declaration so it can sit in a page