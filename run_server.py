"""Start the Hub API:   python run_server.py     (then open http://127.0.0.1:8000/docs)"""
import os
import sys
from datetime import date, timedelta

import uvicorn
from dotenv import load_dotenv

from app import slip
from app.api import Settings, create_app


def load_settings():
    try:
        start = date.fromisoformat(os.environ.get("CLEARANCE_START_DATE", "2026-11-23"))
        days = int(os.environ.get("CLEARANCE_WORKING_DAYS", "5"))
    except ValueError:
        sys.exit("CLEARANCE_START_DATE must look like 2026-11-23 and CLEARANCE_WORKING_DAYS must be a number")
    if not 1 <= days <= 60:
        sys.exit("CLEARANCE_WORKING_DAYS must be between 1 and 60")
    slip_key = os.environ.get("SLIP_HMAC_KEY", "")
    if len(slip_key) < slip.MIN_KEY_LENGTH or slip_key == "change-me":
        sys.exit("SLIP_HMAC_KEY is missing or too short in your .env file (run the key step from Step 28)")
    try:
        slip_hours = float(os.environ.get("SLIP_TTL_HOURS", "24"))
    except ValueError:
        sys.exit("SLIP_TTL_HOURS must be a number")
    return Settings(db_path=os.environ.get("HUB_DB_PATH", "hub.db"), start_date=start, working_days=days,
                    slip_key=slip_key, slip_ttl=timedelta(hours=slip_hours))


if __name__ == "__main__":
    load_dotenv()
    host = os.environ.get("HUB_HOST", "127.0.0.1")
    port = int(os.environ.get("HUB_PORT", "8000"))
    uvicorn.run(create_app(load_settings()), host=host, port=port)