"""Process the drop folder in one run:   python run_import.py"""
import os
import sys
from pathlib import Path

from dotenv import load_dotenv

from app import db
from app.manifest import SeenManifests
from app.pipeline import Settings, run_import
from app.registrar_client import RegistrarClient


def main():
    load_dotenv()
    try:
        key = os.environ["IMPORT_HMAC_KEY"]
        base_url = os.environ["REGISTRAR_BASE_URL"]
        api_key = os.environ["REGISTRAR_API_KEY"]
    except KeyError as exc:
        sys.exit(f"Missing setting {exc} - check your .env file")
    if "change-me" in (key, api_key):
        sys.exit("Your .env still has placeholder values - run the secrets steps again")

    settings = Settings(drop_dir=Path("drop_folder"), archive_dir=Path("archive"),
                        quarantine_dir=Path("quarantine"), log_dir=Path("logs"), hmac_key=key)
    db_path = os.environ.get("HUB_DB_PATH", "hub.db")
    conn = db.connect(db_path)
    report = run_import(settings, conn, SeenManifests(db_path), RegistrarClient(base_url, api_key), echo=True)

    print()
    print(f"Imported: {len(report.imported)} | Quarantined: {len(report.quarantined)} | "
          f"Waiting: {len(report.waiting)} | Ignored: {len(report.ignored)}")
    if report.overall:
        print("Overall status:", report.overall)
    print("Log:", report.log_file)
    sys.exit(0 if report.ok else 1)


if __name__ == "__main__":
    main()