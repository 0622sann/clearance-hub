"""Verify signed import manifests (R14).

A file is trusted only if ALL of these hold, checked in this order:
  1. the manifest has exactly the expected fields (allow-list)
  2. the HMAC signature is valid for our secret key
  3. the manifest belongs to this file
  4. the file's SHA-256 matches the manifest
  5. the nonce has not been seen before (no replay)
"""
import hashlib
import hmac
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

REQUIRED_FIELDS = {"file", "source", "sha256", "record_count", "created_at", "nonce", "signature"}
SOURCES = {"library", "accounting"}
SHA256_RE = re.compile(r"[0-9a-f]{64}")
NONCE_RE = re.compile(r"[0-9a-f]{32}")


class ManifestError(Exception):
    """Base class: if this is raised, the file must NOT be imported."""


class ManifestMissing(ManifestError):
    """There is no manifest next to the file."""


class ManifestMalformed(ManifestError):
    """The manifest is not valid JSON or has missing, extra or badly formed fields."""


class SignatureInvalid(ManifestError):
    """The signature does not match: wrong key or the manifest was edited."""


class FileAltered(ManifestError):
    """The file does not match its manifest (changed after signing, or wrong file)."""


class ReplayDetected(ManifestError):
    """This manifest was already used for an import."""


def canonical_body(manifest):
    """The exact bytes that are signed: every field except the signature,
    keys sorted, no spaces. Signer and verifier must build it identically."""
    unsigned = {k: v for k, v in manifest.items() if k != "signature"}
    return json.dumps(unsigned, sort_keys=True, separators=(",", ":")).encode("utf-8")


def sign(manifest, key):
    return hmac.new(key.encode("utf-8"), canonical_body(manifest), hashlib.sha256).hexdigest()


def _check_shape(manifest):
    if not isinstance(manifest, dict) or set(manifest) != REQUIRED_FIELDS:
        raise ManifestMalformed("manifest fields are missing or unexpected")
    if not isinstance(manifest["file"], str) or not manifest["file"]:
        raise ManifestMalformed("bad 'file'")
    if manifest["source"] not in SOURCES:
        raise ManifestMalformed("bad 'source'")
    if not isinstance(manifest["sha256"], str) or not SHA256_RE.fullmatch(manifest["sha256"]):
        raise ManifestMalformed("bad 'sha256'")
    count = manifest["record_count"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        raise ManifestMalformed("bad 'record_count'")
    if not isinstance(manifest["nonce"], str) or not NONCE_RE.fullmatch(manifest["nonce"]):
        raise ManifestMalformed("bad 'nonce'")
    if not isinstance(manifest["signature"], str) or not SHA256_RE.fullmatch(manifest["signature"]):
        raise ManifestMalformed("bad 'signature'")
    try:
        datetime.fromisoformat(manifest["created_at"])
    except (TypeError, ValueError):
        raise ManifestMalformed("bad 'created_at'") from None


class SeenManifests:
    """Remembers which nonces were already imported (SQLite, parameterized queries only)."""

    def __init__(self, db_path):
        self.db_path = str(db_path)
        self._run(
            "CREATE TABLE IF NOT EXISTS seen_manifests ("
            "nonce TEXT PRIMARY KEY, file TEXT NOT NULL, source TEXT NOT NULL, seen_at TEXT NOT NULL)"
        )

    def _run(self, sql, params=()):
        conn = sqlite3.connect(self.db_path)
        try:
            with conn:                      # commits on success, rolls back on error
                return conn.execute(sql, params).fetchall()
        finally:
            conn.close()

    def __contains__(self, nonce):
        return bool(self._run("SELECT 1 FROM seen_manifests WHERE nonce = ?", (nonce,)))

    def record(self, manifest):
        """Call this only AFTER a successful import."""
        try:
            self._run(
                "INSERT INTO seen_manifests (nonce, file, source, seen_at) VALUES (?, ?, ?, ?)",
                (manifest["nonce"], manifest["file"], manifest["source"],
                 datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
        except sqlite3.IntegrityError:
            raise ReplayDetected("this manifest was already recorded") from None


def verify_file(path, key, seen):
    """Return the manifest if the file is trustworthy, else raise a ManifestError."""
    path = Path(path)
    manifest_path = Path(str(path) + ".manifest.json")
    if not manifest_path.is_file() or not path.is_file():
        raise ManifestMissing(f"no file or manifest for {path.name}")

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        raise ManifestMalformed("manifest is not valid JSON") from None
    _check_shape(manifest)

    if not hmac.compare_digest(sign(manifest, key), manifest["signature"]):
        raise SignatureInvalid("signature does not match (wrong key or edited manifest)")

    if manifest["file"] != path.name:
        raise FileAltered("this manifest belongs to a different file")
    if hashlib.sha256(path.read_bytes()).hexdigest() != manifest["sha256"]:
        raise FileAltered("file was changed after it was signed (hash mismatch)")

    if manifest["nonce"] in seen:
        raise ReplayDetected("this manifest was already used (replay)")
    return manifest