import os
import sys
from collections import Counter
from pathlib import Path

from dotenv import load_dotenv

from app import clearance, db, store
from app.manifest import ManifestError, SeenManifests, verify_file
from app.registrar_client import RegistrarClient, RegistrarError
from importers.accounting import AccountingFileError, map_accounting
from importers.common import write_reject_log
from importers.library import LibraryFileError, map_library

load_dotenv()
DB_PATH = "hub.db"
FILES = [
    (Path("drop_folder/library_export_2026-11-20.xml"), map_library),
    (Path("drop_folder/accounting_balances_2026-11-20.csv"), map_accounting),
]

conn = db.connect(DB_PATH)
seen = SeenManifests(DB_PATH)

# 1. Verify BOTH files before touching anything
manifests = {}
for path, _ in FILES:
    try:
        manifests[path] = verify_file(path, os.environ["IMPORT_HMAC_KEY"], seen)
    except ManifestError as exc:
        sys.exit(f"REJECTED {path.name}: {type(exc).__name__}: {exc}")
print("Both manifests verified.")

# 2. The Registrar is the master record
try:
    students = RegistrarClient(os.environ["REGISTRAR_BASE_URL"], os.environ["REGISTRAR_API_KEY"]).fetch_all_students()
except RegistrarError as exc:
    sys.exit(f"Registrar problem: {exc}")
store.sync_students(conn, students)
registrar = {s["student_id"]: s for s in students}
print(f"Synced {len(students)} students from the Registrar.")

# 3. Import each file, store it, log the rejects
for path, mapper in FILES:
    manifest = manifests[path]
    try:
        result = mapper(path, registrar)
    except (LibraryFileError, AccountingFileError) as exc:
        sys.exit(f"{path.name} unusable: {exc}")
    if len(result.records) + result.rejected_records != manifest["record_count"]:
        sys.exit(f"{path.name}: manifest announced {manifest['record_count']} records, count does not match")
    write_reject_log(result.rejects, "logs/reject_log.csv", warnings=result.warnings)
    store.save_import(conn, manifest, result)
    seen.record(manifest)
    print(f"{path.name}: accepted {len(result.records)}, rejected {result.rejected_records}, warnings {len(result.warnings)}")

# 4. Compute every student's status
everyone = clearance.compute_all(conn)
print("Overall:", dict(Counter(s["overall"] for s in everyone)))
for office in clearance.OFFICES:
    counts = Counter(o["status"] for s in everyone for o in s["offices"] if o["office"] == office)
    print(f"  {office:<10}", dict(counts))

loa = next(s for s in everyone if s["student_id"] == "2025-81367")
print("\nThe LOA student 2025-81367:")
for o in loa["offices"]:
    print(f"  {o['office']:<10} {o['status']:<8} {o['reason']}")
no_record = next(s for s in everyone if any(o["reason"] == "No borrower record" for o in s["offices"]))
print(f"\nA student with no library record, {no_record['student_id']}: overall {no_record['overall']}")