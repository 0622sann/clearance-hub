"""Put fresh, correctly signed sample files into drop_folder (for demos and manual tests).

    python scripts/prepare_demo.py             genuine files, new signature each time
    python scripts/prepare_demo.py --tamper    the accounting file is changed AFTER signing
    python scripts/prepare_demo.py --replay    the newest archived files are dropped in again
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SAMPLES = ["library_export_2026-11-20.xml", "accounting_balances_2026-11-20.csv"]
drop = ROOT / "drop_folder"
drop.mkdir(exist_ok=True)

if "--replay" in sys.argv:
    for name in SAMPLES:
        archived = sorted((ROOT / "archive").glob(f"*_{name}"))
        if not archived:
            sys.exit(f"Nothing in archive/ for {name} - run the import once first.")
        shutil.copyfile(archived[-1], drop / name)
        shutil.copyfile(str(archived[-1]) + ".manifest.json", drop / (name + ".manifest.json"))
    print("Dropped the archived files (with their OLD manifests) back into drop_folder.")
    sys.exit(0)

for name in SAMPLES:
    target = drop / name
    shutil.copyfile(ROOT / "starter_data" / name, target)
    subprocess.run([sys.executable, str(ROOT / "scripts" / "sign_manifest.py"), str(target)], check=True)

if "--tamper" in sys.argv:
    csv_file = drop / SAMPLES[1]
    csv_file.write_bytes(csv_file.read_bytes().replace(b"Navarro", b"Navarra", 1))
    print("Changed the accounting file AFTER it was signed.")