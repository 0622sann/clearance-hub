import base64
import hmac
import json
from datetime import datetime, timedelta, timezone

import pytest

from app import slip

KEY = "slip-test-key-not-a-real-secret-0123456789"          # dummy value used only by the tests
OTHER_KEY = "another-test-key-not-a-real-secret-98765432"
T0 = datetime(2026, 11, 27, 9, 0, 0, tzinfo=timezone.utc)
SID = "2026-29417"


def forge(payload, key=KEY):
    """Sign ANY payload with a key, the way an attacker who has the key could."""
    text = base64.urlsafe_b64encode(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).rstrip(b"=").decode()
    return f"{text}.{slip._sign(text, key)}"


GOOD = {"v": 1, "sid": SID, "iat": int(T0.timestamp()), "exp": int(T0.timestamp()) + 3600, "jti": "0123456789abcdef"}


# ---------- creating and verifying ----------

def test_a_new_slip_verifies_and_carries_the_student_and_times():
    token, payload = slip.create_slip(SID, KEY, now=T0)
    checked = slip.verify_slip(token, KEY, now=T0 + timedelta(minutes=5))
    assert checked == payload
    assert checked["sid"] == SID and checked["iat"] == int(T0.timestamp())
    assert checked["exp"] - checked["iat"] == 24 * 3600


def test_the_token_has_two_url_safe_parts():
    token, _ = slip.create_slip(SID, KEY, now=T0)
    assert slip.TOKEN_RE.fullmatch(token) and token.count(".") == 1 and len(token) < 400


def test_the_token_does_not_contain_a_readable_name_or_status():
    token, _ = slip.create_slip(SID, KEY, now=T0)
    decoded = base64.urlsafe_b64decode(token.split(".")[0] + "==").decode()
    assert "CLEARED" not in decoded and "name" not in decoded and set(json.loads(decoded)) == slip.PAYLOAD_FIELDS


def test_two_slips_for_the_same_student_are_different():
    first, _ = slip.create_slip(SID, KEY, now=T0)
    second, _ = slip.create_slip(SID, KEY, now=T0)
    assert first != second


def test_a_custom_lifetime_is_honoured():
    token, payload = slip.create_slip(SID, KEY, now=T0, ttl=timedelta(minutes=10))
    assert payload["exp"] - payload["iat"] == 600
    with pytest.raises(slip.ExpiredSlip):
        slip.verify_slip(token, KEY, now=T0 + timedelta(minutes=11))


# ---------- expiry ----------

def test_a_slip_is_valid_until_the_second_it_expires():
    token, payload = slip.create_slip(SID, KEY, now=T0, ttl=timedelta(hours=1))
    assert slip.verify_slip(token, KEY, now=T0 + timedelta(seconds=3599))
    with pytest.raises(slip.ExpiredSlip):
        slip.verify_slip(token, KEY, now=T0 + timedelta(hours=1))


def test_an_expired_slip_still_tells_the_verifier_who_it_was_for():
    token, _ = slip.create_slip(SID, KEY, now=T0, ttl=timedelta(minutes=1))
    with pytest.raises(slip.ExpiredSlip) as caught:
        slip.verify_slip(token, KEY, now=T0 + timedelta(days=2))
    assert caught.value.payload["sid"] == SID


# ---------- forgery and tampering ----------

def test_a_slip_signed_with_another_key_is_refused():
    token, _ = slip.create_slip(SID, OTHER_KEY, now=T0)
    with pytest.raises(slip.BadSignature):
        slip.verify_slip(token, KEY, now=T0)


def test_changing_the_student_in_the_payload_breaks_the_signature():
    token, _ = slip.create_slip("2026-11111", KEY, now=T0)
    payload_text, signature = token.split(".")
    forged_payload = dict(json.loads(base64.urlsafe_b64decode(payload_text + "==")), sid="2026-99999")
    forged_text = base64.urlsafe_b64encode(json.dumps(forged_payload, sort_keys=True, separators=(",", ":")).encode()).rstrip(b"=").decode()
    with pytest.raises(slip.BadSignature):
        slip.verify_slip(f"{forged_text}.{signature}", KEY, now=T0)


def test_extending_the_expiry_breaks_the_signature():
    token, _ = slip.create_slip(SID, KEY, now=T0, ttl=timedelta(minutes=1))
    payload_text, signature = token.split(".")
    longer = dict(json.loads(base64.urlsafe_b64decode(payload_text + "==")))
    longer["exp"] += 10 ** 7
    text = base64.urlsafe_b64encode(json.dumps(longer, sort_keys=True, separators=(",", ":")).encode()).rstrip(b"=").decode()
    with pytest.raises(slip.BadSignature):
        slip.verify_slip(f"{text}.{signature}", KEY, now=T0 + timedelta(hours=1))


def test_one_flipped_character_anywhere_is_caught():
    token, _ = slip.create_slip(SID, KEY, now=T0)
    for position in range(0, len(token), 7):
        if token[position] == ".":
            continue
        flipped = token[:position] + ("A" if token[position] != "A" else "B") + token[position + 1:]
        with pytest.raises((slip.BadSignature, slip.MalformedSlip)):
            slip.verify_slip(flipped, KEY, now=T0)


def test_a_signature_from_another_slip_is_refused():
    first, _ = slip.create_slip(SID, KEY, now=T0)
    second, _ = slip.create_slip("2026-11111", KEY, now=T0)
    with pytest.raises(slip.BadSignature):
        slip.verify_slip(first.split(".")[0] + "." + second.split(".")[1], KEY, now=T0)


@pytest.mark.parametrize("token", [
    "", "abc", "a.b", None, 12345, b"bytes", "x" * 700, "..", "a" * 30 + "." + "b" * 42, "a" * 30 + "." + "b" * 44,
    "a b." + "c" * 43, "' OR '1'='1", "../../etc/passwd", "a" * 30 + "." + "b" * 43 + ".extra"])
def test_things_that_are_not_slips_are_refused(token):
    with pytest.raises((slip.MalformedSlip, slip.BadSignature)):
        slip.verify_slip(token, KEY, now=T0)


@pytest.mark.parametrize("payload", [
    {**GOOD, "v": 2}, {**GOOD, "sid": "2026-1234"}, {**GOOD, "sid": "x' OR '1'='1"}, {**GOOD, "sid": 12345},
    {**GOOD, "exp": GOOD["iat"]}, {**GOOD, "exp": GOOD["iat"] - 1}, {**GOOD, "iat": True}, {**GOOD, "exp": "soon"},
    {**GOOD, "jti": "short"}, {**GOOD, "extra": 1}, {k: v for k, v in GOOD.items() if k != "jti"}, [1, 2, 3], "text"])
def test_a_correctly_signed_slip_with_impossible_contents_is_still_refused(payload):
    with pytest.raises(slip.MalformedSlip):
        slip.verify_slip(forge(payload), KEY, now=T0)


def test_a_correctly_signed_good_payload_is_accepted():
    assert slip.verify_slip(forge(GOOD), KEY, now=T0)["sid"] == SID


def test_the_signature_is_checked_before_the_payload_is_read(monkeypatch):
    token, _ = slip.create_slip(SID, OTHER_KEY, now=T0)
    monkeypatch.setattr(slip.json, "loads", lambda *a: pytest.fail("payload was parsed before the signature was checked"))
    with pytest.raises(slip.BadSignature):
        slip.verify_slip(token, KEY, now=T0)


def test_the_signature_is_compared_in_constant_time(monkeypatch):
    calls = []
    real = hmac.compare_digest
    monkeypatch.setattr(slip.hmac, "compare_digest", lambda a, b: calls.append(1) or real(a, b))
    token, _ = slip.create_slip(SID, KEY, now=T0)
    slip.verify_slip(token, KEY, now=T0)
    assert calls == [1]


# ---------- keys and inputs ----------

@pytest.mark.parametrize("key", ["", "short", "k" * 31, None, 12345, b"k" * 40])
def test_a_weak_or_missing_key_is_refused_everywhere(key):
    with pytest.raises(ValueError):
        slip.create_slip(SID, key, now=T0)
    with pytest.raises(ValueError):
        slip.verify_slip("a" * 30 + "." + "b" * 43, key, now=T0)


@pytest.mark.parametrize("student_id", ["", "2026-1234", "abc", None, 12345, "2026-29417 ", "2026-29417\n", "x' OR '1'='1"])
def test_a_slip_cannot_be_made_for_a_malformed_student_id(student_id):
    with pytest.raises(ValueError):
        slip.create_slip(student_id, KEY, now=T0)


# ---------- the QR code ----------

def test_the_qr_code_is_an_inline_svg():
    token, _ = slip.create_slip(SID, KEY, now=T0)
    svg = slip.qr_svg(token)
    assert svg.startswith("<svg") and "<?xml" not in svg and "<path" in svg and svg.rstrip().endswith("</svg>")


def test_different_slips_make_different_qr_codes():
    first, _ = slip.create_slip(SID, KEY, now=T0)
    second, _ = slip.create_slip(SID, KEY, now=T0)
    assert slip.qr_svg(first) != slip.qr_svg(second)