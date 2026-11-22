"""Sign an export file with YOUR key: writes <file>.manifest.json next to it.

Usage:  python scripts/sign_manifest.py drop_folder/library_export_2026-11-20.xml
"""
import csv
import hashlib
import json
import os
import secrets
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dotenv import load_dotenv

from app.manifest import sign

load_dotenv()
KEY = os.environ.get("IMPORT_HMAC_KEY", "")
if not KEY or KEY == "change-me":
    sys.exit("IMPORT_HMAC_KEY is missing in .env")
if len(sys.argv) != 2:
    sys.exit("Usage: python scripts/sign_manifest.py <file.xml or file.csv>")

path = Path(sys.argv[1])
if not path.is_file():
    sys.exit(f"File not found: {path}")

if path.suffix.lower() == ".xml":
    source = "library"
    records = path.read_text(encoding="utf-8").count("<borrower ")
elif path.suffix.lower() == ".csv":
    source = "accounting"
    with open(path, newline="", encoding="utf-8") as f:
        records = sum(1 for _ in csv.reader(f)) - 1      # minus the header row
else:
    sys.exit("Only .xml (library) and .csv (accounting) files can be signed")

manifest = {
    "file": path.name,
    "source": source,
    "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    "record_count": records,
    "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
    "nonce": secrets.token_hex(16),
}
manifest["signature"] = sign(manifest, KEY)

out = Path(str(path) + ".manifest.json")
out.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
print(f"Signed {path.name}: {records} records, source={source} -> {out.name}")