import hashlib
import hmac
import json
from pathlib import Path

import pytest

from app.manifest import (
    FileAltered,
    ManifestMalformed,
    ManifestMissing,
    ReplayDetected,
    SeenManifests,
    SignatureInvalid,
    sign,
    verify_file,
)

KEY = "unit-test-key-not-a-real-secret"   # dummy value used only by the tests
CONTENT = b"StudentNo,Name\r\n2026-29417,Navarro\r\n"


def make_signed(folder, name="accounting_test.csv", content=CONTENT, key=KEY):
    """Write a file plus a correctly signed manifest next to it."""
    path = Path(folder) / name
    path.write_bytes(content)
    manifest = {
        "file": name,
        "source": "accounting",
        "sha256": hashlib.sha256(content).hexdigest(),
        "record_count": 1,
        "created_at": "2026-11-20T22:00:00+08:00",
        "nonce": "ab" * 16,
    }
    manifest["signature"] = sign(manifest, key)
    Path(str(path) + ".manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return path


def edit_manifest(path, **changes):
    """Change manifest fields WITHOUT re-signing (what an attacker would do)."""
    mpath = Path(str(path) + ".manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    manifest.update(changes)
    mpath.write_text(json.dumps(manifest), encoding="utf-8")


@pytest.fixture
def seen(tmp_path):
    return SeenManifests(tmp_path / "seen.db")


def test_genuine_file_is_accepted(tmp_path, seen):
    path = make_signed(tmp_path)
    manifest = verify_file(path, KEY, seen)
    assert manifest["record_count"] == 1 and manifest["source"] == "accounting"


def test_signature_format_matches_the_starter_kit_reference(tmp_path):
    """Built independently of app.manifest, using the format in the kit README."""
    path = make_signed(tmp_path)
    manifest = json.loads(Path(str(path) + ".manifest.json").read_text(encoding="utf-8"))
    body = json.dumps({k: v for k, v in manifest.items() if k != "signature"},
                      sort_keys=True, separators=(",", ":")).encode()
    expected = hmac.new(KEY.encode(), body, hashlib.sha256).hexdigest()
    assert manifest["signature"] == expected


def test_file_changed_after_signing_is_rejected(tmp_path, seen):
    path = make_signed(tmp_path)
    path.write_bytes(CONTENT.replace(b"Navarro", b"Navarra"))
    with pytest.raises(FileAltered):
        verify_file(path, KEY, seen)


def test_edited_manifest_is_rejected(tmp_path, seen):
    path = make_signed(tmp_path)
    edit_manifest(path, record_count=2)
    with pytest.raises(SignatureInvalid):
        verify_file(path, KEY, seen)


def test_wrong_key_is_rejected(tmp_path, seen):
    path = make_signed(tmp_path, key="someone-elses-key")
    with pytest.raises(SignatureInvalid):
        verify_file(path, KEY, seen)


def test_replayed_manifest_is_rejected(tmp_path, seen):
    path = make_signed(tmp_path)
    manifest = verify_file(path, KEY, seen)
    seen.record(manifest)                      # the import succeeded
    with pytest.raises(ReplayDetected):
        verify_file(path, KEY, seen)           # same file sent again


def test_recording_the_same_nonce_twice_is_rejected(tmp_path, seen):
    manifest = verify_file(make_signed(tmp_path), KEY, seen)
    seen.record(manifest)
    with pytest.raises(ReplayDetected):
        seen.record(manifest)


def test_a_rejected_file_does_not_use_up_its_nonce(tmp_path, seen):
    path = make_signed(tmp_path)
    path.write_bytes(b"tampered")
    with pytest.raises(FileAltered):
        verify_file(path, KEY, seen)
    path.write_bytes(CONTENT)                  # the genuine file arrives later
    assert verify_file(path, KEY, seen)["nonce"] == "ab" * 16


def test_missing_manifest_is_rejected(tmp_path, seen):
    path = tmp_path / "lonely.csv"
    path.write_bytes(CONTENT)
    with pytest.raises(ManifestMissing):
        verify_file(path, KEY, seen)


def test_manifest_that_is_not_json_is_rejected(tmp_path, seen):
    path = make_signed(tmp_path)
    Path(str(path) + ".manifest.json").write_text("{not json", encoding="utf-8")
    with pytest.raises(ManifestMalformed):
        verify_file(path, KEY, seen)


def test_manifest_with_an_extra_field_is_rejected(tmp_path, seen):
    path = make_signed(tmp_path)
    edit_manifest(path, admin=True)
    with pytest.raises(ManifestMalformed):
        verify_file(path, KEY, seen)


def test_manifest_with_a_missing_field_is_rejected(tmp_path, seen):
    path = make_signed(tmp_path)
    mpath = Path(str(path) + ".manifest.json")
    manifest = json.loads(mpath.read_text(encoding="utf-8"))
    del manifest["nonce"]
    mpath.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ManifestMalformed):
        verify_file(path, KEY, seen)


@pytest.mark.parametrize("field, bad_value", [
    ("source", "hr"),
    ("sha256", "xyz"),
    ("record_count", -1),
    ("record_count", True),
    ("record_count", "42"),
    ("nonce", "short"),
    ("signature", "not-hex"),
    ("created_at", "yesterday"),
])
def test_badly_formed_manifest_fields_are_rejected(tmp_path, seen, field, bad_value):
    path = make_signed(tmp_path)
    edit_manifest(path, **{field: bad_value})
    with pytest.raises(ManifestMalformed):
        verify_file(path, KEY, seen)


def test_manifest_cannot_be_moved_to_another_file(tmp_path, seen):
    original = make_signed(tmp_path, name="accounting_a.csv")
    other = tmp_path / "accounting_b.csv"
    other.write_bytes(CONTENT)
    Path(str(other) + ".manifest.json").write_text(
        Path(str(original) + ".manifest.json").read_text(encoding="utf-8"), encoding="utf-8")
    with pytest.raises(FileAltered):
        verify_file(other, KEY, seen)


def test_nonce_lookup_is_safe_against_sql_injection(tmp_path, seen):
    assert "x' OR '1'='1" not in seen
    assert "x'; DROP TABLE seen_manifests; --" not in seen
    manifest = verify_file(make_signed(tmp_path), KEY, seen)
    seen.record(manifest)                      # table still exists and works
    assert manifest["nonce"] in seen