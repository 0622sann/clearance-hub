import os
import sys
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

from app.manifest import ManifestError, SeenManifests, verify_file
from app.registrar_client import RegistrarClient, RegistrarError
from importers.common import write_reject_log
from importers.library import LibraryFileError, map_library

load_dotenv()
PATH = Path("drop_folder/library_export_2026-11-20.xml")

# 1. Verify the file BEFORE reading any record
seen = SeenManifests("try_library.db")
try:
    manifest = verify_file(PATH, os.environ["IMPORT_HMAC_KEY"], seen)
except ManifestError as exc:
    sys.exit(f"REJECTED {PATH.name}: {type(exc).__name__}: {exc}")
print(f"Manifest OK: {manifest['record_count']} records announced")

# 2. The Registrar is the master record
try:
    students = RegistrarClient(os.environ["REGISTRAR_BASE_URL"], os.environ["REGISTRAR_API_KEY"]).fetch_all_students()
except RegistrarError as exc:
    sys.exit(f"Registrar problem: {exc}")
registrar = {s["student_id"]: s for s in students}

# 3. Import
try:
    result = map_library(PATH, registrar)
except LibraryFileError as exc:
    sys.exit(f"Library file unusable: {exc}")

# 4. Log the rejects, then report
write_reject_log(result.rejects, "logs/reject_log.csv")
processed = len(result.records) + result.rejected_records
print(f"Accepted {len(result.records)}, rejected {result.rejected_records} "
      f"({len(result.rejects)} reasons logged to logs/reject_log.csv)")
print("Statuses:", dict(Counter(r["status"] for r in result.records)))
if processed != manifest["record_count"]:
    sys.exit(f"WARNING: manifest announced {manifest['record_count']} records but {processed} were processed")

# 5. Only now remember the manifest, so a crash above does not burn the file
seen.record(manifest)
print("Manifest recorded (a second run will be refused as a replay).")